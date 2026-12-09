"use client";

import { useState, useRef, useCallback, useMemo, useEffect, memo } from "react";
import { toast } from "@/lib/toast";
import { useEscape } from "@/lib/escapeStack";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api, type Draft, type DraftListItem, type DraftType, type Note, type RelatedDraft, API_PUBLIC_BASE } from "@/lib/api";
import { formatAgo } from "@/lib/time";
import { useAutosave } from "@/lib/useAutosave";
import { NoteDetailModal } from "@/components/notes/NoteDetailModal";
import { StylePolishControl, estimatePolishSeconds } from "@/components/drafts/StylePolishControl";
import { VersionHistoryDialog } from "@/components/drafts/VersionHistoryDialog";
import { ExportButton, ExportMenuItems } from "@/components/drafts/ExportMenu";
import { CitationCard } from "@/components/drafts/CitationCard";
import { useDraftPath, draftLead } from "@/components/drafts/useDraftPath";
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
import { Icon, type IconName } from "@/components/ui/Icon";
import { Mascot } from "@/components/mascot/Mascot";
import { useCoachHint } from "@/components/coach/CoachProvider";
import { ContextMenu } from "@/components/ui/ContextMenu";
import { throttleLatest } from "@/lib/throttleLatest";

// ─── helpers ──────────────────────────────────────────────────────────────────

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

// 生成失敗的痕跡：LLM 把「對使用者說的話」誤存成草稿（例：「我注意到您提供的筆記中有⋯」）。
// 只做顯示層標記提醒刪除重生，不動資料。
const FAILURE_OPENERS = /^(我注意到|我需要|我無法|很抱歉|抱歉|對不起|請提供|請先|您好|你好[，,、])/;
function looksLikeFailedGeneration(d: DraftListItem): boolean {
  return FAILURE_OPENERS.test((d.title ?? "").trim());
}

// 列表標題去套語：類型 chip 已經標了「矛盾／缺漏」，標題裡的
// 「XX主題的矛盾與衝突分析」只留「XX」，一眼掃得出主題。詳情頁保留原標題。
function listTitle(d: DraftListItem): string {
  const t = (d.title ?? "").trim();
  if (!t) return "(無標題文章)";
  if (d.draft_type !== "gap" && d.draft_type !== "contradiction") return t;
  const m = t.match(
    /^(.+?)(?:：這批筆記|這批筆記)?(?:主題|觀點|論述|相關筆記|筆記群|筆記)?的?(?:矛盾與?衝突分析|知識缺漏分析)$/
  );
  return m?.[1] ? m[1] : t;
}

