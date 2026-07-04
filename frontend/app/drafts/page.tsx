"use client";

import { useState, useRef, useCallback, useMemo, useEffect, memo, type CSSProperties } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api, type Draft, type DraftListItem, type DraftType, type Note, type RelatedDraft, API_PUBLIC_BASE } from "@/lib/api";
import { formatAgo } from "@/lib/time";
import { useAutosave } from "@/lib/useAutosave";
import { NoteDetailModal } from "@/components/notes/NoteDetailModal";
import { StyleRefineDialog } from "@/components/drafts/StyleRefineDialog";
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
          <span className="material-symbols-outlined" style={{ fontSize: iconSize }}>download</span>{label}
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

function statusLabel(d: { status: Draft["status"] }): string {
  switch (d.status) {
    case "pending":      return "AI 初稿";
    case "generated":    return "AI 初稿";
    case "user_editing": return "編輯中";
    case "published":    return "已發布";
    case "archived":     return "已封存";
    default:             return "草稿";
  }
}

function statusChipStyle(d: { status: Draft["status"] }): React.CSSProperties {
  switch (d.status) {
    case "generated":
    case "pending":
      return { background: "var(--accent-soft)", color: "var(--accent)", border: "none" };
    case "user_editing":
      return { background: "var(--warn-soft)", color: "var(--warn)", border: "none" };
    case "published":
      return { background: "var(--gap-soft)", color: "var(--gap)", border: "none" };
    default:
      return { background: "var(--canvas-dim)", color: "var(--ink-3)", border: "none" };
  }
}

function typeLabel(t: DraftType | "all"): string {
  switch (t) {
    case "article":       return "文章";
    case "gap":           return "缺漏";
    case "contradiction": return "矛盾";
    case "insight":       return "抽象連結";
    default:              return "全部";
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
        <span className="chip text-[10px]" style={{ ...statusChipStyle(d), padding: "1px 7px" }}>
          {statusLabel(d)}
        </span>
        <span className="font-mono text-[10px] ml-auto" style={{ color: "var(--ink-4)" }}>
          {formatAgo(d.updated_at)}
        </span>
      </div>
      <div className="font-medium leading-snug" style={{ fontSize: 13, color: "var(--ink)" }}>
        {d.title ?? "(無標題草稿)"}
      </div>
      {preview && (
        <div className="text-[11.5px] mt-1 leading-relaxed" style={{ color: "var(--ink-3)",
          display: "-webkit-box", WebkitLineClamp: 2, WebkitBoxOrient: "vertical", overflow: "hidden" }}>
          {preview}
        </div>
      )}
      <div className="font-mono text-[10px] mt-1" style={{ color: "var(--ink-4)" }}>
        {d.note_count} 則來源
        {d.draft_type !== "article" && ` · ${typeLabel(d.draft_type)}`}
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
            <span className="material-symbols-outlined msf shrink-0 mt-0.5" style={{ fontSize: 13, color: "var(--ink-4)" }}>article</span>
            <div className="flex-1 min-w-0">
              <p className="text-[12.5px] font-medium leading-snug" style={{ color: "var(--ink-2)" }}>
                {r.title ?? "(無標題)"}
              </p>
              <p className="font-mono text-[10px] mt-0.5" style={{ color: "var(--ink-4)" }}>
                {r.cluster_label} · {Math.round(r.similarity * 100)}% 相似
              </p>
            </div>
            <span className="material-symbols-outlined msf shrink-0 mt-0.5" style={{ fontSize: 13, color: "var(--ink-4)" }}>arrow_forward</span>
          </a>
        ))}
      </div>
    </div>
  );
}

// ─── WritingPartner (right panel) ──────────────────────────────────────────────

const QUICK_ACTIONS = [
  { l: "改寫這段", icon: "refresh"        },
  { l: "把這段改寫更口語", icon: "record_voice_over" },
  { l: "橋接",     icon: "link"           },
  { l: "整理要點", icon: "format_list_bulleted" },
];

