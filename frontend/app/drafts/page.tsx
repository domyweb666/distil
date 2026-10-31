"use client";

import { useState, useRef, useCallback, useMemo, useEffect, memo, type CSSProperties } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api, type Draft, type DraftListItem, type DraftType, type Note, type RelatedDraft, API_PUBLIC_BASE } from "@/lib/api";
import { formatAgo } from "@/lib/time";
import { useAutosave } from "@/lib/useAutosave";
import { NoteDetailModal } from "@/components/notes/NoteDetailModal";
import { StylePolishControl, estimatePolishSeconds } from "@/components/drafts/StylePolishControl";
import { VersionHistoryDialog } from "@/components/drafts/VersionHistoryDialog";
import {
  markdownToHtmlBody,
  splitDraftContent,
  parseDraftSourceItems,
  type DraftSourceItem,
} from "@/lib/draftContent";
import { useEditor, EditorContent, type Editor as TiptapEditor } from "@tiptap/react";
import StarterKit from "@tiptap/starter-kit";
import UnderlineExt from "@tiptap/extension-underline";
import LinkExt from "@tiptap/extension-link";
import TextAlignExt from "@tiptap/extension-text-align";
import PlaceholderExt from "@tiptap/extension-placeholder";
import { Markdown } from "tiptap-markdown";
import { FootnoteRefs } from "@/lib/footnoteRefs";
import { Icon } from "@/components/ui/Icon";

// ─── helpers ──────────────────────────────────────────────────────────────────

// 匯出格式（瀏覽器下載，使用者自行拖到雲端；docx 拖進 Google Drive 會自動轉 Google Docs）
const EXPORT_FORMATS = [
  { fmt: "docx", label: "Word（.docx）" },
  { fmt: "md", label: "Markdown（.md）" },
  { fmt: "txt", label: "純文字（.txt）" },
  { fmt: "html", label: "網頁（.html）" },
] as const;

/** 匯出格式連結清單，右鍵選單與工具列下拉共用；itemClassName/itemStyle 讓兩處各保留原樣式。 */
function ExportMenuItems({ draftId, itemClassName, itemStyle, iconSize = 15, onPick }: {
  draftId: string;
  itemClassName: string;
  itemStyle?: CSSProperties;
  iconSize?: number;
  onPick?: () => void;
}) {
  return (
    <>
      {EXPORT_FORMATS.map(({ fmt, label }) => (
        <a
          key={fmt}
          href={api.drafts.exportUrl(draftId, fmt)}
          download
          className={itemClassName}
          style={itemStyle}
          onClick={onPick}
        >
          <Icon name="download" style={{ fontSize: iconSize }} />{label}
        </a>
      ))}
    </>
  );
}

// tiptap-markdown 沒附 TS 型別，包一層存取 markdown 序列化
type MarkdownStorage = { markdown: { getMarkdown: () => string } };
function editorMarkdown(e: TiptapEditor): string {
  const md = (e.storage as unknown as MarkdownStorage).markdown.getMarkdown();
  // tiptap-markdown 會把 [n] 跳脫成 \[n\]；只還原我們的來源註腳格式，其他跳脫不動
  return md.replace(/\\\[(\d+)\\\]/g, "[$1]");
}

type DraftFilter = "all" | DraftType | "topic_writer";

function typeLabel(t: DraftFilter): string {
  switch (t) {
    case "article":       return "文章";
    case "topic_writer":  return "主題寫作";
    case "gap":           return "缺漏";
    case "contradiction": return "矛盾";
    case "insight":       return "抽象連結";
    case "compilation":   return "領域綜述";
    default:              return "全部";
  }
}

function isTopicWriter(d: Pick<Draft, "meta">): boolean {
  return d.meta?.origin === "topic_writer";
}

function draftLabel(d: DraftListItem): string {
  return isTopicWriter(d) ? "主題寫作" : typeLabel(d.draft_type);
}

// 生成失敗的痕跡：LLM 把「對使用者說的話」誤存成草稿（例：「我注意到您提供的筆記中有…」）。
// 只做顯示層標記提醒刪除重生，不動資料。
const FAILURE_OPENERS = /^(我注意到|我需要|我無法|很抱歉|抱歉|對不起|請提供|請先|您好|你好[，,、])/;
function looksLikeFailedGeneration(d: DraftListItem): boolean {
  return FAILURE_OPENERS.test((d.title ?? "").trim());
}

// 列表標題去套語：類型 chip 已經標了「矛盾／缺漏」，標題裡的
// 「XX主題的矛盾與衝突分析」只留「XX」，一眼掃得出主題。詳情頁保留原標題。
function listTitle(d: DraftListItem): string {
  const t = (d.title ?? "").trim();
  if (!t) return "(無標題草稿)";
  if (d.draft_type !== "gap" && d.draft_type !== "contradiction") return t;
  const m = t.match(
    /^(.+?)(?:：這批筆記|這批筆記)?(?:主題|觀點|論述|相關筆記|筆記群|筆記)?的?(?:矛盾與?衝突分析|知識缺漏分析)$/
  );
  return m?.[1] ? m[1] : t;
}

// 每種草稿類型一個顏色，讓列表一眼分得出文章/缺漏/矛盾/連結。
// 配色沿用探索面板：缺漏＝紫、矛盾＝橘，與 discoveries 一致。
function typeChipClass(t: DraftType | "topic_writer"): string {
  switch (t) {
    case "topic_writer":  return "chip-ink";      // 深色＝使用者主動發起
    case "gap":           return "chip-gap";      // 紫
    case "contradiction": return "chip-warn";     // 橘
    case "insight":       return "chip-ink";      // 深色
    case "compilation":   return "chip-comp";     // 藍＝領域綜述（子題文章往上合成）
    default:              return "chip-accent";   // 文章＝綠
  }
}

// 左側草稿清單的單筆項目。memo 化：只有 isActive / preview / draft 變動才重繪，
// 避免父層因打字、autosave 等狀態變化時把整列（最多數百筆）全部重繪造成卡頓。
const DraftListRow = memo(function DraftListRow({
  d, isActive, preview, onSelect, onCtx,
}: {
  d: DraftListItem;
  isActive: boolean;
  preview: string;
  onSelect: (id: string) => void;
  onCtx: (e: React.MouseEvent, d: DraftListItem) => void;
}) {
  return (
    <button
      onClick={() => onSelect(d.id)}
      onContextMenu={(e) => onCtx(e, d)}
      className="w-full text-left px-3 py-3 transition-colors"
      style={{
        background: isActive ? "var(--canvas-dim)" : "transparent",
        borderLeft: `2px solid ${isActive ? "var(--ink)" : "transparent"}`,
      }}>
      <div className="flex items-center gap-1.5 mb-1.5">
        <span className={`chip ${typeChipClass(isTopicWriter(d) ? "topic_writer" : d.draft_type)}`} style={{ fontSize: 10, padding: "1px 8px" }}>
          {draftLabel(d)}
        </span>
        {d.is_stale && (
          <span className="chip chip-warn" style={{ fontSize: 10, padding: "1px 8px" }}
            title="來源子題文章已新增或重生，可重新生成這篇綜述">
            來源已更新
          </span>
        )}
        {looksLikeFailedGeneration(d) && (
          <span className="chip chip-warn" style={{ fontSize: 10, padding: "1px 8px" }}
            title="這篇開頭像是 AI 對你說的話，不是文章——多半是生成失敗的殘留，建議右鍵刪除後重新生成">
            疑似生成失敗
          </span>
        )}
        <span className="font-mono text-[10px] ml-auto" style={{ color: "var(--ink-4)" }}>
          {formatAgo(d.updated_at)}
        </span>
      </div>
      <div className="font-medium leading-snug" style={{ fontSize: 13, color: "var(--ink)" }} title={d.title ?? undefined}>
        {listTitle(d)}
      </div>
      {preview && (
        <div className="text-[11.5px] mt-1 leading-relaxed" style={{ color: "var(--ink-3)",
          display: "-webkit-box", WebkitLineClamp: 2, WebkitBoxOrient: "vertical", overflow: "hidden" }}>
          {preview}
        </div>
      )}
      <div className="font-mono text-[10px] mt-1" style={{ color: "var(--ink-4)" }}>
        {d.draft_type === "compilation" ? `${d.note_count} 篇來源文章` : `${d.note_count} 則來源`}
      </div>
    </button>
  );
});

// ─── RelatedArticlesSection ────────────────────────────────────────────────────

function RelatedArticlesSection({ draftId }: { draftId: string }) {
  const { data, isLoading } = useQuery({
    queryKey: ["draft-related", draftId],
    queryFn: () => api.drafts.related(draftId),
    staleTime: 120_000,
  });
  const related = data?.related ?? [];
  if (isLoading) return null;
  if (related.length === 0) return null;
  return (
    <div className="px-4 pt-2 pb-3 shrink-0">
      <p className="font-mono text-[10px] uppercase tracking-[0.18em] mb-2" style={{ color: "var(--ink-3)" }}>
        相關文章
      </p>
      <div className="space-y-1.5">
        {related.map((r: RelatedDraft) => (
          <a
            key={r.id}
            href={`/drafts#${r.id}`}
            className="flex items-start gap-2 rounded-xl px-3 py-2.5 transition-colors hover-lift cursor-pointer"
            style={{ background: "var(--canvas-dim)", textDecoration: "none" }}
          >
            <Icon name="article" className="shrink-0 mt-0.5" filled style={{ fontSize: 13, color: "var(--ink-4)" }} />
            <div className="flex-1 min-w-0">
              <p className="text-[12.5px] font-medium leading-snug" style={{ color: "var(--ink-2)" }}>
                {r.title ?? "(無標題)"}
              </p>
              <p className="font-mono text-[10px] mt-0.5" style={{ color: "var(--ink-4)" }}>
                {r.cluster_label} · {Math.round(r.similarity * 100)}% 相似
              </p>
            </div>
            <Icon name="arrow_forward" className="shrink-0 mt-0.5" filled style={{ fontSize: 13, color: "var(--ink-4)" }} />
          </a>
        ))}
      </div>
    </div>
  );
}

// ─── WritingPartner (right panel) ──────────────────────────────────────────────

const QUICK_ACTIONS = [
  { k: "rewrite", l: "改寫這段", icon: "refresh"        },
  { k: "casual",  l: "把這段改寫更口語", icon: "record_voice_over" },
  { k: "bridge",  l: "橋接",     icon: "link"           },
  { k: "bullets", l: "整理要點", icon: "format_list_bulleted" },
];

const CONTINUE_PROMPT = "接著目前草稿的結尾往下續寫一段，延續原本的語氣、結構與論點，不要重複已經寫過的內容。";