// 類型 chip 一律中性灰（12/09 綠色減量）；一般文章不掛 chip，只有別種才標出來。
function showTypeChip(d: Pick<DraftListItem, "draft_type" | "meta">): boolean {
  return d.draft_type !== "article" || isTopicWriter(d);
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
      aria-current={isActive ? "true" : undefined}
      className="row art-row">
      <span className="art-row-title" title={d.title ?? undefined}>
        {listTitle(d)}
      </span>
      {preview && <span className="art-row-preview">{preview}</span>}
      <span className="art-row-meta">
        {showTypeChip(d) && <span className="chip">{draftLabel(d)}</span>}
        {d.is_stale && (
          <span className="chip chip-warn"
            title="這個領域的子題文章有新增或重寫過，可以重新生成這篇綜述">
            來源已更新
          </span>
        )}
        {looksLikeFailedGeneration(d) && (
          <span className="chip chip-warn"
            title="這篇開頭像是 AI 對你說的話，不像文章，多半是生成失敗留下來的。建議右鍵刪掉再重新生成">
            疑似生成失敗
          </span>
        )}
        <span>
          {formatAgo(d.updated_at)}・{d.draft_type === "compilation" ? `${d.note_count} 篇來源文章` : `${d.note_count} 則來源`}
        </span>
      </span>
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
      <p className="tabular-nums text-xs mb-2" style={{ color: "var(--ap-text-2)" }}>
        相關文章
      </p>
      <div className="space-y-1.5">
        {related.map((r: RelatedDraft) => (
          <a
            key={r.id}
            href={`/drafts#${r.id}`}
            className="flex items-start gap-2 rounded-xl px-3 py-2.5 transition-colors hover-lift cursor-pointer"
            style={{ background: "var(--ap-fill)", textDecoration: "none" }}
          >
            <Icon name="article" className="shrink-0 mt-0.5" filled style={{ fontSize: 13, color: "var(--ap-text-3)" }} />
            <div className="flex-1 min-w-0">
              <p className="text-sm font-medium leading-snug" style={{ color: "var(--ap-text-body)" }}>
                {r.title ?? "(無標題)"}
              </p>
              <p className="tabular-nums text-xs mt-0.5" style={{ color: "var(--ap-text-2)" }}>
                {/* 主題沒名字時後端回 id 前 8 碼，那種不給人看 */}
                {r.cluster_label && !/^[0-9a-f-]{8}$/i.test(r.cluster_label) ? `${r.cluster_label} · ` : ""}{Math.round(r.similarity * 100)}% 相似
              </p>
            </div>
            <Icon name="arrow_forward" className="shrink-0 mt-0.5" filled style={{ fontSize: 13, color: "var(--ap-text-3)" }} />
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
] satisfies { k: string; l: string; icon: IconName }[];

const CONTINUE_PROMPT = "接著目前草稿的結尾往下續寫一段，延續原本的語氣、結構與論點，不要重複已經寫過的內容。";

function WritingPartner({
  draft,
  bodyHtml,
  gapCount = 0,
  contraCount = 0,
  focusNonce = 0,
  onQuickAction,
  quickActionRunning = null,
}: {
  draft: Draft;
  bodyHtml: string;
  gapCount?: number;
  contraCount?: number;
  /** 每 +1 一次就把游標放進提問框（選字浮動條的「問 AI⋯」、工具列打開夥伴時用） */
  focusNonce?: number;
  onQuickAction: (action: string) => void;
  quickActionRunning?: string | null;
}) {
  const [chatInput, setChatInput] = useState("");
  const [chatHistory, setChatHistory] = useState<{ role: "user" | "ai"; text: string }[]>([]);
  const [streaming, setStreaming] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  // 換篇時元件會重掛；只認掛上之後才變的 nonce，免得一換篇就搶走游標
  const seenFocusNonce = useRef(focusNonce);
  useEffect(() => {
    if (focusNonce === seenFocusNonce.current) return;
    seenFocusNonce.current = focusNonce;
    inputRef.current?.focus();
  }, [focusNonce]);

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
    // 串流中最多每 33 ms 畫一次（審查 #57）
    let aiText = "";
    const paint = throttleLatest(() => {
      setChatHistory((h) => {
        const next = [...h];
        next[next.length - 1] = { role: "ai", text: aiText };
        return next;
      });
    }, 33);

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
              paint.schedule();
            }
          } catch { /* noop */ }
        }
      }
      // 串流結束：把最後一段補畫上去（排隊中的那次可能還沒跑）
      paint.cancel();
      setChatHistory((h) => {
        const next = [...h];
        next[next.length - 1] = { role: "ai", text: aiText };
        return next;
      });
    } catch (e) {
      paint.cancel();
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

  return (
    <div className="flex flex-col h-full overflow-hidden">
      {/* Header */}
      <div className="px-4 py-3 hairline-b shrink-0">
        <div className="flex items-center gap-1.5 mb-0.5">
          <Icon name="auto_awesome" size={16} style={{ color: "var(--ap-accent-text)" }} />
          <h2 className="section-title">寫作夥伴</h2>
        </div>
        <p className="text-sm" style={{ color: "var(--ap-text-2)" }}>
          基於你的 {draft.note_count} 則引用筆記
        </p>
      </div>

      {/* Cluster Insights Banner */}
      {draft.draft_type === "article" && (gapCount > 0 || contraCount > 0) && (
        <div className="paper mx-3 mt-3 mb-0 shrink-0 overflow-hidden">
          <div className="px-3 py-2.5">
            <p className="panel-title mb-2">AI 發現</p>
            <div className="space-y-1.5">
              {gapCount > 0 && (
                <a
                  href="/discoveries?tab=gap"
                  className="flex items-center gap-2 rounded-lg px-3 py-2 cursor-pointer transition-colors hover-lift"
                  style={{ background: "var(--sj-blue-bg)", color: "var(--sj-blue)", textDecoration: "none", display: "flex" }}
                >
                  <Icon name="search_insights" filled style={{ fontSize: 14 }} />
                  <span className="text-sm font-medium flex-1">發現 {gapCount} 個知識缺漏</span>
                  <Icon name="arrow_forward" filled style={{ fontSize: 13, opacity: 0.6 }} />
                </a>
              )}
              {contraCount > 0 && (
                <a
                  href="/discoveries?tab=contradiction"
                  className="flex items-center gap-2 rounded-lg px-3 py-2 cursor-pointer transition-colors hover-lift"
                  style={{ background: "var(--ap-warning-bg)", color: "var(--ap-warning)", textDecoration: "none", display: "flex" }}
                >
                  <Icon name="warning" filled style={{ fontSize: 14 }} />
                  <span className="text-sm font-medium flex-1">發現 {contraCount} 個可能矛盾</span>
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
            <p className="panel-title mb-2">AI 建議</p>
            <div className="space-y-1.5">
              {/* 原本在文章底部的「請 AI 繼續寫」搬到這裡（12/09 改稿入口收成兩個） */}
              <button
                onClick={() => send(CONTINUE_PROMPT)}
                className="paper hover-lift w-full text-left px-3 py-2 text-base flex items-center gap-2"
                style={{ color: "var(--ap-text-body)" }}
              >
                <Icon name="add" size={16} style={{ color: "var(--ap-text-2)" }} />
                接著往下寫一段
              </button>
              {["改寫並強調關鍵論點", "找出邏輯缺口並補強", "加入更多具體例子"].map((s) => (
                <button
                  key={s}
                  onClick={() => send(s)}
                  className="paper hover-lift w-full text-left px-3 py-2 text-base"
                  style={{ color: "var(--ap-text-body)" }}
                >
                  {s}
                </button>
              ))}
            </div>
          </div>

          <div className="px-4 pt-2 pb-3 shrink-0">
            <p className="panel-title mb-1">
              快速動作
            </p>
            <p className="text-xs mb-2.5 leading-relaxed" style={{ color: "var(--ap-text-2)" }}>
              先在文章裡選取一段文字，再按動作，AI 會直接改寫替換。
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
                    className="btn btn-soft btn-sm"
                    style={{ opacity: busy && !running ? 0.5 : 1 }}
                  >
                    <Icon name={running ? "hourglass_top" : icon} style={{ fontSize: 14, color: "var(--ap-text-2)" }} />
                    {running ? "改寫中⋯" : l}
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
              className="text-base rounded-lg px-3 py-2"
              style={{
                maxWidth: "88%",
                background: msg.role === "user" ? "var(--ap-accent)" : "var(--ap-surface)",
                boxShadow: msg.role === "user" ? "none" : "var(--ap-shadow-card)",
                color: msg.role === "user" ? "var(--ap-accent-on)" : "var(--ap-text-body)",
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

      {/* 聊過一輪後上面的建議會收起來；續寫與快速動作留一排小按鈕，隨時還按得到 */}
      {chatHistory.length > 0 && (
        <div className="shrink-0 px-3 pt-2 flex flex-wrap gap-1.5">
          <button
            onClick={() => send(CONTINUE_PROMPT)}
            disabled={streaming}
            className="btn btn-soft btn-sm"
            title="接著文章的結尾往下寫一段"
          >
            <Icon name="add" style={{ fontSize: 14, color: "var(--ap-text-2)" }} />
            接著往下寫一段
          </button>
          {QUICK_ACTIONS.map(({ k, l, icon }) => {
            const running = quickActionRunning === k;
            const busy = quickActionRunning !== null;
            return (
              <button
                key={k}
                onClick={() => onQuickAction(k)}
                disabled={busy}
                className="btn btn-soft btn-sm"
                title="先在文章裡選取一段文字，再按這裡改寫替換"
                style={{ opacity: busy && !running ? 0.5 : 1 }}
              >
                <Icon name={running ? "hourglass_top" : icon} style={{ fontSize: 14, color: "var(--ap-text-2)" }} />
                {running ? "改寫中⋯" : l}
              </button>
            );
          })}
        </div>
      )}

      {/* Chat input */}
      <div className="shrink-0 px-3 py-3 hairline-t">
        <div
          className="field flex items-end gap-2 rounded-lg pl-3 pr-1 py-1"
          style={{ background: "var(--ap-fill)" }}
        >
          <label htmlFor="ask-draft" className="sr-only">問這篇文章</label>
          <textarea
            id="ask-draft"
            ref={inputRef}
            value={chatInput}
            onChange={(e) => setChatInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.nativeEvent.isComposing) return;
              if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(chatInput); }
            }}
            placeholder="問這篇文章，或叫 AI 改哪一段⋯"
            rows={1}
            className="flex-1 bg-transparent resize-none text-base"
            style={{ lineHeight: 1.6, maxHeight: 80, padding: "var(--sp-1_5) 0" }}
          />
          {streaming ? (
            <button onClick={() => abortRef.current?.abort()}
              className="btn-send" >
              <Icon name="stop" filled style={{ fontSize: 13 }} />
            </button>
          ) : (
            <button disabled={!chatInput.trim()} onClick={() => send(chatInput)}
              className="btn-send" >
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
    <button aria-pressed={!!active}
      type="button"
      title={title}
      onMouseDown={(e) => { e.preventDefault(); onClick(); }}
      className="btn-icon" >
      {children}
    </button>
  );
}

function FormatToolbar({ editor }: { editor: TiptapEditor }) {
  return (
    // 12/09：不再固定佔一排，改成編輯正文時浮在閱讀面頂端（外層 .art-format-dock 控制顯示）
    <div role="toolbar" aria-label="文字格式">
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

      <div className="w-px h-4 mx-1 shrink-0" style={{ background: "var(--ap-sep-soft)" }} />

      <ToolbarBtn
        title="標題 2 (Ctrl+Alt+2)"
        active={editor.isActive("heading", { level: 2 })}
        onClick={() => editor.chain().focus().toggleHeading({ level: 2 }).run()}
      >
        <span className="font-bold" style={{ fontSize: "var(--fs-small)" }}>H2</span>
      </ToolbarBtn>
      <ToolbarBtn
        title="標題 3 (Ctrl+Alt+3)"
        active={editor.isActive("heading", { level: 3 })}
        onClick={() => editor.chain().focus().toggleHeading({ level: 3 }).run()}
      >
        <span className="font-bold" style={{ fontSize: "var(--fs-small)" }}>H3</span>
      </ToolbarBtn>

      <div className="w-px h-4 mx-1 shrink-0" style={{ background: "var(--ap-sep-soft)" }} />

      <ToolbarBtn
        title="引用 (Ctrl+Shift+B)"
        active={editor.isActive("blockquote")}
        onClick={() => editor.chain().focus().toggleBlockquote().run()}
      >
        <Icon name="format_quote" style={{ fontSize: 16 }} />
      </ToolbarBtn>
      <ToolbarBtn
        title="項目清單 (Ctrl+Shift+8)"
        active={editor.isActive("bulletList")}
        onClick={() => editor.chain().focus().toggleBulletList().run()}
      >
        <Icon name="format_list_bulleted" style={{ fontSize: 16 }} />
      </ToolbarBtn>
      <ToolbarBtn
        title="程式碼 (Ctrl+E)"
        active={editor.isActive("code")}
        onClick={() => editor.chain().focus().toggleCode().run()}
      >
        <Icon name="code" style={{ fontSize: 16 }} />
      </ToolbarBtn>

      <div className="w-px h-4 mx-1 shrink-0" style={{ background: "var(--ap-sep-soft)" }} />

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

// 左欄分段（12/09）：預設只看文章。缺漏、矛盾、抽象連結不是文章，只在「全部」出現，
// 「全部」底下再用小膠囊細分，原本七種篩選都還在。
type ListSeg = "articles" | "compilation" | "all";
const LIST_SEGS: { k: ListSeg; l: string }[] = [
  { k: "articles",    l: "文章" },
  { k: "compilation", l: "綜述" },
  { k: "all",         l: "全部" },
];
const ALL_SUBFILTERS: { k: DraftFilter; l: string }[] = [
  { k: "all",           l: "不限"   },
  { k: "article",       l: "一般文章" },
  { k: "topic_writer",  l: "主題寫作" },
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
      style={{ width: 6, margin: "0 -3px", background: "transparent", zIndex: 10 }}
      role="separator"
      aria-orientation="vertical"
      title="拖曳調整欄寬"
    >
      <div
        className="absolute top-0 bottom-0 left-1/2 -translate-x-1/2 transition-opacity"
        style={{
          width: 2,
          background: "var(--ap-accent)",
          opacity: dragging ? 1 : 0,
        }}
      />
      <div
        className="absolute top-0 bottom-0 left-1/2 -translate-x-1/2 opacity-0 group-hover:opacity-100 transition-opacity pointer-events-none"
        style={{ width: 2, background: "var(--ap-accent)" }}
      />
    </div>
  );
}

export default function DraftsPage() {
  const [seg, setSeg] = useState<ListSeg>("articles");
  // 「全部」底下的細分；只在 seg === "all" 時作用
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
  // 反過來也要同步：在清單點了別篇，網址的 #id 跟著換。
  // 不然頁內連結（引用卡→筆記→用在這些文章、相關文章）指回舊的那篇時，#id 沒變、hashchange 不觸發，點了沒反應
  useEffect(() => {
    if (!activeId || window.location.hash.slice(1) === activeId) return;
    window.history.replaceState(window.history.state, "", `#${activeId}`);
  }, [activeId]);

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
  // 工具列路徑「領域 › 子題」也要用，所以一律載入（以前只在領域篩選時才抓）
  const { data: draftDomains } = useQuery({
    queryKey: ["leiden-draft-domains"],
    queryFn: () => api.leiden.draftDomains(),
    staleTime: 60_000,
  });
  // 點路徑上的領域：清單只留這個領域的文章（跟知識地圖的 /drafts?domain=N 同一套）
  const applyDomain = useCallback((idx: number) => {
    setDomainIdx(idx);
    const url = new URL(window.location.href);
    url.searchParams.set("domain", String(idx));
    window.history.replaceState(null, "", url.toString());
  }, []);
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
  const [showLeft, setShowLeft] = useState(true);
  const [focusMode, setFocusMode] = useState(false);
  const [wordGoal, setWordGoal] = useState(0); // 0 = 關閉；其餘為目標字數
  const [dirty, setDirty] = useState(false);
  // 這頁的訊息走全站 toast（審查 #60）；原本塞在左欄底的那塊拿掉。動作（如「還原原文」）跟著 toast 走
  const showToast = useCallback(
    (msg: string, action?: { label: string; run: () => void }, ms = 6000) => {
      toast(msg, { tone: /失敗|錯誤|不夠|沒有/.test(msg) ? "info" : "ok", action, duration: ms, key: "drafts" });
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
  useEscape(focusMode, exitFocus);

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
  const openSourceNote = useCallback(async (noteId: string) => {
    if (!noteId) return;
    try {
      setSourceNote(await api.notes.get(noteId));
    } catch { /* noteId may be empty */ }
  }, []);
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
  const listFor = useCallback((f: DraftFilter): DraftListItem[] => {
    if (f === "all") return allDrafts;
    if (f === "article") return regularArticles;
    if (f === "topic_writer") return topicDrafts;
    if (f === "compilation") return compilationsF;
    if (f === "gap") return gapsF;
    if (f === "contradiction") return contrasF;
    return insightsF;
  }, [allDrafts, regularArticles, topicDrafts, compilationsF, gapsF, contrasF, insightsF]);

  const visibleDrafts = useMemo(() => {
    const list = seg === "articles" ? articlesF : seg === "compilation" ? compilationsF : listFor(filter);
    return hiddenDraftIds.size ? list.filter((d) => !hiddenDraftIds.has(d.id)) : list;
  }, [seg, filter, articlesF, compilationsF, listFor, hiddenDraftIds]);

  // 清單增量渲染：679 篇一次塞進 DOM 會頓，先出 80 筆，捲到底自動補
  const LIST_BATCH = 80;
  const [listLimit, setListLimit] = useState(LIST_BATCH);
  useEffect(() => { setListLimit(LIST_BATCH); }, [seg, filter, domainIdx]);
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
  // 第一次打開一篇有內容的文章時，照一下「改成我的風格」
  useCoachHint("hint.polish", !!(activeDetail?.content ?? "").trim());

  const { body: bodyRaw, sourcesBlock } = useMemo(
    () => activeDetail ? splitDraftContent(activeDetail.content ?? "") : { body: "", sourcesBlock: "" },
    [activeDetail]
  );
  const bodyHtml = useMemo(() => markdownToHtmlBody(bodyRaw), [bodyRaw]);
  const sourceItems: DraftSourceItem[] = useMemo(
    () => (typeof window !== "undefined" ? parseDraftSourceItems(sourcesBlock) : []),
    [sourcesBlock]
  );
  const detailForActive = activeDetail && activeDetail.id === activeDraftId ? activeDetail : null;
  const draftPath = useDraftPath(detailForActive, draftDomains);
  const lead = draftLead(detailForActive);

  // 引用卡：點正文 [n] 原地打開。位置相對於閱讀面的捲動容器
  const [cite, setCite] = useState<{ index: number; top: number; left: number } | null>(null);
  const citeAnchorRef = useRef<HTMLElement | null>(null);
  const closeCite = useCallback(() => {
    citeAnchorRef.current?.classList.remove("is-cite-open");
    citeAnchorRef.current = null;
    setCite(null);
  }, []);
  useEffect(() => { closeCite(); }, [activeDraftId, closeCite]);
  /** 打開第 index 則來源的引用卡；anchor 是被點的 [n]（沒有就對齊 fallback 元素） */
  const openCite = useCallback((index: number, anchor: HTMLElement | null) => {
    const host = scrollRef.current;
    if (!host || !anchor) return;
    citeAnchorRef.current?.classList.remove("is-cite-open");
    if (anchor.classList.contains("footnote-ref")) {
      anchor.classList.add("is-cite-open");
      citeAnchorRef.current = anchor;
    } else {
      citeAnchorRef.current = null;
    }
    const r = anchor.getBoundingClientRect();
    const h = host.getBoundingClientRect();
    const CARD_W = 360;
    const left = Math.max(12, Math.min(r.left - h.left + r.width / 2 - CARD_W / 2, h.width - CARD_W - 12));
    setCite({ index, top: r.bottom - h.top + host.scrollTop + 8, left });
  }, []);
  // 編輯器的 handleClick 只建立一次，用 ref 拿最新的來源清單
  const footnoteClickRef = useRef<(n: number, el: HTMLElement) => boolean>(() => false);
  footnoteClickRef.current = (n, el) => {
    const i = sourceItems.findIndex((it) => it.refIndex === n);
    if (i < 0) return false;
    openCite(i, el);
    return true;
  };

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
      // 攔截正文裡 [n] 註腳（現在是 decoration，不是 <a>）的點擊：原地打開引用卡；
      // 來源區解析不到這一則時，退回舊行為捲到對應來源
      handleClick(_view, _pos, event) {
        const ref = (event.target as HTMLElement).closest(".footnote-ref") as HTMLElement | null;
        if (!ref) return false;
        event.preventDefault();
        const n = ref.getAttribute("data-footnote");
        if (n && footnoteClickRef.current(Number(n), ref)) return true;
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
      titleRef.current.textContent = activeTitle || "(無標題文章)";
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
        showToast(`開始寫 ${res.queued} 篇文章，每篇大約 30 到 60 秒，寫好會自己出現在清單`, undefined, 8000);
      } else if (res.eligible_pairs === 0) {
        showToast(`現在沒有夠寫一篇的子題：一個子題要有 ${res.min_notes} 則以上還沒寫過的筆記`);
      } else {
        showToast("夠寫的子題都已經寫成文章了");
      }
    },
    onError: () => {
      showToast("文章生成失敗：連不上筍記的背景服務，等一下再試", undefined, 5000);
    },
  });

  // 生成領域綜述：把該領域的子題文章骨架往上合成一篇領域級長文（背景執行）
  const { mutate: generateCompilation, isPending: compiling } = useMutation({
    mutationFn: () => api.drafts.generateCompilation(),
    onSuccess: (res) => {
      if (res.queued > 0) {
        genStartedRef.current = Date.now();
        setGenActive(true);
        showToast(`開始把「${res.domain_name || "這個領域"}」的 ${res.articles} 篇文章合成一篇綜述，寫好會出現在清單`, undefined, 8000);
      } else if (res.reason === "no_eligible_domain") {
        showToast("還沒有哪個領域的文章夠多，可以合成綜述。等文章再多長幾篇", undefined, 6000);
      } else if (res.skipped === "up_to_date") {
        showToast("每個領域的綜述都是最新的，來源文章沒變，不重寫");
      } else if (res.skipped === "inflight") {
        showToast("這個領域的綜述正在寫，寫好就會出現在清單");
      } else if (res.skipped?.startsWith("articles<")) {
        showToast(`「${res.domain_name || "這個領域"}」的文章還不夠，要 ${res.skipped.split("<")[1]} 篇以上才能合成綜述`);
      } else {
        showToast("現在沒有可以合成綜述的領域");
      }
    },
    onError: () => {
      showToast("綜述生成失敗：連不上筍記的背景服務，等一下再試", undefined, 5000);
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
      showToast("文章生成完成", undefined, 4000);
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
    if (titleRef.current) titleRef.current.textContent = updated.title || "(無標題文章)";
    dirtyRef.current = false;
    setDirty(false);
    return true;
  }, [editor, qc]);

  // 一鍵還原到某版本（潤飾後反悔用）：直接還原到指定 version id
  const undoToVersion = useCallback(async (draftId: string, versionId: string) => {
    try {
      const restored = await api.drafts.versions.restore(draftId, versionId);
      applyUpdatedDraft(restored);
      showToast("已還原到改寫前的原文");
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
  // warnings＝成品有套用但沒完全通過內容保護（遺失了哪個數字⋯），要醒目提示且停久一點
  const finishStyleJob = useCallback(async (draftId: string, warnings: string[] = []) => {
    setStyleJob(null);
    const riskNote = warnings.length ? `⚠ 這次改寫有風險：${warnings.join("；")}。` : "";
    let updated: Draft;
    try {
      updated = await api.drafts.get(draftId);
    } catch {
      qc.invalidateQueries({ queryKey: ["drafts"] });
      showToast(`風格改寫完成並已儲存，重新整理後可見。${riskNote}`, undefined, riskNote ? 20000 : undefined);
      return;
    }
    const isActive = applyUpdatedDraft(updated);
    // 潤飾期間已切到別篇：不搶編輯器，只提示已存好，回到那篇即是新內容
    if (!isActive) {
      showToast(`「${updated.title ?? "另一篇文章"}」的風格改寫完成並已儲存，可從「版本」還原。${riskNote}`, undefined, riskNote ? 20000 : undefined);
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
        riskNote ? `已用風格改寫整篇。${riskNote}不放心就還原` : "已用風格改寫整篇",
        { label: "↩ 還原原文", run: () => undoToVersion(updated.id, undoId!) },
        riskNote ? 30000 : 12000
      );
    } else {
      showToast(`已用風格改寫，原文已存進版本歷史，可從「版本」還原。${riskNote}`, undefined, riskNote ? 20000 : undefined);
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
        showToast(String(data.message || "風格改寫失敗"));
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
          showToast(job.error || "風格改寫失敗");
        }
      } catch (err) {
        // 404 = 後端重啟、job 註冊表歸零；再輪詢也不會有結果
        if (err instanceof Error && (err.message.includes("找不到這個改寫任務") || err.message.includes("找不到這個潤飾任務"))) {
          setStyleJob(null);
          showToast("筍記剛重新啟動，改寫進度沒接上。可以從「版本」看這篇有沒有改好");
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
    window.addEventListener("mousedown", onDown);
    return () => { window.removeEventListener("mousedown", onDown); };
  }, [moreOpen]);
  useEscape(moreOpen, () => setMoreOpen(false));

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
    };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [toggleSelToolbar]);
  useEscape(selToolbarOpen, () => setSelToolbarOpen(false));
  // Ctrl+S（AppShell 攔下瀏覽器的「另存網頁」後廣播）：排隊中的自動存檔立刻寫回
  useEffect(() => {
    const h = () => autosaveRef.current?.flush();
    window.addEventListener("sunji:save", h);
    return () => window.removeEventListener("sunji:save", h);
  }, []);

  // 底部提問框搬進寫作夥伴（12/09）：要問就打開夥伴、游標直接進它的提問框
  const [partnerFocusNonce, setPartnerFocusNonce] = useState(0);
  const openPartnerAndAsk = useCallback(() => {
    setShowAI(true);
    setPartnerFocusNonce((n) => n + 1);
  }, []);

  // 格式列只在編輯正文時浮出來
  const [editorFocused, setEditorFocused] = useState(false);
  useEffect(() => {
    if (!editor) return;
    const onFocus = () => setEditorFocused(true);
    const onBlur = () => setEditorFocused(false);
    editor.on("focus", onFocus);
    editor.on("blur", onBlur);
    return () => { editor.off("focus", onFocus); editor.off("blur", onBlur); };
  }, [editor]);

  // 快速動作：對編輯器選取的段落做 AI 改寫，結果直接替換選取範圍
  const [quickActionRunning, setQuickActionRunning] = useState<string | null>(null);
  const handleQuickAction = useCallback(async (action: string) => {
    if (!editor || quickActionRunning) return;
    const { from, to } = editor.state.selection;
    if (from === to) {
      showToast("先在文章裡選取一段文字，再按快速動作", undefined, 4000);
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
    // overflow-hidden：收起來的寫作夥伴面板停在右邊界外，沒鎖住會撐出橫向捲軸，
    // 瀏覽器照網址 #id 捲動時就把整頁往上推，文章工具列跑到頂列底下
    <div className="flex relative overflow-hidden" style={{ height: "calc(100vh - var(--shell-toolbar-h))" }}
      onClick={() => ctxMenu && setCtxMenu(null)}
    >
      {/* Right-click context menu */}
      {ctxMenu && (
        <ContextMenu x={ctxMenu.x} y={ctxMenu.y} onClose={() => setCtxMenu(null)}>
          <button
            role="menuitem"
            className="menu-item"
            onClick={() => { setActiveId(ctxMenu.draft.id); setCtxMenu(null); }}
          >
            <Icon name="open_in_full" size={16} />開啟
          </button>
          <div className="menu-divider" />
          <div className="menu-label">匯出</div>
          <ExportMenuItems
            draftId={ctxMenu.draft.id}
            itemClassName="menu-item"
            iconSize={16}
            onPick={() => setCtxMenu(null)}
          />
          <div className="menu-divider" />
          <button
            role="menuitem"
            className="menu-item is-danger"
            onClick={() => { requestDelete(ctxMenu.draft); setCtxMenu(null); }}
          >
            <Icon name="delete" size={16} />刪除文章
          </button>
        </ContextMenu>
      )}

      {/* ── Left panel ── */}
      <div
        className="shrink-0 flex flex-col overflow-hidden hairline-r"
        style={{ width: showLeft ? leftWidth : 0, background: "var(--ap-surface-2)", overflow: "hidden" }}
      >
        {/* 欄首：名字與篇數 */}
        <div className="art-list-head">
          <h1 className="page-title">文章</h1>
          <span className="art-list-count">{visibleDrafts.length.toLocaleString()} 篇</span>
        </div>

        <div className="px-3 pb-2.5 shrink-0 flex flex-col gap-2 hairline-b">
          {/* 領域篩選籤（從知識地圖的領域卡、或工具列路徑上的領域進來時出現） */}
          {domainIdx !== null && (
            <div
              className="flex items-center gap-1.5 rounded-md pl-2.5 pr-1 h-7 text-sm"
              style={{ background: "var(--ap-fill)", color: "var(--ap-text-body)" }}
            >
              <Icon name="map" className="shrink-0" size={14} />
              <span className="flex-1 truncate" title={domainName ?? undefined}>
                領域：{domainName ?? (draftDomains ? `領域 ${domainIdx}` : "載入中⋯")}
              </span>
              <button
                onClick={clearDomain}
                title="取消領域篩選，顯示全部文章"
                aria-label="取消領域篩選"
                className="btn-icon btn-icon-sm"
                style={{ color: "inherit" }}
              >
                <Icon name="close" size={14} />
              </button>
            </div>
          )}

          {/* 分段：文章（預設）／綜述／全部 */}
          <div className="seg art-seg" role="group" aria-label="清單類型">
            {LIST_SEGS.map(({ k, l }) => {
              const count = k === "articles" ? articlesF.length : k === "compilation" ? compilationsF.length : allDrafts.length;
              return (
                <button
                  key={k}
                  className="seg-item"
                  aria-pressed={seg === k}
                  onClick={() => setSeg(k)}
                  title={`${l}：${count.toLocaleString()} 篇`}
                >
                  {l}
                </button>
              );
            })}
          </div>

          {/* 「全部」底下再細分 */}
          {seg === "all" && (
            <div className="art-subfilters" role="group" aria-label="細分類型">
              {ALL_SUBFILTERS.map(({ k, l }) => {
                const count = listFor(k).length;
                return (
                  <button aria-pressed={filter === k} key={k} onClick={() => setFilter(k)} className="chip-toggle">
                    {l}{count > 0 ? ` · ${count}` : ""}
                  </button>
                );
              })}
            </div>
          )}
        </div>

        {/* Draft items */}
        <div ref={listScrollRef} className="flex-1 overflow-y-auto py-2">
          {isFetching && visibleDrafts.length === 0 ? (
            Array.from({ length: 4 }).map((_, i) => (
              <div key={i} className="mx-2 mb-1 shimmer rounded-md" style={{ height: 72 }} />
            ))
          ) : visibleDrafts.length === 0 ? (
            <div className="px-4 py-8 text-center">
              <Mascot action="shrug" size={104} className="mx-auto mb-3" />
              <p className="text-sm leading-relaxed" style={{ color: "var(--ap-text-2)" }}>
                {domainIdx !== null
                  ? "這個領域還沒有這類文章。換個分類，或取消領域篩選。"
                  : seg === "compilation"
                    ? <>還沒有綜述。同一個領域的文章夠多時，<br />可以把它們合成一篇。</>
                    : <>還沒有文章。同一個主題的筆記種夠多，<br />文章會自己長在這裡。</>}
              </p>
              {/* 綜述的生成鈕平常在工具列「⋯」，可是沒選文章時工具列不在，這裡補一個入口 */}
              {domainIdx === null && seg === "compilation" && (
                <button
                  onClick={() => generateCompilation()}
                  disabled={compiling || genActive}
                  className="btn mt-3"
                  title="把同一個領域的多篇文章合成一篇領域綜述"
                >
                  <Icon name={compiling ? "progress_activity" : "library_books"} size={16}
                    style={{ animation: compiling ? "spin 1s linear infinite" : undefined }} />
                  {compiling ? "準備合成⋯" : "生成領域綜述"}
                </button>
              )}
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
                    className="btn-link text-xs" >
                    顯示更多（還有 {visibleDrafts.length - listLimit} 篇）
                  </button>
                </div>
              )}
            </>
          )}
        </div>

        {/* 欄尾：生成進度（按鈕搬到工具列的「⋯」）與 AI 發現的入口 */}
        <div className="art-list-foot">
          {(genActive || generating || compiling) && (
            <span role="status" className="flex items-center gap-1.5">
              <Icon name="progress_activity" size={14} style={{ animation: "spin 1s linear infinite" }} />
              {genActive
                ? `正在生成${genStatus?.generated_session ? `，已寫好 ${genStatus.generated_session} 篇` : "⋯"}`
                : "準備開始⋯"}
            </span>
          )}
          <a href="/discoveries">
            缺漏、矛盾、抽象連結在 AI 發現
            <Icon name="arrow_forward" size={12} />
          </a>
        </div>
      </div>

      <ResizeHandle
        side="left"
        disabled={!showLeft}
        onDrag={(d) => setLeftWidth((w) => clamp(w + d, 180, 420))}
      />

      {/* ── Center panel ── */}
      <div className="flex-1 flex flex-col overflow-hidden art-paper">
        {activeDraft ? (
          <>
            {/* ── 一排工具列：路徑、改寫成我的風格、版本、匯出、⋯、寫作夥伴 ── */}
            <div role="toolbar" aria-label="文章工具列" className="art-toolbar">
              {/* Left panel toggle */}
              <button
                onClick={() => setShowLeft((v) => !v)}
                title={showLeft ? "收起文章清單" : "展開文章清單"}
                aria-label={showLeft ? "收起文章清單" : "展開文章清單"}
                className="btn-icon" >
                <Icon name={showLeft ? "left_panel_close" : "left_panel_open"} style={{ fontSize: 16 }} />
              </button>

              {/* Focus mode toggle */}
              <button aria-pressed={focusMode}
                onClick={() => (focusMode ? exitFocus() : enterFocus())}
                title={focusMode ? "退出專注模式 (Esc)" : "專注模式：收起兩側欄"}
                aria-label="專注模式"
                className="btn-icon" >
                <Icon name={focusMode ? "fullscreen_exit" : "fullscreen"} style={{ fontSize: 16 }} />
              </button>

              <div className="art-toolbar-sep" />

              {/* 路徑：領域 › 子題（拿不到就省略）；不是一般文章的再標類型 */}
              <div className="art-path">
                {showTypeChip(activeDraft) && (
                  <span className="chip" style={{ marginRight: "var(--sp-1_5)" }}>
                    {isTopicWriter(activeDraft) ? "主題寫作" : typeLabel(activeDraft.draft_type)}
                  </span>
                )}
                {draftPath.domain && (
                  <>
                    {draftPath.domain.idx !== null ? (
                      <button
                        className="art-path-link"
                        onClick={() => { const i = draftPath.domain?.idx; if (typeof i === "number") applyDomain(i); }}
                        title="清單只看這個領域的文章"
                      >
                        {draftPath.domain.name}
                      </button>
                    ) : (
                      <span title="這個領域在知識地圖重新整理後換了樣子，這裡只留當時的名字">{draftPath.domain.name}</span>
                    )}
                    {draftPath.subtopic && <> › {draftPath.subtopic}</>}
                  </>
                )}
              </div>

              {/* 自動存檔要安靜（W2-12）：打字中是中性的「編輯中⋯」，存好閃一下綠；存檔失敗才由 toast 說 */}
              <span className={`art-saved${autoSaved ? " is-fresh" : ""}`}>
                <span className="art-saved-dot" />
                <span className="art-tb-label">{autoSaved ? "已儲存" : dirty ? "編輯中⋯" : "已儲存"}</span>
              </span>

              {/* 風格潤飾：當前風格可下拉切換，按鈕直接用當前風格重寫 */}
              <div data-coach="drafts.polish" className="shrink-0 flex items-center">
                <StylePolishControl
                  applying={styling}
                  hasContent={!!(activeDetail?.content ?? "").trim()}
                  etaSeconds={estimatePolishSeconds(activeDetail?.content)}
                  onApply={(styleId) => applyStyle(styleId)}
                />
              </div>

              {/* 版本歷史 */}
              <button
                onClick={() => setVersionsOpen(true)}
                className="btn btn-ghost shrink-0" title="版本歷史：還原到改寫前或先前的版本"
              >
                <Icon name="history" size={16} />
                <span className="art-tb-label">版本</span>
              </button>

              {/* 匯出：從「⋯」拿出來（12/09） */}
              <ExportButton draftId={activeDraft.id} />

              {/* 更多：生成、改寫選取、刪除（刪除不跟常用鈕相鄰，W2-3） */}
              <div className="relative shrink-0" ref={moreMenuRef}>
                <button
                  onClick={() => setMoreOpen((v) => !v)}
                  aria-label="更多動作"
                  aria-haspopup="menu"
                  aria-expanded={moreOpen}
                  className="btn-icon" title="更多：生成新文章、改寫選取的文字、刪除"
                >
                  <Icon name="more_horiz" style={{ fontSize: 16 }} />
                </button>
                {moreOpen && (
                  <div className="absolute right-0 top-full pt-1" style={{ zIndex: "var(--z-dropdown)" }}>
                    <div role="menu" className="menu pop-in" style={{ width: 232, transformOrigin: "top right" }}>
                      <button
                        role="menuitem"
                        className="menu-item"
                        disabled={generating || genActive}
                        title="掃一次筆記夠多的主題，把還沒寫的寫成文章"
                        onClick={() => { setMoreOpen(false); generateDraft(); }}
                      >
                        <Icon name="auto_awesome" size={16} />
                        {genActive ? "正在生成⋯" : generating ? "準備開始⋯" : "生成新文章"}
                      </button>
                      <button
                        role="menuitem"
                        className="menu-item"
                        disabled={compiling || genActive}
                        title="把同一個領域的多篇文章合成一篇領域綜述"
                        onClick={() => { setMoreOpen(false); generateCompilation(); }}
                      >
                        <Icon name="library_books" size={16} />
                        {compiling ? "準備合成⋯" : "生成領域綜述"}
                      </button>
                      <div className="menu-divider" />
                      <button
                        role="menuitem"
                        className="menu-item"
                        aria-keyshortcuts="Control+Period"
                        onClick={() => { setMoreOpen(false); toggleSelToolbar(); }}
                      >
                        <Icon name="edit_note" size={16} />
                        改寫選取的文字
                        <span className="art-menu-hint">Ctrl+.</span>
                      </button>
                      <div className="menu-divider" />
                      <button
                        role="menuitem"
                        onClick={() => { setMoreOpen(false); requestDelete(activeDraft); }}
                        className="menu-item is-danger"
                      >
                        <Icon name="delete" size={16} />
                        刪除這篇
                      </button>
                    </div>
                  </div>
                )}
              </div>

              {/* 寫作夥伴：問這篇文章、快速改寫都在這裡 */}
              <button
                aria-pressed={showAI}
                onClick={() => setShowAI((v) => !v)}
                title={showAI ? "收起寫作夥伴" : "打開寫作夥伴：問這篇文章、請 AI 改寫"}
                className="btn btn-ghost shrink-0" >
                <Icon name={showAI ? "right_panel_close" : "right_panel_open"} size={16} />
                <span className="art-tb-label">寫作夥伴</span>
              </button>
            </div>

            {/* Article body */}
            <div
              ref={scrollRef}
              className="art-scroll"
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
              {/* 格式列（TipTap）：編輯正文時才浮出來 */}
              {editor && (
                <div className={`art-format-dock${editorFocused ? " is-on" : ""}`}>
                  <FormatToolbar editor={editor} />
                </div>
              )}

              {/* 選取浮動工具條 */}
              {selRect && selToolbarOpen && (
                <div
                  role="toolbar"
                  aria-label="改寫選取的文字"
                  className="pop-in absolute z-20 flex items-center gap-0.5 p-1 rounded-lg"
                  style={{ top: Math.max(8, selRect.top - 48), left: selRect.left, background: "var(--ap-inverse-bg)", boxShadow: "var(--ap-shadow-menu)" }}
                  onMouseDown={(e) => e.preventDefault()}
                >
                  {QUICK_ACTIONS.map(({ k, l }) => {
                    const running = quickActionRunning === k;
                    return (
                      <button
                        key={k}
                        onClick={() => handleQuickAction(k)}
                        disabled={quickActionRunning !== null}
                        className="toast-action whitespace-nowrap"
                        style={{ background: running ? "var(--sj-on-inverse-hover)" : "transparent", fontWeight: 500, opacity: quickActionRunning && !running ? 0.45 : 1 }}
                      >
                        {running ? "改寫中⋯" : l}
                      </button>
                    );
                  })}
                  <button
                    onClick={() => { openPartnerAndAsk(); setSelToolbarOpen(false); }}
                    className="toast-action whitespace-nowrap"
                  >
                    問 AI⋯
                  </button>
                </div>
              )}

              {/* 引用卡：點 [n] 原地打開 */}
              {cite && sourceItems.length > 0 && (
                <CitationCard
                  items={sourceItems}
                  index={Math.min(cite.index, sourceItems.length - 1)}
                  pos={{ top: cite.top, left: cite.left }}
                  path={draftPath}
                  onIndex={(i) => setCite((c) => (c ? { ...c, index: i } : c))}
                  onClose={closeCite}
                  onOpenNote={(id) => { closeCite(); void openSourceNote(id); }}
                />
              )}

              <article className="art-column">
                {/* eyebrow：領域 › 子題，拿不到就省略 */}
                {draftPath.domain && (
                  <span className="art-eyebrow">
                    {draftPath.domain.name}{draftPath.subtopic ? ` › ${draftPath.subtopic}` : ""}
                  </span>
                )}

                {/* Title */}
                <h1
                  ref={titleRef}
                  contentEditable
                  suppressContentEditableWarning
                  className="article-title"
                  onInput={() => setDirty(true)}
                  // 標題是一行：Enter 確定（失焦就存）、Escape 還原、貼上時把換行壓成空白（審查 #29）
                  onKeyDown={(e) => {
                    if (e.nativeEvent.isComposing) return;
                    if (e.key === "Enter") {
                      e.preventDefault();
                      e.currentTarget.blur();
                    } else if (e.key === "Escape") {
                      e.preventDefault();
                      e.currentTarget.textContent = activeTitle || "(無標題文章)";
                      e.currentTarget.blur();
                    }
                  }}
                  onPaste={(e) => {
                    e.preventDefault();
                    const text = e.clipboardData.getData("text/plain").replace(/\s*[\r\n]+\s*/g, " ");
                    document.execCommand("insertText", false, text);
                  }}
                  onBlur={(e) => {
                    if (!activeDraft) return;
                    const newTitle = e.currentTarget.textContent?.trim() ?? "";
                    if (newTitle !== (activeDraft.title ?? "")) saveDraft({ title: newTitle });
                  }}
                />

                {/* 導言：有摘要才放 */}
                {lead && <p className="art-lead">{lead}</p>}

                {/* Meta row：更新時間、字數（點了切換字數目標）、來源數（點了打開引用卡） */}
                <p className="art-meta">
                  <span>更新於 {formatAgo(activeDraft.updated_at)}</span>
                  <span aria-hidden="true">・</span>
                  <button
                    onClick={cycleWordGoal}
                    className={`art-meta-btn${wordGoal && wordCount >= wordGoal ? " is-goal-met" : ""}`}
                    title="點一下切換字數目標（關閉 / 600 / 1200 / 2400）"
                  >
                    {wordCount.toLocaleString()}{wordGoal ? ` / ${wordGoal.toLocaleString()}` : ""} 字{wordGoal && wordCount >= wordGoal ? " ✓" : ""}
                  </button>
                  {activeDraft.note_count > 0 && (
                    <>
                      <span aria-hidden="true">・</span>
                      {sourceItems.length > 0 ? (
                        <button
                          data-cite-trigger
                          className="art-meta-sources"
                          onClick={(e) => openCite(0, e.currentTarget)}
                          title="一則一則看這篇用到的筆記"
                        >
                          {activeDraft.note_count} 則來源
                        </button>
                      ) : (
                        <span>{activeDraft.draft_type === "compilation" ? `${activeDraft.note_count} 篇來源文章` : `${activeDraft.note_count} 則來源`}</span>
                      )}
                    </>
                  )}
                </p>

                <hr className="art-rule" />

                {/* TipTap content editor */}
                <EditorContent
                  editor={editor}
                  className="draft-prose read-body tiptap-editor"
                />

                {/* 來源筆記：字用內文色，滑過才變綠 */}
                {sourceItems.length > 0 && (
                  <section className="art-sources" aria-labelledby="art-sources-title">
                    <h2 id="art-sources-title" className="section-title mb-3">來源筆記</h2>
                    {sourceItems.map((item) => {
                      const inner = (
                        <>
                          <span className="art-source-num">[{item.refIndex}]</span>
                          <span className="flex-1 min-w-0">
                            <span className="art-source-title block">{item.title}</span>
                            {item.preview && (
                              <span className="art-source-preview block">「{item.preview.slice(0, 140)}⋯」</span>
                            )}
                          </span>
                          {item.noteId && (
                            <Icon name="open_in_new" className="shrink-0 mt-0.5" size={14} style={{ color: "var(--ap-text-3)" }} />
                          )}
                        </>
                      );
                      return item.noteId ? (
                        <button
                          key={item.refIndex}
                          id={`source-ref-${item.refIndex}`}
                          className="art-source row"
                          title="打開這則筆記"
                          onClick={() => void openSourceNote(item.noteId)}
                        >
                          {inner}
                        </button>
                      ) : (
                        <div key={item.refIndex} id={`source-ref-${item.refIndex}`} className="art-source">
                          {inner}
                        </div>
                      );
                    })}
                  </section>
                )}
              </article>
            </div>

            {/* 底部提問框搬進寫作夥伴（12/09）。存檔頁尾已拿掉（審查 #28）：自動存檔 1.2 秒後自己寫回。 */}
          </>
        ) : (
          <div className="flex-1 flex flex-col items-center justify-center text-center p-12">
            <Icon name="auto_stories" className="mb-3" size={28} style={{ color: "var(--ap-text-3)" }} />
            <h2 className="title-lg mb-1">選一篇文章來讀</h2>
            <p className="text-base mb-4" style={{ color: "var(--ap-text-2)", maxWidth: 320 }}>
              從左邊挑一篇，或用現有的筆記寫一篇新的。
            </p>
            {seg === "compilation" ? (
              <button onClick={() => generateCompilation()} disabled={compiling || genActive}
                className="btn btn-ink"
                title="把同一個領域的多篇文章合成一篇領域綜述">
                <Icon name={compiling ? "progress_activity" : "library_books"} size={16}
                  style={{ animation: compiling ? "spin 1s linear infinite" : undefined }} />
                {compiling ? "準備合成⋯" : "生成領域綜述"}
              </button>
            ) : (
              <button onClick={() => generateDraft()} disabled={generating || genActive}
                className="btn btn-ink"
                title="掃一次筆記夠多的主題，把還沒寫的寫成文章">
                <Icon name={genActive || generating ? "progress_activity" : "auto_awesome"} size={16}
                  style={{ animation: genActive || generating ? "spin 1s linear infinite" : undefined }} />
                {genActive ? "正在生成⋯" : generating ? "準備開始⋯" : "生成新文章"}
              </button>
            )}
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
        style={{ width: showAI && activeDraft ? rightWidth : 0, background: "var(--ap-surface-2)", overflow: "hidden" }}
      >
        {activeDetail && (
          <WritingPartner
            key={activeDetail.id}
            draft={activeDetail}
            bodyHtml={bodyHtml}
            gapCount={clusterInsights.gapCount}
            contraCount={clusterInsights.contraCount}
            focusNonce={partnerFocusNonce}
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