function WritingPartner({
  draft,
  bodyHtml,
  gapCount = 0,
  contraCount = 0,
}: {
  draft: Draft;
  bodyHtml: string;
  gapCount?: number;
  contraCount?: number;
}) {
  const [chatInput, setChatInput] = useState("");
  const [ctxChip, setCtxChip] = useState<"body" | "sources">("body");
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

    // Build context
    const { body, sourcesBlock } = splitDraftContent(draft.content ?? "");
    const context = ctxChip === "body"
      ? `草稿標題：${draft.title ?? "(無標題)"}\n\n草稿正文：\n${body.replace(/<[^>]+>/g, "")}`
      : `草稿來源筆記區塊：\n${sourcesBlock}`;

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

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        for (const line of decoder.decode(value, { stream: true }).split("\n")) {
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
  }, [draft, ctxChip, streaming]);

  return (
    <div className="flex flex-col h-full overflow-hidden">
      {/* Header */}
      <div className="px-5 py-3.5 hairline-b shrink-0" style={{ background: "var(--canvas)" }}>
        <div className="flex items-center gap-1.5 mb-0.5">
          <span className="material-symbols-outlined msf" style={{ fontSize: 14, color: "var(--accent)" }}>auto_awesome</span>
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
                  <span className="material-symbols-outlined msf" style={{ fontSize: 14 }}>search_insights</span>
                  <span className="text-[12px] font-medium flex-1">發現 {gapCount} 個知識缺漏</span>
                  <span className="material-symbols-outlined msf" style={{ fontSize: 13, opacity: 0.6 }}>arrow_forward</span>
                </a>
              )}
              {contraCount > 0 && (
                <a
                  href="/discoveries?tab=contradiction"
                  className="flex items-center gap-2 rounded-lg px-3 py-2 cursor-pointer transition-colors hover-lift"
                  style={{ background: "var(--warn-soft)", color: "var(--warn)", textDecoration: "none", display: "flex" }}
                >
                  <span className="material-symbols-outlined msf" style={{ fontSize: 14 }}>warning</span>
                  <span className="text-[12px] font-medium flex-1">發現 {contraCount} 個可能矛盾</span>
                  <span className="material-symbols-outlined msf" style={{ fontSize: 13, opacity: 0.6 }}>arrow_forward</span>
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
            <p className="font-mono text-[10px] uppercase tracking-[0.18em] mb-2.5" style={{ color: "var(--ink-3)" }}>
              快速動作
            </p>
            <div className="grid grid-cols-2 gap-1.5">
              {QUICK_ACTIONS.map(({ l, icon }) => (
                <button
                  key={l}
                  onClick={() => send(l)}
                  className="flex items-center gap-1.5 rounded-lg px-2.5 py-2 text-[11.5px] transition-colors hover-lift"
                  style={{ background: "var(--paper)", color: "var(--ink-2)", border: "1px solid var(--line-2)" }}
                >
                  <span className="material-symbols-outlined" style={{ fontSize: 14, color: "var(--ink-3)" }}>{icon}</span>
                  {l}
                </button>
              ))}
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
        {/* Context chips */}
        <div className="flex gap-1.5 mb-2">
          {(["body", "sources"] as const).map((k) => (
            <button
              key={k}
              onClick={() => setCtxChip(k)}
              className="chip text-[10.5px] transition-colors"
              style={{
                background: ctxChip === k ? "var(--ink)" : "var(--canvas-dim)",
                color: ctxChip === k ? "var(--paper)" : "var(--ink-3)",
                border: "none",
              }}
            >
              #{k === "body" ? "本文" : "來源筆記"}
            </button>
          ))}
        </div>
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
            className="flex-1 bg-transparent outline-none resize-none text-[12.5px]"
            style={{ lineHeight: 1.6, maxHeight: 80 }}
          />
          {streaming ? (
            <button onClick={() => abortRef.current?.abort()}
              className="shrink-0 w-6 h-6 rounded flex items-center justify-center"
              style={{ background: "var(--ink)", color: "var(--paper)" }}>
              <span className="material-symbols-outlined msf" style={{ fontSize: 13 }}>stop</span>
            </button>
          ) : (
            <button disabled={!chatInput.trim()} onClick={() => send(chatInput)}
              className="shrink-0 w-6 h-6 rounded flex items-center justify-center transition-colors"
              style={{
                background: chatInput.trim() ? "var(--ink)" : "transparent",
                color: chatInput.trim() ? "var(--paper)" : "var(--ink-4)",
              }}>
              <span className="material-symbols-outlined" style={{ fontSize: 13 }}>arrow_upward</span>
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
        <span className="material-symbols-outlined" style={{ fontSize: 16 }}>format_bold</span>
      </ToolbarBtn>
      <ToolbarBtn
        title="斜體 (Ctrl+I)"
        active={editor.isActive("italic")}
        onClick={() => editor.chain().focus().toggleItalic().run()}
      >
        <span className="material-symbols-outlined" style={{ fontSize: 16 }}>format_italic</span>
      </ToolbarBtn>
      <ToolbarBtn
        title="底線 (Ctrl+U)"
        active={editor.isActive("underline")}
        onClick={() => editor.chain().focus().toggleUnderline().run()}
      >
        <span className="material-symbols-outlined" style={{ fontSize: 16 }}>format_underlined</span>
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
        <span className="material-symbols-outlined" style={{ fontSize: 16 }}>format_quote</span>
      </ToolbarBtn>
      <ToolbarBtn
        title="項目清單"
        active={editor.isActive("bulletList")}
        onClick={() => editor.chain().focus().toggleBulletList().run()}
      >
        <span className="material-symbols-outlined" style={{ fontSize: 16 }}>format_list_bulleted</span>
      </ToolbarBtn>
      <ToolbarBtn
        title="程式碼"
        active={editor.isActive("code")}
        onClick={() => editor.chain().focus().toggleCode().run()}
      >
        <span className="material-symbols-outlined" style={{ fontSize: 16 }}>code</span>
      </ToolbarBtn>

      <div className="w-px h-4 mx-1 shrink-0" style={{ background: "var(--line-2)" }} />

      <ToolbarBtn
        title="復原 (Ctrl+Z)"
        onClick={() => editor.chain().focus().undo().run()}
      >
        <span className="material-symbols-outlined" style={{ fontSize: 16 }}>undo</span>
      </ToolbarBtn>
      <ToolbarBtn
        title="重做 (Ctrl+Y)"
        onClick={() => editor.chain().focus().redo().run()}
      >
        <span className="material-symbols-outlined" style={{ fontSize: 16 }}>redo</span>
      </ToolbarBtn>
    </div>
  );
}

// ─── main page ─────────────────────────────────────────────────────────────────

const TYPE_FILTERS: { k: "all" | DraftType; l: string }[] = [
  { k: "all",           l: "全部"   },
  { k: "article",       l: "文章"   },
  { k: "gap",           l: "缺漏"   },
  { k: "contradiction", l: "矛盾"   },
  { k: "insight",       l: "抽象連結" },
];

const STATUS_FILTERS: { k: "all" | "draft" | "published" | "archived"; l: string }[] = [
  { k: "all",       l: "全部狀態" },
  { k: "draft",     l: "草稿"     },
  { k: "published", l: "已發佈"   },
  { k: "archived",  l: "封存"     },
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
  const [filter, setFilter] = useState<"all" | DraftType>("all");
  const [statusFilter, setStatusFilter] = useState<"all" | "draft" | "published" | "archived">("all");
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
  const [showAI, setShowAI] = useState(true);
  const [showLeft, setShowLeft] = useState(true);
  const [focusMode, setFocusMode] = useState(false);
  const [wordGoal, setWordGoal] = useState(0); // 0 = 關閉；其餘為目標字數
  const [dirty, setDirty] = useState(false);
  const [genToast, setGenToast] = useState<string | null>(null);
  const dirtyRef = useRef(false);
  useEffect(() => { dirtyRef.current = dirty; }, [dirty]);

  // 專注模式：一鍵收起左右兩欄，Esc 退出
  const enterFocus = useCallback(() => { setShowLeft(false); setShowAI(false); setFocusMode(true); }, []);
  const exitFocus = useCallback(() => { setShowLeft(true); setShowAI(true); setFocusMode(false); }, []);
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

  const isFetching = fa || fg || fc || fi;

  const allDrafts = useMemo(() => {
    return [...(articles ?? []), ...(gaps ?? []), ...(contras ?? []), ...(insights ?? [])].sort(
      (x, y) => new Date(y.updated_at).getTime() - new Date(x.updated_at).getTime()
    );
  }, [articles, gaps, contras, insights]);

  const visibleDrafts = useMemo(() => {
    let base: typeof allDrafts;
    if (filter === "all") base = allDrafts;
    else if (filter === "article") base = articles ?? [];
    else if (filter === "gap") base = gaps ?? [];
    else if (filter === "contradiction") base = contras ?? [];
    else base = insights ?? [];

    if (statusFilter === "all") return base;
    if (statusFilter === "published") return base.filter((d) => d.status === "published");
    if (statusFilter === "archived") return base.filter((d) => d.status === "archived");
    // "draft" = pending / generated / user_editing
    return base.filter((d) => !["published", "archived"].includes(d.status));
  }, [filter, statusFilter, allDrafts, articles, gaps, contras, insights]);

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
      setActiveId(null);
    },
  });

  const { mutate: generateDraft, isPending: generating } = useMutation({
    mutationFn: () => api.drafts.generate(),
    onSuccess: (res) => {
      // 手動生成只產 article 草稿，只失效對應類型
      qc.invalidateQueries({ queryKey: ["drafts", "article"] });
      if (res.clusters_queued > 0) {
        setGenToast(`已排入 ${res.clusters_queued} 個叢集的草稿生成，每篇約 30–60 秒，請稍候`);
      } else {
        const why: string[] = [];
        if (res.clusters_below_threshold > 0) why.push(`${res.clusters_below_threshold} 個未達門檻`);
        if (res.clusters_in_debounce > 0) why.push(`${res.clusters_in_debounce} 個仍在冷靜期`);
        setGenToast(why.length > 0
          ? `目前無新草稿可生成（${why.join("、")}）`
          : "目前所有達標叢集都已有草稿"
        );
      }
      setTimeout(() => setGenToast(null), 6000);
    },
    onError: () => {
      setGenToast("草稿生成失敗，請確認後端服務正常");
      setTimeout(() => setGenToast(null), 5000);
    },
  });

  const { mutate: publishDraft, isPending: publishing } = useMutation({
    mutationFn: (d: DraftListItem) => api.drafts.update(d.id, { status: "published" }),
    onSuccess: (updated, d) => {
      qc.setQueryData(["draft", d.id], updated);
      qc.invalidateQueries({ queryKey: ["drafts", d.draft_type] });
    },
  });

  const { mutate: archiveDraft, isPending: archiving } = useMutation({
    mutationFn: (d: DraftListItem) => api.drafts.update(d.id, { status: "archived" }),
    onSuccess: (updated, d) => {
      qc.setQueryData(["draft", d.id], updated);
      qc.invalidateQueries({ queryKey: ["drafts", d.draft_type] });
    },
  });

  // 風格潤飾：用選定風格重寫整篇；舊內容由後端存進版本歷史可還原
  const [styleDialogOpen, setStyleDialogOpen] = useState(false);
  const { mutate: applyStyle, isPending: styling } = useMutation({
    mutationFn: (styleId: string) => api.drafts.applyStyle(activeDraft!.id, styleId),
    onSuccess: (updated) => {
      // 同 id 內容變動不會觸發編輯器 reload，手動把新內文寫進 TipTap
      const { body } = splitDraftContent(updated.content ?? "");
      if (editor && !editor.isDestroyed) {
        isSettingContentRef.current = true;
        editor.commands.setContent(body);
        isSettingContentRef.current = false;
      }
      dirtyRef.current = false;
      setDirty(false);
      qc.setQueryData(["draft", updated.id], updated);
      qc.invalidateQueries({ queryKey: ["drafts", updated.draft_type] });
      setStyleDialogOpen(false);
      setGenToast("已用風格重寫，原文已存進版本歷史，可從「版本」還原");
      setTimeout(() => setGenToast(null), 6000);
    },
    onError: (e) => {
      setGenToast(e instanceof Error ? e.message : "風格潤飾失敗");
      setTimeout(() => setGenToast(null), 6000);
    },
  });

  const wordCount = useMemo(() => {
    if (!bodyRaw) return 0;
    return bodyRaw
      .replace(/^#+\s+/gm, "")
      .replace(/[*_`~>\-\[\]()#]/g, "")
      .replace(/\s+/g, "")
      .length;
  }, [bodyRaw]);


  return (
    <div className="flex relative" style={{ height: "calc(100vh - 80px)" }}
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
            <span className="material-symbols-outlined" style={{ fontSize: 14 }}>open_in_full</span>開啟
          </button>
          {ctxMenu.draft.status !== "published" && (
            <button
              className="w-full text-left px-4 py-2 text-[12.5px] hover:bg-black/5 flex items-center gap-2"
              onClick={() => { publishDraft(ctxMenu.draft); setCtxMenu(null); }}
            >
              <span className="material-symbols-outlined" style={{ fontSize: 14 }}>play_arrow</span>發布
            </button>
          )}
          {ctxMenu.draft.status !== "archived" && (
            <button
              className="w-full text-left px-4 py-2 text-[12.5px] hover:bg-black/5 flex items-center gap-2"
              onClick={() => { archiveDraft(ctxMenu.draft); setCtxMenu(null); }}
            >
              <span className="material-symbols-outlined" style={{ fontSize: 14 }}>inventory_2</span>封存
            </button>
          )}
          {ctxMenu.draft.status === "archived" && (
            <button
              className="w-full text-left px-4 py-2 text-[12.5px] hover:bg-black/5 flex items-center gap-2"
              onClick={() => { publishDraft(ctxMenu.draft); setCtxMenu(null); }}
            >
              <span className="material-symbols-outlined" style={{ fontSize: 14 }}>unarchive</span>取消封存
            </button>
          )}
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
            onClick={() => { if (!confirm(`確定刪除「${ctxMenu.draft.title ?? "此草稿"}」？`)) return; deleteDraft(ctxMenu.draft); setCtxMenu(null); }}
          >
            <span className="material-symbols-outlined" style={{ fontSize: 14 }}>delete</span>刪除草稿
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
          <button title="生成新草稿" onClick={() => generateDraft()} disabled={generating}
            className="w-7 h-7 rounded-lg hover:bg-black/5 flex items-center justify-center">
            <span className="material-symbols-outlined" style={{ fontSize: 18, color: "var(--ink-3)" }}>add</span>
          </button>
        </div>

        {/* Status filter — 放在上方讓狀態一目瞭然 */}
        <div className="px-3 pt-2 pb-1 flex gap-1 flex-wrap shrink-0">
          {STATUS_FILTERS.map(({ k, l }) => (
            <button key={k} onClick={() => setStatusFilter(k)}
              className="text-[10.5px] px-2.5 h-6 rounded-full transition-colors"
              style={{
                background: statusFilter === k ? "var(--ink-3)" : "transparent",
                color: statusFilter === k ? "var(--paper)" : "var(--ink-4)",
                border: `1px solid ${statusFilter === k ? "var(--ink-3)" : "var(--line-2)"}`,
              }}>
              {l}
            </button>
          ))}
        </div>

        {/* Type filter */}
        <div className="px-3 pb-2 flex gap-1 flex-wrap shrink-0">
          {TYPE_FILTERS.map(({ k, l }) => {
            const count = k === "all" ? allDrafts.length
              : k === "article" ? (articles?.length ?? 0)
              : k === "gap" ? (gaps?.length ?? 0)
              : k === "contradiction" ? (contras?.length ?? 0)
              : (insights?.length ?? 0);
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
        <div className="flex-1 overflow-y-auto py-1">
          {isFetching && visibleDrafts.length === 0 ? (
            Array.from({ length: 4 }).map((_, i) => (
              <div key={i} className="mx-3 mb-2 shimmer rounded-lg" style={{ height: 80 }} />
            ))
          ) : visibleDrafts.length === 0 ? (
            <div className="px-4 py-8 text-center">
              <p className="text-[12px] leading-relaxed" style={{ color: "var(--ink-4)" }}>
                還沒有草稿。當某個主題的筆記累積夠多，
                <br />AI 會自動整理成文章草稿出現在這裡。
              </p>
            </div>
          ) : (
            visibleDrafts.map((d) => (
              <DraftListRow
                key={d.id}
                d={d}
                isActive={d.id === activeDraftId}
                preview={d.preview}
                onSelect={handleSelectDraft}
                onCtx={handleCtxDraft}
              />
            ))
          )}
        </div>

        {/* Generate button */}
        <div className="shrink-0 p-3 hairline-t">
          <button onClick={() => generateDraft()} disabled={generating}
            className="w-full btn btn-ink flex items-center justify-center gap-1.5"
            style={{ fontSize: 12 }}>
            <span className="material-symbols-outlined msf" style={{ fontSize: 14 }}>auto_awesome</span>
            {generating ? "生成中…" : "生成新草稿"}
          </button>
          {genToast && (
            <div
              className="mt-2 rounded-lg px-3 py-2 text-[11px] leading-snug"
              style={{ background: "var(--canvas-dim)", color: "var(--ink-2)" }}
            >
              {genToast}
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
              className="shrink-0 px-3 hairline-b flex items-center gap-2"
              style={{ background: "var(--paper)", height: 44 }}
            >
              {/* Left panel toggle */}
              <button
                onClick={() => setShowLeft((v) => !v)}
                title={showLeft ? "收起草稿清單" : "展開草稿清單"}
                className="shrink-0 w-7 h-7 flex items-center justify-center rounded-md transition-colors hover:bg-black/5"
                style={{ color: "var(--ink-3)" }}
              >
                <span className="material-symbols-outlined" style={{ fontSize: 16 }}>
                  {showLeft ? "left_panel_close" : "left_panel_open"}
                </span>
              </button>

              {/* Focus mode toggle */}
              <button
                onClick={() => (focusMode ? exitFocus() : enterFocus())}
                title={focusMode ? "退出專注模式 (Esc)" : "專注模式：收起兩側欄"}
                className="shrink-0 w-7 h-7 flex items-center justify-center rounded-md transition-colors hover:bg-black/5"
                style={{ color: focusMode ? "var(--accent)" : "var(--ink-3)" }}
              >
                <span className="material-symbols-outlined" style={{ fontSize: 16 }}>
                  {focusMode ? "fullscreen_exit" : "fullscreen"}
                </span>
              </button>

              {/* Divider */}
              <div className="shrink-0 w-px h-4" style={{ background: "var(--line-2)" }} />

              {/* Status chip */}
              <span className="chip flex items-center gap-1 shrink-0" style={{ ...statusChipStyle(activeDraft), fontSize: 11 }}>
                <span className="material-symbols-outlined" style={{ fontSize: 11 }}>edit</span>
                {statusLabel(activeDraft)}
              </span>

              {/* cluster / type */}
              {activeDraft.cluster_id && (
                <span className="text-[12px] font-medium truncate" style={{ color: "var(--ink-2)", maxWidth: 140 }}>
                  {activeDraft.cluster_id}
                </span>
              )}
              {activeDraft.draft_type !== "article" && (
                <span className={`chip shrink-0 ${activeDraft.draft_type === "gap" ? "chip-gap" : "chip-warn"}`} style={{ fontSize: 11 }}>
                  {typeLabel(activeDraft.draft_type)}
                </span>
              )}

              <span className="font-mono text-[11px] shrink-0" style={{ color: "var(--ink-4)" }}>
                引用 {activeDraft.note_count} 則
              </span>
              <button
                onClick={cycleWordGoal}
                className="font-mono text-[11px] shrink-0 rounded px-1 hover:bg-black/5"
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

              {/* More menu: export + delete */}
              <div className="relative group shrink-0">
                <button
                  className="w-7 h-7 flex items-center justify-center rounded-md transition-colors hover:bg-black/5"
                  style={{ color: "var(--ink-3)" }}
                  title="更多操作"
                >
                  <span className="material-symbols-outlined" style={{ fontSize: 18 }}>more_horiz</span>
                </button>
                {/* pt-1 當作 hover 橋接，補上按鈕與選單之間的空隙，避免滑過去時選單消失 */}
                <div
                  className="absolute right-0 top-full pt-1 hidden group-focus-within:block group-hover:block"
                  style={{ zIndex: 20 }}
                >
                  <div className="paper rounded-xl py-1" style={{ width: 168, boxShadow: "0 8px 24px -4px rgba(0,0,0,.15)" }}>
                    <ExportMenuItems
                      draftId={activeDraft.id}
                      itemClassName="flex items-center gap-2 px-3 py-2 text-[12.5px] hover:bg-black/5 rounded-lg mx-1"
                      itemStyle={{ color: "var(--ink-2)" }}
                    />
                    <div className="my-1 mx-3" style={{ height: 1, background: "var(--line-2)" }} />
                    <button
                      onClick={() => { if (!confirm(`確定刪除「${activeDraft.title ?? "此草稿"}」？`)) return; deleteDraft(activeDraft); }}
                      className="w-full flex items-center gap-2 px-3 py-2 text-[12.5px] hover:bg-black/5 rounded-lg mx-1"
                      style={{ color: "oklch(0.5 0.18 25)" }}>
                      <span className="material-symbols-outlined" style={{ fontSize: 15 }}>delete</span>刪除草稿
                    </button>
                  </div>
                </div>
              </div>

              {/* 風格潤飾 */}
              <button
                onClick={() => setStyleDialogOpen(true)}
                disabled={styling || !(activeDetail?.content ?? "").trim() || activeDraft.status === "published" || activeDraft.status === "archived"}
                className="btn shrink-0"
                style={{ fontSize: 12, background: "var(--accent-soft)", color: "var(--accent)", border: "1px solid transparent" }}
                title="用你訓練的寫作風格重寫整篇"
              >
                <span className="material-symbols-outlined msf" style={{ fontSize: 14 }}>brush</span>
                {styling ? "潤飾中…" : "風格潤飾"}
              </button>

              {/* Publish */}
              <button
                onClick={() => publishDraft(activeDraft)}
                disabled={publishing || activeDraft.status === "published"}
                className="btn btn-ink shrink-0"
                style={{ fontSize: 12 }}
              >
                <span className="material-symbols-outlined msf" style={{ fontSize: 14 }}>play_arrow</span>
                {publishing ? "發布中…" : activeDraft.status === "published" ? "已發布" : "發布"}
              </button>

              {/* Archive */}
              <button
                onClick={() => archiveDraft(activeDraft)}
                disabled={archiving || activeDraft.status === "archived"}
                className="btn shrink-0"
                style={{ fontSize: 12, background: "var(--canvas-dim)", color: "var(--ink-3)", border: "1px solid var(--line-2)" }}
              >
                <span className="material-symbols-outlined msf" style={{ fontSize: 14 }}>inventory_2</span>
                {archiving ? "封存中…" : activeDraft.status === "archived" ? "已封存" : "封存"}
              </button>

              {/* Divider */}
              <div className="shrink-0 w-px h-4" style={{ background: "var(--line-2)" }} />

              {/* Right panel toggle */}
              <button
                onClick={() => setShowAI((v) => !v)}
                title={showAI ? "收起 AI 助手" : "展開 AI 助手"}
                className="shrink-0 w-7 h-7 flex items-center justify-center rounded-md transition-colors hover:bg-black/5"
                style={{ color: showAI ? "var(--accent)" : "var(--ink-3)" }}
              >
                <span className="material-symbols-outlined" style={{ fontSize: 16 }}>
                  {showAI ? "right_panel_close" : "right_panel_open"}
                </span>
              </button>
            </div>

            {/* Format toolbar (TipTap) */}
            {editor && <FormatToolbar editor={editor} />}

            {/* Article body */}
            <div
              ref={scrollRef}
              className="flex-1 overflow-y-auto"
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
                    className="font-bold outline-none mb-2"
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
                      onClick={() => setShowAI(true)}
                      className="flex items-center gap-2 px-5 py-2 rounded-xl text-[12.5px] transition-all hover-lift"
                      style={{
                        background: "transparent",
                        color: "var(--ink-4)",
                        border: "1.5px dashed var(--line)",
                      }}
                    >
                      <span className="material-symbols-outlined msf" style={{ fontSize: 14, color: "var(--accent)" }}>add</span>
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
                              <span className="material-symbols-outlined" style={{ fontSize: 13, color: "var(--ink-4)" }}>
                                description
                              </span>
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
                                  <span className="material-symbols-outlined shrink-0 mt-0.5" style={{ fontSize: 14, color: "var(--ink-4)" }}>
                                    open_in_new
                                  </span>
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

            {/* Save footer — shows only when there are unsaved changes */}
            {dirty && (
              <div className="shrink-0 px-6 py-3 hairline-t flex items-center justify-end gap-3"
                style={{ background: "var(--paper)" }}>
                <button onClick={() => setDirty(false)} className="btn btn-ghost" style={{ fontSize: 12 }}>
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
                  <span className="material-symbols-outlined msf" style={{ fontSize: 14 }}>check</span>
                  {saving ? "儲存中…" : "儲存變更"}
                </button>
              </div>
            )}
          </>
        ) : (
          <div className="flex-1 flex flex-col items-center justify-center text-center p-12">
            <span className="material-symbols-outlined mb-4" style={{ fontSize: 40, color: "var(--ink-4)" }}>auto_stories</span>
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
            draft={activeDetail}
            bodyHtml={bodyHtml}
            gapCount={clusterInsights.gapCount}
            contraCount={clusterInsights.contraCount}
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

      {/* ── 風格潤飾 dialog ── */}
      <StyleRefineDialog
        open={styleDialogOpen}
        onClose={() => setStyleDialogOpen(false)}
        onApply={(styleId) => applyStyle(styleId)}
        applying={styling}
      />
    </div>
  );
}