function WritingPartner({
  draft,
  bodyHtml,
  gapCount = 0,
  contraCount = 0,
  continueNonce = 0,
  pendingAsk = null,
  onQuickAction,
  quickActionRunning = null,
}: {
  draft: Draft;
  bodyHtml: string;
  gapCount?: number;
  contraCount?: number;
  continueNonce?: number;
  pendingAsk?: { text: string; nonce: number } | null;
  onQuickAction: (action: string) => void;
  quickActionRunning?: string | null;
}) {
  const [chatInput, setChatInput] = useState("");
  const [chatHistory, setChatHistory] = useState<{ role: "user" | "ai"; text: string }[]>([]);
  const [streaming, setStreaming] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [chatHistory]);

  const send = useCallback(async (text: string) => {
    if (!text.trim() || streaming) return;
    const userMsg = text.trim();
    setChatInput("");

    // Build context（一律用草稿正文當底；後端 /chat/ask 另會 RAG 撈相關筆記）
    const { body } = splitDraftContent(draft.content ?? "");
    const context = `草稿標題：${draft.title ?? "(無標題)"}\n\n草稿正文：\n${body.replace(/<[^>]+>/g, "")}`;

    const msgWithCtx = `${context}\n\n---\n\n問題：${userMsg}`;

    setChatHistory((h) => [...h, { role: "user", text: userMsg }, { role: "ai", text: "" }]);
    setStreaming(true);

    const ctrl = new AbortController();
    abortRef.current = ctrl;

    try {
      const res = await fetch(`${API_PUBLIC_BASE}/api/v1/chat/ask`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: msgWithCtx, history: null }),
        signal: ctrl.signal,
      });
      if (!res.body) throw new Error("no body");
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let aiText = "";
      // 跨 chunk 行緩衝：避免 data: 行被切在兩個 chunk 間造成該段回應靜默缺字（2026-07-11）
      let buffer = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop() ?? "";
        for (const line of lines) {
          if (!line.startsWith("data: ")) continue;
          try {
            const evt = JSON.parse(line.slice(6));
            if (evt.type === "delta") {
              aiText += evt.content ?? "";
              setChatHistory((h) => {
                const next = [...h];
                next[next.length - 1] = { role: "ai", text: aiText };
                return next;
              });
            }
          } catch { /* noop */ }
        }
      }
    } catch (e) {
      if ((e as Error).name !== "AbortError") {
        setChatHistory((h) => {
          const next = [...h];
          next[next.length - 1] = { role: "ai", text: "（連線失敗）" };
          return next;
        });
      }
    } finally {
      setStreaming(false);
      abortRef.current = null;
    }
  }, [draft, streaming]);

  // 「請 AI 繼續寫」按鈕（在編輯器底部）會 bump continueNonce；這裡收到後送出續寫 prompt
  const sendRef = useRef(send);
  sendRef.current = send;
  useEffect(() => {
    if (continueNonce > 0) sendRef.current(CONTINUE_PROMPT);
  }, [continueNonce]);
  // 底部提問框送來的問題
  useEffect(() => {
    if (pendingAsk) sendRef.current(pendingAsk.text);
  }, [pendingAsk]);

  return (
    <div className="flex flex-col h-full overflow-hidden">
      {/* Header */}
      <div className="px-5 py-3.5 hairline-b shrink-0" style={{ background: "var(--canvas)" }}>
        <div className="flex items-center gap-1.5 mb-0.5">
          <Icon name="auto_awesome" filled style={{ fontSize: 14, color: "var(--accent)" }} />
          <span className="font-mono text-[10px] uppercase tracking-[0.18em]" style={{ color: "var(--ink-3)" }}>寫作夥伴</span>
        </div>
        <p className="text-[11.5px]" style={{ color: "var(--ink-4)" }}>
          基於你的 {draft.note_count} 則引用筆記
        </p>
      </div>

      {/* Cluster Insights Banner */}
      {draft.draft_type === "article" && (gapCount > 0 || contraCount > 0) && (
        <div className="mx-3 mt-3 mb-0 shrink-0 rounded-xl overflow-hidden" style={{ border: "1px solid var(--line-2)" }}>
          <div className="px-3 py-2" style={{ background: "var(--canvas-dim)" }}>
            <p className="font-mono text-[9.5px] uppercase tracking-[0.18em] mb-2" style={{ color: "var(--ink-3)" }}>
              AI 發現
            </p>
            <div className="space-y-1.5">
              {gapCount > 0 && (
                <a
                  href="/discoveries?tab=gap"
                  className="flex items-center gap-2 rounded-lg px-3 py-2 cursor-pointer transition-colors hover-lift"
                  style={{ background: "var(--gap-soft)", color: "var(--gap)", textDecoration: "none", display: "flex" }}
                >
                  <Icon name="search_insights" filled style={{ fontSize: 14 }} />
                  <span className="text-[12px] font-medium flex-1">發現 {gapCount} 個知識缺漏</span>
                  <Icon name="arrow_forward" filled style={{ fontSize: 13, opacity: 0.6 }} />
                </a>
              )}
              {contraCount > 0 && (
                <a
                  href="/discoveries?tab=contradiction"
                  className="flex items-center gap-2 rounded-lg px-3 py-2 cursor-pointer transition-colors hover-lift"
                  style={{ background: "var(--warn-soft)", color: "var(--warn)", textDecoration: "none", display: "flex" }}
                >
                  <Icon name="warning" filled style={{ fontSize: 14 }} />
                  <span className="text-[12px] font-medium flex-1">發現 {contraCount} 個可能矛盾</span>
                  <Icon name="arrow_forward" filled style={{ fontSize: 13, opacity: 0.6 }} />
                </a>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Suggestions */}
      {chatHistory.length === 0 && (
        <>
          <div className="px-4 pt-4 pb-2 shrink-0">
            <p className="font-mono text-[10px] uppercase tracking-[0.18em] mb-2.5" style={{ color: "var(--ink-3)" }}>
              AI 建議
            </p>
            <div className="space-y-2">
              {["改寫並強調關鍵論點", "找出邏輯缺口並補強", "加入更多具體例子"].map((s) => (
                <button
                  key={s}
                  onClick={() => send(s)}
                  className="w-full text-left rounded-xl px-3.5 py-2.5 text-[12.5px] transition-colors hover-lift"
                  style={{ background: "var(--canvas-dim)", color: "var(--ink-2)" }}
                >
                  {s}
                </button>
              ))}
            </div>
          </div>

          <div className="px-4 pt-2 pb-3 shrink-0">
            <p className="font-mono text-[10px] uppercase tracking-[0.18em] mb-1" style={{ color: "var(--ink-3)" }}>
              快速動作
            </p>
            <p className="text-[10.5px] mb-2.5 leading-relaxed" style={{ color: "var(--ink-4)" }}>
              先在草稿裡選取一段文字，再按動作，AI 會直接改寫替換。
            </p>
            <div className="grid grid-cols-2 gap-1.5">
              {QUICK_ACTIONS.map(({ k, l, icon }) => {
                const running = quickActionRunning === k;
                const busy = quickActionRunning !== null;
                return (
                  <button
                    key={k}
                    onClick={() => onQuickAction(k)}
                    disabled={busy}
                    className="flex items-center gap-1.5 rounded-lg px-2.5 py-2 text-[11.5px] transition-colors hover-lift"
                    style={{ background: "var(--paper)", color: "var(--ink-2)", border: "1px solid var(--line-2)", opacity: busy && !running ? 0.5 : 1 }}
                  >
                    <Icon name={running ? "hourglass_top" : icon} style={{ fontSize: 14, color: "var(--ink-3)" }} />
                    {running ? "改寫中…" : l}
                  </button>
                );
              })}
            </div>
          </div>

          {draft.draft_type === "article" && (
            <RelatedArticlesSection draftId={draft.id} />
          )}
        </>
      )}

      {/* Chat history */}
      <div className="flex-1 overflow-y-auto px-4 py-2 space-y-2.5">
        {chatHistory.map((msg, i) => (
          <div key={i} className={msg.role === "user" ? "flex justify-end" : "flex justify-start"}>
            <div
              className="text-[12.5px] rounded-xl px-3.5 py-2 font-serif"
              style={{
                maxWidth: "88%",
                background: msg.role === "user" ? "var(--ink)" : "var(--canvas-dim)",
                color: msg.role === "user" ? "var(--paper)" : "var(--ink-2)",
                lineHeight: 1.7,
                whiteSpace: "pre-wrap",
              }}
            >
              {msg.text || (streaming && msg.role === "ai" ? <span className="opacity-40">思考中⋯</span> : "")}
            </div>
          </div>
        ))}
        <div ref={bottomRef} />
      </div>

      {/* Chat input */}
      <div className="shrink-0 px-4 py-3 hairline-t" style={{ background: "var(--canvas)" }}>
        <div
          className="flex items-end gap-2 rounded-xl px-3 py-2"
          style={{ background: "var(--paper)", border: "1px solid var(--line-2)" }}
        >
          <textarea
            value={chatInput}
            onChange={(e) => setChatInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(chatInput); }
            }}
            placeholder="問 AI 關於這篇草稿⋯"
            rows={1}
            className="flex-1 bg-transparent resize-none text-[12.5px]"
            style={{ lineHeight: 1.6, maxHeight: 80 }}
          />
          {streaming ? (
            <button onClick={() => abortRef.current?.abort()}
              className="shrink-0 w-6 h-6 rounded flex items-center justify-center"
              style={{ background: "var(--ink)", color: "var(--paper)" }}>
              <Icon name="stop" filled style={{ fontSize: 13 }} />
            </button>
          ) : (
            <button disabled={!chatInput.trim()} onClick={() => send(chatInput)}
              className="shrink-0 w-6 h-6 rounded flex items-center justify-center transition-colors"
              style={{
                background: chatInput.trim() ? "var(--ink)" : "transparent",
                color: chatInput.trim() ? "var(--paper)" : "var(--ink-4)",
              }}>
              <Icon name="arrow_upward" style={{ fontSize: 13 }} />
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

// ─── main page ─────────────────────────────────────────────────────────────────

// ─── FormatToolbar ─────────────────────────────────────────────────────────────

function ToolbarBtn({
  active,
  title,
  onClick,
  children,
}: {
  active?: boolean;
  title: string;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      title={title}
      onMouseDown={(e) => { e.preventDefault(); onClick(); }}
      className="w-7 h-7 flex items-center justify-center rounded-md transition-colors"
      style={{
        background: active ? "var(--ink)" : "transparent",
        color: active ? "var(--paper)" : "var(--ink-3)",
      }}
    >
      {children}
    </button>
  );
}

function FormatToolbar({ editor }: { editor: TiptapEditor }) {
  return (
    <div
      className="shrink-0 flex items-center gap-0.5 px-2 hairline-b"
      style={{ height: 38, background: "var(--paper)" }}
    >
      <ToolbarBtn
        title="粗體 (Ctrl+B)"
        active={editor.isActive("bold")}
        onClick={() => editor.chain().focus().toggleBold().run()}
      >
        <Icon name="format_bold" style={{ fontSize: 16 }} />
      </ToolbarBtn>
      <ToolbarBtn
        title="斜體 (Ctrl+I)"
        active={editor.isActive("italic")}
        onClick={() => editor.chain().focus().toggleItalic().run()}
      >
        <Icon name="format_italic" style={{ fontSize: 16 }} />
      </ToolbarBtn>
      <ToolbarBtn
        title="底線 (Ctrl+U)"
        active={editor.isActive("underline")}
        onClick={() => editor.chain().focus().toggleUnderline().run()}
      >
        <Icon name="format_underlined" style={{ fontSize: 16 }} />
      </ToolbarBtn>

      <div className="w-px h-4 mx-1 shrink-0" style={{ background: "var(--line-2)" }} />

      <ToolbarBtn
        title="標題 2"
        active={editor.isActive("heading", { level: 2 })}
        onClick={() => editor.chain().focus().toggleHeading({ level: 2 }).run()}
      >
        <span className="font-bold" style={{ fontSize: 12 }}>H2</span>
      </ToolbarBtn>
      <ToolbarBtn
        title="標題 3"
        active={editor.isActive("heading", { level: 3 })}
        onClick={() => editor.chain().focus().toggleHeading({ level: 3 }).run()}
      >
        <span className="font-bold" style={{ fontSize: 12 }}>H3</span>
      </ToolbarBtn>

      <div className="w-px h-4 mx-1 shrink-0" style={{ background: "var(--line-2)" }} />

      <ToolbarBtn
        title="引用"
        active={editor.isActive("blockquote")}
        onClick={() => editor.chain().focus().toggleBlockquote().run()}
      >
        <Icon name="format_quote" style={{ fontSize: 16 }} />
      </ToolbarBtn>
      <ToolbarBtn
        title="項目清單"
        active={editor.isActive("bulletList")}
        onClick={() => editor.chain().focus().toggleBulletList().run()}
      >
        <Icon name="format_list_bulleted" style={{ fontSize: 16 }} />
      </ToolbarBtn>
      <ToolbarBtn
        title="程式碼"
        active={editor.isActive("code")}
        onClick={() => editor.chain().focus().toggleCode().run()}
      >
        <Icon name="code" style={{ fontSize: 16 }} />
      </ToolbarBtn>

      <div className="w-px h-4 mx-1 shrink-0" style={{ background: "var(--line-2)" }} />

      <ToolbarBtn
        title="復原 (Ctrl+Z)"
        onClick={() => editor.chain().focus().undo().run()}
      >
        <Icon name="undo" style={{ fontSize: 16 }} />
      </ToolbarBtn>
      <ToolbarBtn
        title="重做 (Ctrl+Y)"
        onClick={() => editor.chain().focus().redo().run()}
      >
        <Icon name="redo" style={{ fontSize: 16 }} />
      </ToolbarBtn>
    </div>
  );
}

// ─── main page ─────────────────────────────────────────────────────────────────

const TYPE_FILTERS: { k: DraftFilter; l: string }[] = [
  { k: "all",           l: "全部"   },
  { k: "article",       l: "文章"   },
  { k: "topic_writer",  l: "主題寫作" },
  { k: "compilation",   l: "領域綜述" },
  { k: "gap",           l: "缺漏"   },
  { k: "contradiction", l: "矛盾"   },
  { k: "insight",       l: "抽象連結" },
];

function clamp(v: number, lo: number, hi: number) {
  return Math.max(lo, Math.min(hi, v));
}

function ResizeHandle({
  side,
  onDrag,
  disabled = false,
}: {
  side: "left" | "right";
  onDrag: (delta: number) => void;
  disabled?: boolean;
}) {
  const [dragging, setDragging] = useState(false);
  const onMouseDown = (e: React.MouseEvent) => {
    if (disabled) return;
    e.preventDefault();
    let lastX = e.clientX;
    setDragging(true);
    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";
    const onMove = (ev: MouseEvent) => {
      const delta = ev.clientX - lastX;
      lastX = ev.clientX;
      onDrag(side === "left" ? delta : -delta);
    };
    const onUp = () => {
      setDragging(false);
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  };
  if (disabled) return null;
  return (
    <div
      onMouseDown={onMouseDown}
      className="shrink-0 relative group cursor-col-resize"
      style={{ width: 6, background: "transparent", zIndex: 10 }}
      role="separator"
      aria-orientation="vertical"
      title="拖曳調整欄寬"
    >
      <div
        className="absolute top-0 bottom-0 left-1/2 -translate-x-1/2"
        style={{ width: 1, background: "var(--line-2)" }}
      />
      <div
        className="absolute top-0 bottom-0 left-1/2 -translate-x-1/2 transition-opacity"
        style={{
          width: 3,
          background: "var(--accent)",
          opacity: dragging ? 1 : 0,
        }}
      />
      <div
        className="absolute top-0 bottom-0 left-1/2 -translate-x-1/2 opacity-0 group-hover:opacity-100 transition-opacity pointer-events-none"
        style={{ width: 3, background: "var(--accent)" }}
      />
    </div>
  );
}

export default function DraftsPage() {
  const [filter, setFilter] = useState<DraftFilter>("all");
  const [activeId, setActiveId] = useState<string | null>(null);
  // 支援深層連結 /drafts#<draft_id>
  useEffect(() => {
    const applyHash = () => {
      const h = typeof window !== "undefined" ? window.location.hash.slice(1) : "";
      if (h) setActiveId(h);
    };
    applyHash();
    window.addEventListener("hashchange", applyHash);
    return () => window.removeEventListener("hashchange", applyHash);
  }, []);

  // 領域篩選：/drafts?domain=N（知識地圖的領域卡入口）。
  // 歸戶對照表由後端以 meta.note_ids 對當前地圖投票算出，跨領域草稿會掛在多個領域。
  const [domainIdx, setDomainIdx] = useState<number | null>(null);
  useEffect(() => {
    const d = new URLSearchParams(window.location.search).get("domain");
    if (d !== null && /^\d+$/.test(d)) setDomainIdx(Number(d));
  }, []);
  const clearDomain = useCallback(() => {
    setDomainIdx(null);
    const url = new URL(window.location.href);
    url.searchParams.delete("domain");
    window.history.replaceState(null, "", url.toString());
  }, []);
  const { data: draftDomains } = useQuery({
    queryKey: ["leiden-draft-domains"],
    queryFn: () => api.leiden.draftDomains(),
    enabled: domainIdx !== null,
    staleTime: 60_000,
  });
  // null = 不篩選（沒選領域或對照表還沒載入，先顯示全部）
  const domainSet = useMemo(() => {
    if (domainIdx === null || !draftDomains) return null;
    const s = new Set<string>();
    for (const [id, idxs] of Object.entries(draftDomains.assignments)) {
      if (idxs.includes(domainIdx)) s.add(id);
    }
    return s;
  }, [domainIdx, draftDomains]);
  const domainName = domainIdx === null
    ? null
    : draftDomains?.domains.find((d) => d.idx === domainIdx)?.name ?? null;
  const [showAI, setShowAI] = useState(false);
  const [continueNonce, setContinueNonce] = useState(0);
  const [showLeft, setShowLeft] = useState(true);
  const [focusMode, setFocusMode] = useState(false);
  const [wordGoal, setWordGoal] = useState(0); // 0 = 關閉；其餘為目標字數
  const [dirty, setDirty] = useState(false);
  const [genToast, setGenToast] = useState<string | null>(null);
  // toast 附帶的一鍵動作（如風格潤飾後的「還原原文」）；每次新 toast 都會清掉舊動作，避免殘留
  const [toastAction, setToastAction] = useState<{ label: string; run: () => void } | null>(null);
  const toastTimerRef = useRef<number | undefined>(undefined);
  const showToast = useCallback(
    (msg: string, action?: { label: string; run: () => void }, ms = 6000) => {
      if (toastTimerRef.current) window.clearTimeout(toastTimerRef.current);
      setGenToast(msg);
      setToastAction(action ?? null);
      toastTimerRef.current = window.setTimeout(() => {
        setGenToast(null);
        setToastAction(null);
      }, ms);
    },
    []
  );
  const dirtyRef = useRef(false);
  useEffect(() => { dirtyRef.current = dirty; }, [dirty]);

  // 視窗窄（貼齊到半邊以下）時自動收起左側清單，只留文章；拉寬回來再展開（W2-4 重排不縮放）
  useEffect(() => {
    const mq = window.matchMedia("(max-width: 900px)");
    const apply = (m: MediaQueryList | MediaQueryListEvent) => { if (m.matches) setShowLeft(false); else if (!focusMode) setShowLeft(true); };
    apply(mq);
    mq.addEventListener("change", apply);
    return () => mq.removeEventListener("change", apply);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // 專注模式：一鍵收起左右兩欄，Esc 退出
  const enterFocus = useCallback(() => { setShowLeft(false); setShowAI(false); setFocusMode(true); }, []);
  const exitFocus = useCallback(() => { setShowLeft(true); setFocusMode(false); }, []);
  useEffect(() => {
    if (!focusMode) return;
    const h = (e: KeyboardEvent) => { if (e.key === "Escape") exitFocus(); };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [focusMode, exitFocus]);

  // 字數目標：記住上次設定
  useEffect(() => {
    const v = Number(localStorage.getItem("draftWordGoal") || "0");
    if (v > 0) setWordGoal(v);
  }, []);
  useEffect(() => { localStorage.setItem("draftWordGoal", String(wordGoal)); }, [wordGoal]);
  const cycleWordGoal = useCallback(() => {
    const steps = [0, 600, 1200, 2400];
    setWordGoal((g) => steps[(steps.indexOf(g) + 1) % steps.length] ?? 0);
  }, []);

  const [sourceNote, setSourceNote] = useState<Note | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const [ctxMenu, setCtxMenu] = useState<{ x: number; y: number; draft: DraftListItem } | null>(null);
  const [autoSaved, setAutoSaved] = useState(false);
  const titleRef = useRef<HTMLHeadingElement>(null);
  const lastLoadedRef = useRef<{ draftId: string | null; title: string; contentLoaded: boolean }>({
    draftId: null,
    title: "",
    contentLoaded: false,
  });
  // Refs to avoid stale closures in TipTap callbacks
  const saveDraftRef = useRef<((payload: { content?: string; title?: string }) => void) | null>(null);
  const sourcesBlockRef = useRef<string>("");
  const activeDraftRef = useRef<DraftListItem | null>(null as DraftListItem | null);
  const isSettingContentRef = useRef(false);
  const autosave = useAutosave(1200);
  const autosaveRef = useRef(autosave);
  useEffect(() => { autosaveRef.current = autosave; });

  const [leftWidth, setLeftWidth] = useState<number>(() => {
    if (typeof window === "undefined") return 240;
    const v = Number(window.localStorage.getItem("drafts.leftWidth"));
    return Number.isFinite(v) && v > 0 ? v : 240;
  });
  const [rightWidth, setRightWidth] = useState<number>(() => {
    if (typeof window === "undefined") return 280;
    const v = Number(window.localStorage.getItem("drafts.rightWidth"));
    return Number.isFinite(v) && v > 0 ? v : 280;
  });
  useEffect(() => {
    window.localStorage.setItem("drafts.leftWidth", String(leftWidth));
  }, [leftWidth]);
  useEffect(() => {
    window.localStorage.setItem("drafts.rightWidth", String(rightWidth));
  }, [rightWidth]);

  const qc = useQueryClient();

  const { data: articles, isFetching: fa } = useQuery({
    queryKey: ["drafts", "article"],
    queryFn: () => api.drafts.listAll("article"),
    staleTime: 30_000,
  });
  const { data: gaps, isFetching: fg } = useQuery({
    queryKey: ["drafts", "gap"],
    queryFn: () => api.drafts.listAll("gap"),
    staleTime: 30_000,
  });
  const { data: contras, isFetching: fc } = useQuery({
    queryKey: ["drafts", "contradiction"],
    queryFn: () => api.drafts.listAll("contradiction"),
    staleTime: 30_000,
  });
  const { data: insights, isFetching: fi } = useQuery({
    queryKey: ["drafts", "insight"],
    queryFn: () => api.drafts.listAll("insight"),
    staleTime: 30_000,
  });
  const { data: compilations, isFetching: fp } = useQuery({
    queryKey: ["drafts", "compilation"],
    queryFn: () => api.drafts.listAll("compilation"),
    staleTime: 30_000,
  });

  const isFetching = fa || fg || fc || fi || fp;

  // 領域篩選套在最上游：後面的分類籤計數與清單都只看領域內的草稿
  const inDomain = useCallback(
    (d: DraftListItem) => !domainSet || domainSet.has(d.id),
    [domainSet]
  );
  const articlesF = useMemo(() => (articles ?? []).filter(inDomain), [articles, inDomain]);
  const gapsF = useMemo(() => (gaps ?? []).filter(inDomain), [gaps, inDomain]);
  const contrasF = useMemo(() => (contras ?? []).filter(inDomain), [contras, inDomain]);
  const insightsF = useMemo(() => (insights ?? []).filter(inDomain), [insights, inDomain]);
  const compilationsF = useMemo(() => (compilations ?? []).filter(inDomain), [compilations, inDomain]);

  const allDrafts = useMemo(() => {
    return [...articlesF, ...compilationsF, ...gapsF, ...contrasF, ...insightsF].sort(
      (x, y) => new Date(y.updated_at).getTime() - new Date(x.updated_at).getTime()
    );
  }, [articlesF, compilationsF, gapsF, contrasF, insightsF]);

  const topicDrafts = useMemo(
    () => articlesF.filter(isTopicWriter),
    [articlesF]
  );
  const regularArticles = useMemo(
    () => articlesF.filter((draft) => !isTopicWriter(draft)),
    [articlesF]
  );

  // 刪除不跳確認框：先從清單藏起來、toast 給 6 秒「復原」，時間到才真的送 DELETE（W2-12）
  const [hiddenDraftIds, setHiddenDraftIds] = useState<Set<string>>(new Set());
  const visibleDrafts = useMemo(() => {
    let list: DraftListItem[];
    if (filter === "all") list = allDrafts;
    else if (filter === "article") list = regularArticles;
    else if (filter === "topic_writer") list = topicDrafts;
    else if (filter === "compilation") list = compilationsF;
    else if (filter === "gap") list = gapsF;
    else if (filter === "contradiction") list = contrasF;
    else list = insightsF;
    return hiddenDraftIds.size ? list.filter((d) => !hiddenDraftIds.has(d.id)) : list;
  }, [filter, allDrafts, regularArticles, topicDrafts, compilationsF, gapsF, contrasF, insightsF, hiddenDraftIds]);

  // 清單增量渲染：679 篇一次塞進 DOM 會頓，先出 80 筆，捲到底自動補
  const LIST_BATCH = 80;
  const [listLimit, setListLimit] = useState(LIST_BATCH);
  useEffect(() => { setListLimit(LIST_BATCH); }, [filter, domainIdx]);
  const listEndRef = useRef<HTMLDivElement | null>(null);
  const listScrollRef = useRef<HTMLDivElement | null>(null);
  const hasMoreDrafts = visibleDrafts.length > listLimit;
  useEffect(() => {
    if (!hasMoreDrafts) return;
    const el = listEndRef.current;
    if (!el) return;
    const obs = new IntersectionObserver(
      (entries) => { if (entries.some((e) => e.isIntersecting)) setListLimit((l) => l + LIST_BATCH); },
      { root: listScrollRef.current, rootMargin: "300px" }
    );
    obs.observe(el);
    return () => obs.disconnect();
  }, [hasMoreDrafts, listLimit]);

  // 穩定的 callback，讓 DraftListRow 的 memo 生效
  const handleSelectDraft = useCallback((id: string) => { setActiveId(id); setDirty(false); }, []);
  const handleCtxDraft = useCallback((e: React.MouseEvent, d: DraftListItem) => {
    e.preventDefault();
    setCtxMenu({ x: e.clientX, y: e.clientY, draft: d });
  }, []);

  const activeDraft = useMemo(
    () => allDrafts.find((d) => d.id === activeId) ?? visibleDrafts[0] ?? null,
    [activeId, allDrafts, visibleDrafts]
  );

  // Count gap / contradiction drafts for the same cluster as the active article draft
  const clusterInsights = useMemo(() => {
    if (!activeDraft || activeDraft.draft_type !== "article" || !activeDraft.cluster_id) {
      return { gapCount: 0, contraCount: 0 };
    }
    const cid = activeDraft.cluster_id;
    const gapCount = (gaps ?? []).filter((d) => d.cluster_id === cid).length;
    const contraCount = (contras ?? []).filter((d) => d.cluster_id === cid).length;
    return { gapCount, contraCount };
  }, [activeDraft, gaps, contras]);

  const activeDraftId = activeDraft?.id ?? null;
  const activeTitle = activeDraft?.title ?? "";

  // 清單不再帶全文：開啟中的草稿另外從詳情端點抓 content
  const { data: activeDetail } = useQuery({
    queryKey: ["draft", activeDraftId],
    queryFn: () => api.drafts.get(activeDraftId!),
    enabled: !!activeDraftId,
    staleTime: 30_000,
    // 潤飾若在使用者離開此頁後才完成（onSuccess 沒跑到），後端已存新內容；
    // 重新進來時強制重抓，確保看到的是伺服器上的最新版而非舊快取
    refetchOnMount: "always",
  });

  const { body: bodyRaw, sourcesBlock } = useMemo(
    () => activeDetail ? splitDraftContent(activeDetail.content ?? "") : { body: "", sourcesBlock: "" },
    [activeDetail]
  );
  const bodyHtml = useMemo(() => markdownToHtmlBody(bodyRaw), [bodyRaw]);
  const sourceItems: DraftSourceItem[] = useMemo(
    () => (typeof window !== "undefined" ? parseDraftSourceItems(sourcesBlock) : []),
    [sourcesBlock]
  );

  const { mutate: saveDraft, isPending: saving } = useMutation({
    mutationFn: ({ content, title }: { content?: string; title?: string }) =>
      api.drafts.update(activeDraft!.id, { content, title }),
    onSuccess: (updated) => {
      qc.setQueryData(["draft", updated.id], updated);
      qc.invalidateQueries({ queryKey: ["drafts", updated.draft_type] });
      setDirty(false);
      setAutoSaved(true);
      setTimeout(() => setAutoSaved(false), 2000);
    },
  });

  // Keep refs in sync so TipTap callbacks (created once) can access fresh values
  useEffect(() => { saveDraftRef.current = saveDraft; });
  useEffect(() => { sourcesBlockRef.current = sourcesBlock; }, [sourcesBlock]);
  useEffect(() => { activeDraftRef.current = activeDraft; }, [activeDraft]);

  // ── TipTap editor ──
  const editor = useEditor({
    extensions: [
      StarterKit,
      UnderlineExt,
      LinkExt.configure({ openOnClick: false }),
      TextAlignExt.configure({ types: ["heading", "paragraph"] }),
      PlaceholderExt.configure({ placeholder: "開始撰寫⋯" }),
      // 存回 markdown 而非 HTML（html:true 讓舊的 HTML 草稿仍能載入，漸進遷移）
      Markdown.configure({ html: true, tightLists: true, bulletListMarker: "-", linkify: false, breaks: true, transformPastedText: true }),
      FootnoteRefs,
    ],
    content: bodyRaw,
    immediatelyRender: false,
    editorProps: {
      // 攔截正文裡 [n] 註腳（現在是 decoration，不是 <a>）的點擊，捲到對應來源卡
      handleClick(_view, _pos, event) {
        const ref = (event.target as HTMLElement).closest(".footnote-ref") as HTMLElement | null;
        if (!ref) return false;
        event.preventDefault();
        const n = ref.getAttribute("data-footnote");
        if (n && scrollRef.current) {
          const el = document.getElementById(`source-ref-${n}`);
          if (el) {
            const containerTop = scrollRef.current.getBoundingClientRect().top;
            const elTop = el.getBoundingClientRect().top;
            scrollRef.current.scrollBy({ top: elTop - containerTop - 80, behavior: "smooth" });
          }
        }
        return true; // tell ProseMirror: event fully handled, stop further processing
      },
    },
    onUpdate: ({ editor: e }) => {
      if (isSettingContentRef.current) return;
      setDirty(true);
      dirtyRef.current = true;
      // debounce 自動存：打字停下約 1.2 秒後寫回，不必等失焦
      autosaveRef.current?.schedule(() => {
        if (!activeDraftRef.current || !dirtyRef.current) return;
        const md = editorMarkdown(e);
        const full = sourcesBlockRef.current ? `${md}\n\n${sourcesBlockRef.current}` : md;
        saveDraftRef.current?.({ content: full });
      });
    },
    onBlur: () => {
      // 失焦時把尚未觸發的 debounce 存檔立刻 flush
      autosaveRef.current?.flush();
    },
  }, []);

  // Sync TipTap content and title when the active draft changes.
  // content 走詳情端點非同步載入：切換草稿先清空，等 activeDetail 到了再 setContent。
  useEffect(() => {
    const prev = lastLoadedRef.current;
    const draftChanged = prev.draftId !== activeDraftId;
    const externalTitleChanged = !dirtyRef.current && prev.title !== activeTitle;
    const detailReady = !!activeDetail && activeDetail.id === activeDraftId;

    if (editor && !editor.isDestroyed) {
      if (detailReady && (draftChanged || !prev.contentLoaded)) {
        isSettingContentRef.current = true;
        editor.commands.setContent(bodyRaw); // bodyRaw 是 markdown，由 tiptap-markdown 解析
        isSettingContentRef.current = false;
        lastLoadedRef.current.contentLoaded = true;
      } else if (draftChanged) {
        isSettingContentRef.current = true;
        editor.commands.setContent("");
        isSettingContentRef.current = false;
        lastLoadedRef.current.contentLoaded = false;
      }
    }
    if (titleRef.current && (draftChanged || externalTitleChanged)) {
      titleRef.current.textContent = activeTitle || "(無標題草稿)";
    }
    if (draftChanged || externalTitleChanged) {
      lastLoadedRef.current.draftId = activeDraftId;
      lastLoadedRef.current.title = activeTitle;
      if (draftChanged) {
        dirtyRef.current = false;
        setDirty(false);
      }
    }
  }, [activeDraftId, activeTitle, bodyRaw, editor, activeDetail]);

  const { mutate: deleteDraft } = useMutation({
    mutationFn: (d: DraftListItem) => api.drafts.delete(d.id),
    onSuccess: (_res, d) => {
      qc.removeQueries({ queryKey: ["draft", d.id] });
      qc.invalidateQueries({ queryKey: ["drafts", d.draft_type] });
      setHiddenDraftIds((h) => { const n = new Set(h); n.delete(d.id); return n; });
    },
  });
  const pendingDeleteRef = useRef<{ d: DraftListItem; timer: number } | null>(null);
  const requestDelete = useCallback((d: DraftListItem) => {
    const prev = pendingDeleteRef.current;
    if (prev) { window.clearTimeout(prev.timer); deleteDraft(prev.d); }
    setHiddenDraftIds((h) => new Set([...Array.from(h), d.id]));
    setActiveId((cur) => (cur === d.id ? null : cur));
    const timer = window.setTimeout(() => { pendingDeleteRef.current = null; deleteDraft(d); }, 6000);
    pendingDeleteRef.current = { d, timer };
    showToast(`已刪除「${d.title ?? "未命名"}」`, {
      label: "復原",
      run: () => {
        window.clearTimeout(timer);
        pendingDeleteRef.current = null;
        setHiddenDraftIds((h) => { const n = new Set(h); n.delete(d.id); return n; });
        setActiveId(d.id);
      },
    }, 6000);
  }, [deleteDraft, showToast]);
  useEffect(() => () => { const p = pendingDeleteRef.current; if (p) { window.clearTimeout(p.timer); deleteDraft(p.d); } }, [deleteDraft]);

  // 生成是背景進行；用心跳輪詢讓使用者「看得到它在動」，不再按了像沒反應
  const [genActive, setGenActive] = useState(false);
  const genStartedRef = useRef(0);
  const { data: genStatus } = useQuery({
    queryKey: ["auto-generation-status"],
    queryFn: () => api.drafts.getAutoGenerationStatus(),
    enabled: genActive,
    refetchInterval: genActive ? 3000 : false,
  });

  const { mutate: generateDraft, isPending: generating } = useMutation({
    // 一次生一小批並發（後端 chain=False 只生文章、有界並發），多篇快速冒出來，貼近舊模式手感
    mutationFn: () => api.drafts.generateLeiden(5),
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ["drafts", "article"] });
      if (res.queued > 0) {
        genStartedRef.current = Date.now();
        setGenActive(true);
        showToast(`已開始生成 ${res.queued} 篇文章（背景進行，每篇約 30–60 秒），完成會自動出現在列表`, undefined, 8000);
      } else if (res.eligible_pairs === 0) {
        showToast(`目前沒有達標的領域子題（子題筆記需 ≥ ${res.min_notes} 則）`);
      } else {
        showToast("符合條件的領域子題都已生成過草稿了");
      }
    },
    onError: () => {
      showToast("草稿生成失敗，請確認後端服務正常", undefined, 5000);
    },
  });

  // 生成領域綜述：把該領域的子題文章骨架往上合成一篇領域級長文（背景執行）
  const { mutate: generateCompilation, isPending: compiling } = useMutation({
    mutationFn: () => api.drafts.generateCompilation(),
    onSuccess: (res) => {
      if (res.queued > 0) {
        genStartedRef.current = Date.now();
        setGenActive(true);
        showToast(`開始合成「${res.domain_name || "領域"}」的綜述（${res.articles} 篇子題文章，背景進行）`, undefined, 8000);
      } else if (res.reason === "no_eligible_domain") {
        showToast("還沒有領域累積出足夠的子題文章（門檻可在 config 調 compilation_min_articles）", undefined, 6000);
      } else if (res.skipped === "up_to_date") {
        showToast("各領域的綜述都是最新的，來源文章沒變不重複生成");
      } else if (res.skipped === "inflight") {
        showToast("這個領域的綜述正在合成中，等它完成就會出現在列表");
      } else if (res.skipped?.startsWith("articles<")) {
        showToast(`「${res.domain_name || "該領域"}」的子題文章還不夠（需 ${res.skipped.split("<")[1]} 篇以上）`);
      } else {
        showToast("目前沒有可合成的領域");
      }
    },
    onError: () => {
      showToast("領域綜述生成失敗，請確認後端服務正常", undefined, 5000);
    },
  });

  // 生成期間定期刷新文章與綜述清單，生成好會自動冒出來
  useEffect(() => {
    if (!genActive) return;
    const iv = window.setInterval(() => {
      qc.invalidateQueries({ queryKey: ["drafts", "article"] });
      qc.invalidateQueries({ queryKey: ["drafts", "compilation"] });
    }, 5000);
    return () => window.clearInterval(iv);
  }, [genActive, qc]);

  // 收尾：心跳顯示這輪已結束（running=false 且至少過了 8 秒），或超過 150 秒上限 → 停止輪詢
  useEffect(() => {
    if (!genActive) return;
    const elapsed = Date.now() - genStartedRef.current;
    const done = genStatus && !genStatus.running && elapsed > 8000;
    if (done || elapsed > 150_000) {
      setGenActive(false);
      qc.invalidateQueries({ queryKey: ["drafts", "article"] });
      qc.invalidateQueries({ queryKey: ["drafts", "compilation"] });
      showToast("草稿生成完成", undefined, 4000);
    }
  }, [genActive, genStatus, qc, showToast]);

  // 版本歷史側欄
  const [versionsOpen, setVersionsOpen] = useState(false);

  // 把後端回傳的草稿內容套回編輯器與快取（風格潤飾、版本還原共用）。
  // 回傳 true 表示這篇正是當前開著的草稿、已即時寫進編輯器；false 表示只更新了快取
  //（潤飾期間使用者已切到別篇），下次打開該篇會從快取取到新內容。
  const applyUpdatedDraft = useCallback((updated: Draft): boolean => {
    // 一律更新快取，確保即使當下沒開這篇，之後打開也是新內容
    qc.setQueryData(["draft", updated.id], updated);
    qc.invalidateQueries({ queryKey: ["drafts", updated.draft_type] });
    qc.invalidateQueries({ queryKey: ["draft-versions", updated.id] });

    // 只有這篇還開著才動編輯器；否則寫進去會覆蓋到別篇正在編輯的內容
    const isActive = activeDraftRef.current?.id === updated.id;
    if (!isActive) return false;

    const { body } = splitDraftContent(updated.content ?? "");
    if (editor && !editor.isDestroyed) {
      isSettingContentRef.current = true;
      editor.commands.setContent(body);
      isSettingContentRef.current = false;
    }
    if (titleRef.current) titleRef.current.textContent = updated.title || "(無標題草稿)";
    dirtyRef.current = false;
    setDirty(false);
    return true;
  }, [editor, qc]);

  // 一鍵還原到某版本（潤飾後反悔用）：直接還原到指定 version id
  const undoToVersion = useCallback(async (draftId: string, versionId: string) => {
    try {
      const restored = await api.drafts.versions.restore(draftId, versionId);
      applyUpdatedDraft(restored);
      showToast("已還原到潤飾前的原文");
    } catch (e) {
      showToast(e instanceof Error ? e.message : "還原失敗");
    }
  }, [applyUpdatedDraft, showToast]);

  // 風格潤飾：入列即回（202），後端背景跑；完成/失敗靠 SSE 通知，輪詢兜底。
  // 早期同步版本會讓前端等好幾分鐘、逾時斷線後後端默默覆寫（使用者以為沒變化）。
  const [styleJob, setStyleJob] = useState<{ jobId: string; draftId: string } | null>(null);
  const styling = !!styleJob && styleJob.draftId === activeDraft?.id;

  const { mutate: applyStyle } = useMutation({
    mutationFn: (styleId: string) =>
      api.drafts.applyStyle(activeDraft!.id, styleId, "strong"),
    onSuccess: (data) => {
      const eta = estimatePolishSeconds(activeDetail?.content) * 2;
      setStyleJob({ jobId: data.job_id, draftId: data.draft_id });
      showToast(`已開始改寫與聲音校對（預計約 ${eta} 秒），完成會通知；期間先不要編輯這篇`, undefined, 10000);
    },
    onError: (e) => {
      showToast(e instanceof Error ? e.message : "風格改寫失敗");
    },
  });

  // 潤飾完成：撈最新草稿刷新編輯器，並給一鍵還原。
  // warnings＝成品有套用但沒完全通過內容保護（遺失了哪個數字…），要醒目提示且停久一點
  const finishStyleJob = useCallback(async (draftId: string, warnings: string[] = []) => {
    setStyleJob(null);
    const riskNote = warnings.length ? `⚠ 這次改寫有風險：${warnings.join("；")}。` : "";
    let updated: Draft;
    try {
      updated = await api.drafts.get(draftId);
    } catch {
      qc.invalidateQueries({ queryKey: ["drafts"] });
      showToast(`風格潤飾已完成並儲存，重新整理後可見。${riskNote}`, undefined, riskNote ? 20000 : undefined);
      return;
    }
    const isActive = applyUpdatedDraft(updated);
    // 潤飾期間已切到別篇：不搶編輯器，只提示已存好，回到那篇即是新內容
    if (!isActive) {
      showToast(`「${updated.title ?? "另一篇草稿"}」的風格潤飾已完成並儲存，可從「版本」還原。${riskNote}`, undefined, riskNote ? 20000 : undefined);
      return;
    }
    // 撈出剛剛存的「潤飾前」快照，讓 toast 直接給一鍵還原
    let undoId: string | null = null;
    try {
      const versions = await api.drafts.versions.list(updated.id);
      undoId = versions.find((v) => v.version_type === "before_style_polish")?.id ?? null;
    } catch { /* 撈不到版本就退化成純提示，仍可從「版本」還原 */ }
    if (undoId) {
      showToast(
        riskNote ? `已用風格重寫整篇。${riskNote}不放心就還原` : "已用風格重寫整篇",
        { label: "↩ 還原原文", run: () => undoToVersion(updated.id, undoId!) },
        riskNote ? 30000 : 12000
      );
    } else {
      showToast(`已用風格重寫，原文已存進版本歷史，可從「版本」還原。${riskNote}`, undefined, riskNote ? 20000 : undefined);
    }
  }, [applyUpdatedDraft, qc, showToast, undoToVersion]);

  // 主要通知路徑：全域 SSE 扇出的 window 事件（AppShell 唯一連線）
  useEffect(() => {
    if (!styleJob) return;
    const onSse = (e: Event) => {
      const data = (e as CustomEvent).detail as Record<string, unknown> & { type: string };
      if (data.job_id !== styleJob.jobId) return;
      if (data.type === "style_polish_done") {
        void finishStyleJob(styleJob.draftId, (data.warnings as string[]) ?? []);
      } else if (data.type === "style_polish_failed") {
        setStyleJob(null);
        showToast(String(data.message || "風格潤飾失敗"));
      }
    };
    window.addEventListener("ainote:sse", onSse);
    return () => window.removeEventListener("ainote:sse", onSse);
  }, [styleJob, finishStyleJob, showToast]);

  // 兜底路徑：SSE 斷線時每 15 秒輪詢一次 job 狀態
  useEffect(() => {
    if (!styleJob) return;
    const timer = setInterval(async () => {
      try {
        const job = await api.drafts.styleJobStatus(styleJob.jobId);
        if (job.status === "done") {
          void finishStyleJob(styleJob.draftId, job.warnings ?? []);
        } else if (job.status === "failed") {
          setStyleJob(null);
          showToast(job.error || "風格潤飾失敗");
        }
      } catch (err) {
        // 404 = 後端重啟、job 註冊表歸零；再輪詢也不會有結果
        if (err instanceof Error && err.message.includes("找不到這個潤飾任務")) {
          setStyleJob(null);
          showToast("後端已重啟，潤飾狀態遺失。可從「版本」確認這篇有沒有套用成功");
        }
      }
    }, 15_000);
    return () => clearInterval(timer);
  }, [styleJob, finishStyleJob, showToast]);

  // 「更多」選單（匯出、刪除）：點擊開關，點外面關
  const [moreOpen, setMoreOpen] = useState(false);
  const moreMenuRef = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    if (!moreOpen) return;
    const onDown = (e: MouseEvent) => { if (moreMenuRef.current && !moreMenuRef.current.contains(e.target as Node)) setMoreOpen(false); };
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setMoreOpen(false); };
    window.addEventListener("mousedown", onDown);
    window.addEventListener("keydown", onKey);
    return () => { window.removeEventListener("mousedown", onDown); window.removeEventListener("keydown", onKey); };
  }, [moreOpen]);

  // 選取浮動工具條：滑鼠選字自動浮出；鍵盤選字用 Ctrl+. 叫出（必要功能不能只靠滑過／滑鼠）
  const [selRect, setSelRect] = useState<{ top: number; left: number } | null>(null);
  const [selToolbarOpen, setSelToolbarOpen] = useState(false);
  const toggleSelToolbar = useCallback(() => {
    if (!editor) return;
    const { from, to } = editor.state.selection;
    if (from === to) { showToast("先選一段文字，再按改寫", undefined, 3000); return; }
    setSelToolbarOpen((v) => !v);
  }, [editor, showToast]);
  useEffect(() => {
    if (!editor) return;
    const update = () => {
      const { from, to, empty } = editor.state.selection;
      if (empty) { setSelRect(null); setSelToolbarOpen(false); return; }
      const start = editor.view.coordsAtPos(from);
      const end = editor.view.coordsAtPos(to);
      const host = scrollRef.current?.getBoundingClientRect();
      if (!host) return;
      setSelRect({
        top: Math.min(start.top, end.top) - host.top + (scrollRef.current?.scrollTop ?? 0),
        left: Math.max(12, Math.min(start.left, end.left) - host.left),
      });
      setSelToolbarOpen(true);
    };
    editor.on("selectionUpdate", update);
    return () => { editor.off("selectionUpdate", update); };
  }, [editor]);
  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key === ".") { e.preventDefault(); toggleSelToolbar(); }
      if (e.key === "Escape" && selToolbarOpen) setSelToolbarOpen(false);
    };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [toggleSelToolbar, selToolbarOpen]);
  // Ctrl+S（AppShell 攔下瀏覽器的「另存網頁」後廣播）：排隊中的自動存檔立刻寫回
  useEffect(() => {
    const h = () => autosaveRef.current?.flush();
    window.addEventListener("sunji:save", h);
    return () => window.removeEventListener("sunji:save", h);
  }, []);

  // 底部「問這篇文章」：送出就打開右欄並把問題交給寫作夥伴
  const [askDraftText, setAskDraftText] = useState("");
  const [pendingAsk, setPendingAsk] = useState<{ text: string; nonce: number } | null>(null);
  const submitAsk = useCallback(() => {
    const t = askDraftText.trim();
    if (!t) return;
    setShowAI(true);
    setPendingAsk((p) => ({ text: t, nonce: (p?.nonce ?? 0) + 1 }));
    setAskDraftText("");
  }, [askDraftText]);

  // 快速動作：對編輯器選取的段落做 AI 改寫，結果直接替換選取範圍
  const [quickActionRunning, setQuickActionRunning] = useState<string | null>(null);
  const handleQuickAction = useCallback(async (action: string) => {
    if (!editor || quickActionRunning) return;
    const { from, to } = editor.state.selection;
    if (from === to) {
      showToast("先在草稿裡選取一段文字，再按快速動作", undefined, 4000);
      return;
    }
    const selected = editor.state.doc.textBetween(from, to, "\n").trim();
    if (!selected) return;
    setQuickActionRunning(action);
    try {
      const { result } = await api.drafts.transform(selected, action);
      editor.chain().focus().insertContentAt({ from, to }, result).run();
      dirtyRef.current = true;
      setDirty(true);
      showToast("已改寫選取段落", undefined, 4000);
    } catch (e) {
      showToast(e instanceof Error ? e.message : "改寫失敗", undefined, 5000);
    } finally {
      setQuickActionRunning(null);
    }
  }, [editor, quickActionRunning, showToast]);

  const wordCount = useMemo(() => {
    if (!bodyRaw) return 0;
    return bodyRaw
      .replace(/^#+\s+/gm, "")
      .replace(/[*_`~>\-\[\]()#]/g, "")
      .replace(/\s+/g, "")
      .length;
  }, [bodyRaw]);


  return (
    <div className="flex relative" style={{ height: "100vh" }}
      onClick={() => ctxMenu && setCtxMenu(null)}
    >
      {/* Right-click context menu */}
      {ctxMenu && (
        <div
          className="fixed z-50 rounded-xl shadow-2xl py-1.5"
          style={{ top: ctxMenu.y, left: ctxMenu.x, background: "var(--paper)", border: "1px solid var(--line)", minWidth: 160 }}
          onClick={(e) => e.stopPropagation()}
        >
          <button
            className="w-full text-left px-4 py-2 text-[12.5px] hover:bg-black/5 flex items-center gap-2"
            onClick={() => { setActiveId(ctxMenu.draft.id); setCtxMenu(null); }}
          >
            <Icon name="open_in_full" style={{ fontSize: 14 }} />開啟
          </button>
          <ExportMenuItems
            draftId={ctxMenu.draft.id}
            itemClassName="w-full text-left px-4 py-2 text-[12.5px] hover:bg-black/5 flex items-center gap-2"
            iconSize={14}
            onPick={() => setCtxMenu(null)}
          />
          <div className="my-1 mx-3" style={{ height: 1, background: "var(--line-2)" }} />
          <button
            className="w-full text-left px-4 py-2 text-[12.5px] hover:bg-black/5 flex items-center gap-2"
            style={{ color: "oklch(0.5 0.18 25)" }}
            onClick={() => { requestDelete(ctxMenu.draft); setCtxMenu(null); }}
          >
            <Icon name="delete" style={{ fontSize: 14 }} />刪除草稿
          </button>
        </div>
      )}

      {/* ── Left panel ── */}
      <div
        className="shrink-0 flex flex-col overflow-hidden hairline-r"
        style={{ width: showLeft ? leftWidth : 0, background: "var(--canvas)", overflow: "hidden" }}
      >
        {/* Header */}
        <div className="px-4 pt-5 pb-3 hairline-b shrink-0 flex items-center justify-between">
          <div>
            <h2 className="font-serif font-medium" style={{ fontSize: 15 }}>草稿</h2>
          </div>
        </div>

        {/* 領域篩選籤（從知識地圖的領域卡進來時出現） */}
        {domainIdx !== null && (
          <div className="px-3 pt-2 shrink-0">
            <div
              className="flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-[11.5px]"
              style={{ background: "var(--canvas-dim)", color: "var(--ink-2)", border: "1px solid var(--line-2)" }}
            >
              <Icon name="map" className="shrink-0" filled style={{ fontSize: 13, color: "var(--accent)" }} />
              <span className="flex-1 truncate" title={domainName ?? undefined}>
                領域：{domainName ?? (draftDomains ? `領域 ${domainIdx}` : "載入中⋯")}
              </span>
              <button
                onClick={clearDomain}
                title="取消領域篩選，顯示全部草稿"
                className="shrink-0 w-[18px] h-[18px] flex items-center justify-center rounded hover:bg-black/10"
                style={{ color: "var(--ink-3)" }}
              >
                <Icon name="close" style={{ fontSize: 13 }} />
              </button>
            </div>
          </div>
        )}

        {/* Type filter */}
        <div className="px-3 pt-2 pb-2 flex gap-1 flex-wrap shrink-0">
          {TYPE_FILTERS.map(({ k, l }) => {
            const count = k === "all" ? allDrafts.length
              : k === "article" ? regularArticles.length
              : k === "topic_writer" ? topicDrafts.length
              : k === "compilation" ? compilationsF.length
              : k === "gap" ? gapsF.length
              : k === "contradiction" ? contrasF.length
              : insightsF.length;
            return (
              <button key={k} onClick={() => setFilter(k)}
                className="text-[11px] px-2.5 h-6 rounded-full transition-colors"
                style={{
                  background: filter === k ? "var(--ink)" : "transparent",
                  color: filter === k ? "var(--paper)" : "var(--ink-3)",
                  border: `1px solid ${filter === k ? "var(--ink)" : "var(--line-2)"}`,
                }}>
                {l}{count > 0 ? ` · ${count}` : ""}
              </button>
            );
          })}
        </div>

        {/* Draft items */}
        <div ref={listScrollRef} className="flex-1 overflow-y-auto py-1">
          {isFetching && visibleDrafts.length === 0 ? (
            Array.from({ length: 4 }).map((_, i) => (
              <div key={i} className="mx-3 mb-2 shimmer rounded-lg" style={{ height: 80 }} />
            ))
          ) : visibleDrafts.length === 0 ? (
            <div className="px-4 py-8 text-center">
              <p className="text-[12px] leading-relaxed" style={{ color: "var(--ink-4)" }}>
                {domainIdx !== null
                  ? "這個領域還沒有這類草稿。"
                  : <>還沒有草稿。當某個主題的筆記累積夠多，<br />AI 會自動整理成文章草稿出現在這裡。</>}
              </p>
            </div>
          ) : (
            <>
              {visibleDrafts.slice(0, listLimit).map((d) => (
                <DraftListRow
                  key={d.id}
                  d={d}
                  isActive={d.id === activeDraftId}
                  preview={d.preview}
                  onSelect={handleSelectDraft}
                  onCtx={handleCtxDraft}
                />
              ))}
              {hasMoreDrafts && (
                <div ref={listEndRef} className="px-4 py-3 text-center">
                  <button
                    onClick={() => setListLimit((l) => l + LIST_BATCH)}
                    className="text-[11.5px] underline underline-offset-2"
                    style={{ color: "var(--ink-3)" }}
                  >
                    顯示更多（還有 {visibleDrafts.length - listLimit} 篇）
                  </button>
                </div>
              )}
            </>
          )}
        </div>

        {/* Generate button */}
        <div className="shrink-0 p-3 hairline-t">
          <button onClick={() => generateDraft()} disabled={generating || genActive}
            className="w-full btn btn-ink flex items-center justify-center gap-1.5"
            style={{ fontSize: 12 }}>
            <Icon name={genActive || generating ? "progress_activity" : "auto_awesome"} filled
              style={{ fontSize: 14, animation: genActive || generating ? "spin 1s linear infinite" : undefined }} />
            {genActive
              ? `生成中…${genStatus?.generated_session ? `（已生成 ${genStatus.generated_session} 篇）` : "（背景進行）"}`
              : generating ? "啟動生成…" : "生成新草稿"}
          </button>
          <button onClick={() => generateCompilation()} disabled={compiling || genActive}
            className="w-full btn mt-2 flex items-center justify-center gap-1.5"
            style={{ fontSize: 12 }}
            title="把同一領域的多篇子題文章往上合成一篇領域級長文">
            <Icon name={compiling ? "progress_activity" : "library_books"} filled style={{ fontSize: 14 }} />
            {compiling ? "啟動合成…" : "生成領域綜述"}
          </button>
          {genToast && (
            <div
              className="mt-2 rounded-lg px-3 py-2 text-[11px] leading-snug flex items-center gap-2"
              style={{ background: "var(--canvas-dim)", color: "var(--ink-2)" }}
            >
              <span className="flex-1">{genToast}</span>
              {toastAction && (
                <button
                  onClick={() => { toastAction.run(); setGenToast(null); setToastAction(null); }}
                  className="btn btn-ink shrink-0 text-[11px] px-2 py-1"
                >
                  {toastAction.label}
                </button>
              )}
            </div>
          )}
        </div>
      </div>

      <ResizeHandle
        side="left"
        disabled={!showLeft}
        onDrag={(d) => setLeftWidth((w) => clamp(w + d, 180, 420))}
      />

      {/* ── Center panel ── */}
      <div className="flex-1 flex flex-col overflow-hidden" style={{ background: "var(--paper)" }}>
        {activeDraft ? (
          <>
            {/* ── Toolbar ── */}
            <div
              className="shrink-0 px-3 py-1.5 hairline-b flex items-center gap-2 flex-wrap"
              style={{ background: "var(--paper)", minHeight: 44 }}
            >
              {/* Left panel toggle */}
              <button
                onClick={() => setShowLeft((v) => !v)}
                title={showLeft ? "收起草稿清單" : "展開草稿清單"}
                className="shrink-0 w-7 h-7 flex items-center justify-center rounded-md transition-colors hover:bg-black/5"
                style={{ color: "var(--ink-3)" }}
              >
                <Icon name={showLeft ? "left_panel_close" : "left_panel_open"} style={{ fontSize: 16 }} />
              </button>

              {/* Focus mode toggle */}
              <button
                onClick={() => (focusMode ? exitFocus() : enterFocus())}
                title={focusMode ? "退出專注模式 (Esc)" : "專注模式：收起兩側欄"}
                className="shrink-0 w-7 h-7 flex items-center justify-center rounded-md transition-colors hover:bg-black/5"
                style={{ color: focusMode ? "var(--accent)" : "var(--ink-3)" }}
              >
                <Icon name={focusMode ? "fullscreen_exit" : "fullscreen"} style={{ fontSize: 16 }} />
              </button>

              {/* Divider */}
              <div className="shrink-0 w-px h-4" style={{ background: "var(--line-2)" }} />

              {/* cluster / type */}
              {activeDraft.cluster_id && (
                <span className="text-[12px] font-medium truncate" style={{ color: "var(--ink-2)", maxWidth: 140 }}>
                  {activeDraft.cluster_id}
                </span>
              )}
              {(activeDraft.draft_type !== "article" || isTopicWriter(activeDraft)) && (
                <span className={`chip shrink-0 ${typeChipClass(isTopicWriter(activeDraft) ? "topic_writer" : activeDraft.draft_type)}`} style={{ fontSize: 11 }}>
                  {isTopicWriter(activeDraft) ? "主題寫作" : typeLabel(activeDraft.draft_type)}
                </span>
              )}

              <span className="hidden mid:inline font-mono text-[11px] shrink-0" style={{ color: "var(--ink-4)" }}>
                引用 {activeDraft.note_count} 則
              </span>
              <button
                onClick={cycleWordGoal}
                className="hidden mid:inline font-mono text-[11px] shrink-0 rounded px-1 hover:bg-black/5"
                style={{ color: wordGoal && wordCount >= wordGoal ? "var(--accent)" : "var(--ink-4)" }}
                title="點擊切換字數目標（關閉 / 600 / 1200 / 2400）"
              >
                · {wordCount.toLocaleString()}{wordGoal ? ` / ${wordGoal.toLocaleString()}` : ""} 字{wordGoal && wordCount >= wordGoal ? " ✓" : ""}
              </button>

              {/* Auto-save */}
              <div className="flex items-center gap-1 shrink-0">
                <span
                  className="w-1.5 h-1.5 rounded-full shrink-0"
                  style={{
                    background: autoSaved ? "var(--accent)" : dirty ? "var(--warn)" : "var(--line)",
                    transition: "background 0.3s",
                  }}
                />
                <span className="font-mono text-[10.5px]" style={{ color: autoSaved ? "var(--accent)" : dirty ? "var(--warn)" : "var(--ink-4)" }}>
                  {autoSaved ? "自動儲存" : dirty ? "未儲存" : "已儲存"}
                </span>
              </div>

              <div className="flex-1" />

              {/* 風格潤飾：當前風格可下拉切換，按鈕直接用當前風格重寫 */}
              <StylePolishControl
                applying={styling}
                hasContent={!!(activeDetail?.content ?? "").trim()}
                etaSeconds={estimatePolishSeconds(activeDetail?.content)}
                onApply={(styleId) => applyStyle(styleId)}
              />

              {/* 版本歷史 */}
              <button
                onClick={() => setVersionsOpen(true)}
                className="btn shrink-0 flex items-center gap-1"
                style={{ fontSize: 12, background: "var(--canvas-dim)", color: "var(--ink-3)", border: "1px solid var(--line-2)" }}
                title="版本歷史：還原到潤飾前或先前的版本"
              >
                <Icon name="history" style={{ fontSize: 14 }} />
                版本
              </button>

              {/* 改寫選取：看得見的入口；Ctrl+. 是同一件事的快路 */}
              <button
                onClick={() => toggleSelToolbar()}
                className="btn shrink-0 flex items-center gap-1"
                style={{ fontSize: 12, background: selToolbarOpen ? "var(--accent-soft)" : "var(--canvas-dim)", color: selToolbarOpen ? "var(--accent-ink)" : "var(--ink-3)", border: "1px solid var(--line-2)" }}
                title="改寫選取的文字　Ctrl+."
                aria-pressed={selToolbarOpen}
              >
                <Icon name="auto_awesome" style={{ fontSize: 14 }} />
                改寫選取
                <span className="hidden nav:inline text-[10.5px]" style={{ color: "var(--ink-4)" }}>Ctrl .</span>
              </button>

              {/* 更多：匯出、刪除（刪除不跟常用鈕相鄰，W2-3） */}
              <div className="relative shrink-0" ref={moreMenuRef}>
                <button
                  onClick={() => setMoreOpen((v) => !v)}
                  aria-label="更多動作"
                  aria-expanded={moreOpen}
                  className="w-8 h-8 rounded-lg flex items-center justify-center"
                  style={{ background: moreOpen ? "var(--canvas-dim)" : "transparent", color: "var(--ink-3)", border: "1px solid var(--line-2)" }}
                  title="更多：匯出、刪除"
                >
                  <Icon name="more_horiz" style={{ fontSize: 16 }} />
                </button>
                {moreOpen && (
                  <div className="absolute right-0 top-full pt-1" style={{ zIndex: 20 }}>
                    <div className="paper rounded-xl py-1" style={{ width: 188, boxShadow: "0 8px 24px -4px rgba(0,0,0,.15)" }}>
                      <div className="px-3 pt-1.5 pb-1 text-[10.5px]" style={{ color: "var(--ink-4)" }}>匯出</div>
                      <ExportMenuItems
                        draftId={activeDraft.id}
                        itemClassName="flex items-center gap-2 px-3 py-2 text-[12.5px] hover:bg-black/5 rounded-lg mx-1"
                        itemStyle={{ color: "var(--ink-2)" }}
                        onPick={() => setMoreOpen(false)}
                      />
                      <div className="my-1 mx-3" style={{ height: 1, background: "var(--line-2)" }} />
                      <button
                        onClick={() => { setMoreOpen(false); requestDelete(activeDraft); }}
                        className="flex items-center gap-2 px-3 py-2 text-[12.5px] hover:bg-black/5 rounded-lg mx-1 w-[calc(100%-8px)] text-left"
                        style={{ color: "oklch(0.5 0.18 25)" }}
                      >
                        <Icon name="delete" style={{ fontSize: 14 }} />
                        刪除這篇
                      </button>
                    </div>
                  </div>
                )}
              </div>

              {/* Divider */}
              <div className="shrink-0 w-px h-4" style={{ background: "var(--line-2)" }} />

              {/* Right panel toggle */}
              <button
                onClick={() => setShowAI((v) => !v)}
                title={showAI ? "收起 AI 助手" : "展開 AI 助手"}
                className="shrink-0 w-7 h-7 flex items-center justify-center rounded-md transition-colors hover:bg-black/5"
                style={{ color: showAI ? "var(--accent)" : "var(--ink-3)" }}
              >
                <Icon name={showAI ? "right_panel_close" : "right_panel_open"} style={{ fontSize: 16 }} />
              </button>
            </div>

            {/* Format toolbar (TipTap) */}
            {editor && <FormatToolbar editor={editor} />}

            {/* Article body */}
            <div
              ref={scrollRef}
              className="flex-1 overflow-y-auto relative"
              style={{ scrollBehavior: "smooth" }}
              onClick={(e) => {
                // Intercept anchor-link clicks inside the scroll container.
                // Without this, clicking <a href="#source-ref-N"> triggers
                // browser/Next.js page navigation instead of an in-div scroll.
                const target = (e.target as HTMLElement).closest("a[href^='#']") as HTMLAnchorElement | null;
                if (!target) return;
                const id = target.getAttribute("href")?.slice(1);
                if (!id) return;
                e.preventDefault();
                const el = document.getElementById(id);
                if (el && scrollRef.current) {
                  // scrollIntoView relative to the scroll container
                  const containerTop = scrollRef.current.getBoundingClientRect().top;
                  const elTop = el.getBoundingClientRect().top;
                  scrollRef.current.scrollBy({ top: elTop - containerTop - 80, behavior: "smooth" });
                }
              }}
            >
              {/* 選取浮動工具條 */}
              {selRect && selToolbarOpen && (
                <div
                  role="toolbar"
                  aria-label="改寫選取的文字"
                  className="absolute z-20 flex items-center gap-0.5 p-1 rounded-xl"
                  style={{ top: Math.max(8, selRect.top - 48), left: selRect.left, background: "var(--ink)", boxShadow: "0 8px 24px rgba(0,0,0,0.18)" }}
                  onMouseDown={(e) => e.preventDefault()}
                >
                  {QUICK_ACTIONS.map(({ k, l }) => {
                    const running = quickActionRunning === k;
                    return (
                      <button
                        key={k}
                        onClick={() => handleQuickAction(k)}
                        disabled={quickActionRunning !== null}
                        className="h-8 px-3 rounded-lg text-[12.5px] whitespace-nowrap"
                        style={{ color: "var(--paper)", background: running ? "rgba(255,255,255,.12)" : "transparent", opacity: quickActionRunning && !running ? 0.5 : 1 }}
                      >
                        {running ? "改寫中…" : l}
                      </button>
                    );
                  })}
                  <button
                    onClick={() => { setShowAI(true); setSelToolbarOpen(false); }}
                    className="h-8 px-3 rounded-lg text-[12.5px] whitespace-nowrap"
                    style={{ color: "var(--accent-ink)", filter: "brightness(1.6)" }}
                  >
                    問 AI…
                  </button>
                </div>
              )}
              {/* Paper content area */}
              <div
                className="mx-auto my-6 rounded-2xl"
                style={{
                  maxWidth: 720,
                  background: "var(--paper)",
                  border: "1px solid var(--line-2)",
                  boxShadow: "0 2px 16px -4px rgba(0,0,0,.07)",
                }}
              >
                <div className="px-10 pt-8 pb-10">
                  {/* Title */}
                  <h1
                    ref={titleRef}
                    contentEditable
                    suppressContentEditableWarning
                    className="font-bold mb-2"
                    style={{
                      fontFamily: '"Noto Sans TC", ui-sans-serif, system-ui, sans-serif',
                      fontSize: 28,
                      lineHeight: 1.25,
                      letterSpacing: "-0.015em",
                      color: "var(--ink)",
                    }}
                    onInput={() => setDirty(true)}
                    onBlur={(e) => {
                      if (!activeDraft) return;
                      const newTitle = e.currentTarget.textContent?.trim() ?? "";
                      if (newTitle !== (activeDraft.title ?? "")) saveDraft({ title: newTitle });
                    }}
                  />

                  {/* Meta row */}
                  <div className="flex items-center gap-2 mb-8 font-mono text-[11px]" style={{ color: "var(--ink-4)" }}>
                    <span>更新於 {formatAgo(activeDraft.updated_at)}</span>
                    {wordCount > 0 && <><span>·</span><span>{wordCount.toLocaleString()} 字</span></>}
                    {activeDraft.note_count > 0 && <><span>·</span><span>{activeDraft.note_count} 則來源</span></>}
                  </div>

                  {/* TipTap content editor */}
                  <EditorContent
                    editor={editor}
                    className="draft-prose tiptap-editor"
                  />

                  {/* + 請 AI 繼續寫 */}
                  <div className="mt-8 flex justify-center">
                    <button
                      onClick={() => { setShowAI(true); setContinueNonce((n) => n + 1); }}
                      className="flex items-center gap-2 px-5 py-2 rounded-xl text-[12.5px] transition-all hover-lift"
                      style={{
                        background: "transparent",
                        color: "var(--ink-4)",
                        border: "1.5px dashed var(--line)",
                      }}
                    >
                      <Icon name="add" filled style={{ fontSize: 14, color: "var(--accent)" }} />
                      請 AI 繼續寫
                    </button>
                  </div>
                </div>

                {/* 來源筆記 section */}
                {sourceItems.length > 0 && (
                  <div className="px-10 pb-10 pt-2">
                    <div className="hairline-t pt-8">
                      <h2 className="font-bold mb-4" style={{ fontSize: 17, color: "var(--ink)" }}>來源筆記</h2>
                      <div className="space-y-2.5">
                        {sourceItems.map((item) => (
                          <div
                            key={item.refIndex}
                            id={`source-ref-${item.refIndex}`}
                            onClick={async () => {
                              if (!item.noteId) return;
                              try {
                                const note = await api.notes.get(item.noteId);
                                setSourceNote(note);
                              } catch { /* noteId may be empty */ }
                            }}
                            className={item.noteId ? "cursor-pointer" : ""}
                            style={{
                              borderRadius: 12,
                              border: "1px solid var(--line-2)",
                              background: "var(--canvas)",
                              scrollMarginTop: 80,
                              transition: "border-color .15s",
                            }}
                          >
                            {/* Card header */}
                            <div
                              className="flex items-center gap-2 px-4 py-2.5 hairline-b"
                              style={{ borderRadius: "12px 12px 0 0", background: "var(--canvas-dim)" }}
                            >
                              <Icon name="description" style={{ fontSize: 13, color: "var(--ink-4)" }} />
                              <span className="font-mono text-[10px]" style={{ color: "var(--ink-4)" }}>文字</span>
                              <div className="flex-1" />
                              {item.noteId && (
                                <span className="chip text-[10px]" style={{
                                  background: "var(--accent-soft)", color: "var(--accent)", border: "none", padding: "1px 7px"
                                }}>已完成</span>
                              )}
                            </div>
                            {/* Card body */}
                            <div className="px-4 py-3">
                              <div className="flex items-start gap-2">
                                <span className="font-mono text-[11px] font-bold shrink-0 mt-0.5" style={{ color: "var(--ink-3)" }}>
                                  [{item.refIndex}]
                                </span>
                                <div className="flex-1 min-w-0">
                                  <div className="font-medium text-[13.5px]" style={{ color: "var(--ink)" }}>
                                    {item.title}
                                  </div>
                                  {item.preview && (
                                    <p className="text-[12px] mt-1 leading-relaxed" style={{ color: "var(--ink-3)" }}>
                                      「{item.preview.slice(0, 140)}…」
                                    </p>
                                  )}
                                </div>
                                {item.noteId && (
                                  <Icon name="open_in_new" className="shrink-0 mt-0.5" style={{ fontSize: 14, color: "var(--ink-4)" }} />
                                )}
                              </div>
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  </div>
                )}
              </div>
            </div>

            {/* 底部提問：隨時可以問這篇文章，不用先打開右欄 */}
            <div className="shrink-0 px-4 mid:px-6 pb-3 pt-2" style={{ background: "var(--paper)" }}>
              <form
                onSubmit={(e) => { e.preventDefault(); submitAsk(); }}
                className="field mx-auto flex items-center gap-2 rounded-xl pl-4 pr-1.5 py-1.5"
                style={{ maxWidth: 720, background: "var(--canvas)", border: "1px solid var(--line-2)" }}
              >
                <label htmlFor="ask-draft" className="sr-only">問 AI 關於這篇文章</label>
                <input
                  id="ask-draft"
                  value={askDraftText}
                  onChange={(e) => setAskDraftText(e.target.value)}
                  placeholder="問這篇文章，或叫 AI 改哪一段…"
                  className="flex-1 min-w-0 bg-transparent text-[14px]"
                />
                <button
                  type="submit"
                  aria-label="送出"
                  disabled={!askDraftText.trim()}
                  className="w-9 h-9 rounded-lg flex items-center justify-center transition-colors"
                  style={{ background: askDraftText.trim() ? "var(--accent)" : "transparent", color: askDraftText.trim() ? "#fff" : "var(--ink-4)" }}
                >
                  <Icon name="arrow_upward" size={16} />
                </button>
              </form>
            </div>

            {/* Save footer — shows only when there are unsaved changes */}
            {dirty && (
              <div className="shrink-0 px-6 py-3 hairline-t flex items-center justify-end gap-3"
                style={{ background: "var(--paper)" }}>
                <button
                  onMouseDown={(e) => {
                    // 用 onMouseDown + preventDefault 阻止編輯器失焦：否則 onBlur flush 會
                    // 在 onClick 之前先把要捨棄的內容存進後端。取消待存 + 還原成伺服器版本，
                    // 讓「捨棄」真的捨棄，而不是只隱藏頁尾（2026-07-11）。
                    e.preventDefault();
                    autosaveRef.current.cancel();
                    if (editor && !editor.isDestroyed) {
                      isSettingContentRef.current = true;
                      editor.commands.setContent(bodyRaw);
                      isSettingContentRef.current = false;
                    }
                    if (titleRef.current) titleRef.current.textContent = activeTitle || "(無標題草稿)";
                    dirtyRef.current = false;
                    setDirty(false);
                  }}
                  className="btn btn-ghost" style={{ fontSize: 12 }}>
                  捨棄
                </button>
                <button onClick={() => {
                  if (!activeDraft || !editor) return;
                  const md = editorMarkdown(editor);
                  const full = sourcesBlock ? `${md}\n\n${sourcesBlock}` : md;
                  saveDraft({ content: full });
                }}
                  disabled={saving}
                  className="btn btn-ink" style={{ fontSize: 12 }}>
                  <Icon name="check" filled style={{ fontSize: 14 }} />
                  {saving ? "儲存中…" : "儲存變更"}
                </button>
              </div>
            )}
          </>
        ) : (
          <div className="flex-1 flex flex-col items-center justify-center text-center p-12">
            <Icon name="auto_stories" className="mb-4" style={{ fontSize: 40, color: "var(--ink-4)" }} />
            <h2 className="font-serif font-medium mb-2" style={{ fontSize: 22 }}>選一份草稿開始閱讀</h2>
            <p className="text-[14px]" style={{ color: "var(--ink-3)", maxWidth: 320 }}>
              從左側選取草稿，或點擊「生成新草稿」讓 AI 整理你的筆記。
            </p>
          </div>
        )}
      </div>

      <ResizeHandle
        side="right"
        disabled={!(showAI && activeDraft)}
        onDrag={(d) => setRightWidth((w) => clamp(w + d, 220, 560))}
      />

      {/* ── Right panel: Writing Partner ── */}
      <div
        className="shrink-0 flex flex-col overflow-hidden hairline-l"
        style={{ width: showAI && activeDraft ? rightWidth : 0, background: "var(--canvas)", overflow: "hidden" }}
      >
        {activeDetail && (
          <WritingPartner
            key={activeDetail.id}
            draft={activeDetail}
            bodyHtml={bodyHtml}
            gapCount={clusterInsights.gapCount}
            contraCount={clusterInsights.contraCount}
            continueNonce={continueNonce}
            pendingAsk={pendingAsk}
            onQuickAction={handleQuickAction}
            quickActionRunning={quickActionRunning}
          />
        )}
      </div>

      {/* ── Source note modal ── */}
      {sourceNote && (
        <NoteDetailModal
          note={sourceNote}
          onClose={() => setSourceNote(null)}
          onNotePatched={(n) => setSourceNote(n)}
          onOpenRelated={async (id) => {
            try { setSourceNote(await api.notes.get(id)); } catch { }
          }}
        />
      )}

      {/* ── 版本歷史側欄 ── */}
      <VersionHistoryDialog
        open={versionsOpen}
        draftId={activeDraftId}
        onClose={() => setVersionsOpen(false)}
        onRestored={(updated) => { applyUpdatedDraft(updated); showToast("已還原到選定的版本"); }}
      />
    </div>
  );
}
