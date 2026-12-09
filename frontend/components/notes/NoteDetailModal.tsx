"use client";

import { useEffect, useState, useCallback, useRef, useMemo } from "react";
import { Dialog } from "@/components/ui/Dialog";
import { toast } from "@/lib/toast";
import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { api, API_PUBLIC_BASE, type Note, type NoteConnection, type NoteList, type NoteUsage } from "@/lib/api";
import { formatAgo } from "@/lib/time";
import { useAutosave } from "@/lib/useAutosave";
import { deferDelete } from "@/lib/deferredDelete";
import { useEscape } from "@/lib/escapeStack";
import { NoteMarkdownEditor } from "./NoteMarkdownEditor";
import { NoteStatusDot } from "./NoteStatusDot";
import { Icon } from "@/components/ui/Icon";

// ─── helpers ──────────────────────────────────────────────────────────────────

function friendlyErrorMessage(raw: string): string {
  const low = raw.toLowerCase();
  if (low.includes("failed to start claude code") || low.includes("claude code sdk returned error"))
    return "Claude CLI 無法啟動。請確認已安裝 Claude Code CLI 並執行 claude login 完成認證。";
  if (low.includes("credit balance") || low.includes("too low") || low.includes("額度") || low.includes("quota") || low.includes("billing"))
    return "API 額度或帳單不足，請至服務商帳戶加值後重新分析。";
  if (low.includes("api_key") || low.includes("authentication") || low.includes("401") || low.includes("金鑰"))
    return "API 金鑰無效或未設定，請至設定頁更新。";
  if (low.includes("rate_limit") || low.includes("429"))
    return "送得太快被 AI 服務擋下來了，系統等一下會自己重試。";
  if ((low.includes("404") && (low.includes("not_found") || low.includes("model"))) || low.includes("模型已下架"))
    return "指定的模型已下架或無權限，請至設定頁更新模型。";
  if (low.includes("timeout") || low.includes("timed out") || low.includes("逾時") || low.includes("connection"))
    return "連線逾時，請確認網路與後端服務後重試。";
  if (low.includes("json") && (low.includes("parse") || low.includes("decode") || low.includes("invalid")))
    return "AI 回的內容格式不對，重新分析一次通常就好。";
  return raw;
}

// 關係標籤：後端存英文（connector 的 semantic|conceptual|causal|contrasting|analogical），
// 舊資料還有「causal|conceptual」「semantic + causal」這類組合值，拆開逐個翻
const CONNECTION_LABELS: Record<string, string> = {
  semantic: "意思相近",
  conceptual: "概念相關",
  causal: "因果",
  contrasting: "觀點相反",
  analogical: "可以類比",
  complementary: "互相補充",
  hierarchical: "上下層",
  methodological: "方法相通",
  isomorphic: "結構相同",
  partial: "部分相關",
};

function connectionLabel(raw: string): string {
  const parts = raw
    .toLowerCase()
    .split(/\s*(?:[|,+/]|_and_|and|-to-|_)\s*/)
    .map((p) => p.trim())
    .filter(Boolean);
  const out = Array.from(new Set(parts.map((p) => CONNECTION_LABELS[p] ?? "相關")));
  return out.join("、") || "相關";
}

// ─── 延後刪除：藏起來的筆記 ─────────────────────────────────────────────────
//
// 6 秒復原期間，筆記清單隨時可能被重新抓（背景分析每 2 秒觸發一次）。
// 只改一次快取不夠，抓回來的新資料也要先濾掉，否則刪掉的筆記會在復原期間又冒出來。
// 掛在模組層：彈窗關掉（元件卸載）後照樣有效。

const hiddenNoteIds = new Set<string>();
let unsubscribeHidden: (() => void) | null = null;
const HIDDEN_FILTER_KEYS = new Set(["notes", "search"]);

function stripHiddenNotes(old: unknown): unknown {
  if (!old || hiddenNoteIds.size === 0) return old;
  const isHidden = (x: unknown) =>
    !!x && typeof x === "object" && hiddenNoteIds.has(String((x as { id?: unknown }).id ?? ""));
  if (Array.isArray(old)) {
    const next = old.filter((x) => !isHidden(x));
    return next.length === old.length ? old : next;
  }
  const list = old as Partial<NoteList>;
  if (Array.isArray(list.items)) {
    const items = list.items.filter((x) => !isHidden(x));
    if (items.length === list.items.length) return old;
    const removed = list.items.length - items.length;
    return { ...list, items, total: Math.max(0, (list.total ?? 0) - removed) };
  }
  return old;
}

function hideNoteEverywhere(qc: QueryClient, id: string) {
  hiddenNoteIds.add(id);
  HIDDEN_FILTER_KEYS.forEach((k) => {
    qc.setQueriesData({ queryKey: [k] }, (old: unknown) => stripHiddenNotes(old));
  });
  if (unsubscribeHidden) return;
  unsubscribeHidden = qc.getQueryCache().subscribe((event) => {
    if (event.type !== "updated" || event.action.type !== "success") return;
    if (!HIDDEN_FILTER_KEYS.has(String(event.query.queryKey[0]))) return;
    const data = event.query.state.data;
    const next = stripHiddenNotes(data);
    if (next !== data) qc.setQueryData(event.query.queryKey, next);
  });
}

function unhideNote(id: string) {
  hiddenNoteIds.delete(id);
  if (hiddenNoteIds.size === 0 && unsubscribeHidden) {
    unsubscribeHidden();
    unsubscribeHidden = null;
  }
}

/** 「問問這則」帶進 /chat 的問題 */
function askAboutNoteHref(note: Note): string {
  const title = note.title?.trim();
  const q = title
    ? `我的筆記裡，跟「${title}」有關的還有哪些想法？`
    : "我的筆記裡，跟這則有關的還有哪些想法？";
  return `/chat?q=${encodeURIComponent(q)}`;
}

/** 「⋯」選單：不常用的整理動作收在這裡 */
function MoreMenu({ children }: { children: (close: () => void) => React.ReactNode }) {
  const [open, setOpen] = useState(false);
  const wrapRef = useRef<HTMLSpanElement>(null);
  const close = useCallback(() => setOpen(false), []);
  useEscape(open, close);
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (!wrapRef.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [open]);
  return (
    <span ref={wrapRef} className="relative inline-flex">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="btn btn-ghost"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label="更多動作"
        title="更多動作"
      >
        <Icon name="more_horiz" style={{ fontSize: 18 }} />
      </button>
      {open && (
        <div
          role="menu"
          className="menu pop-in absolute"
          style={{ bottom: "calc(100% + 6px)", left: 0, zIndex: "var(--z-menu)" }}
        >
          {children(close)}
        </div>
      )}
    </span>
  );
}

// ─── useNoteSSEPoller ────────────────────────────────────────────────────────

/**
 * Subscribes to the backend SSE stream and fetches the note on matching
 * `note_status_changed` events.  Falls back to 10-second polling as a safety
 * net so progress is never stuck even if SSE reconnects are slow.
 */
function useNoteSSEPoller(
  noteId: string,
  opts: { reanalyzeEnabled: boolean; relinkEnabled: boolean; reanalyzeTick: number }
) {
  const enabled = opts.reanalyzeEnabled || opts.relinkEnabled;
  const [sseNote, setSseNote] = useState<Note | null>(null);
  const reconnectTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const attemptRef = useRef(0);
  const esRef = useRef<EventSource | null>(null);

  const fetchNote = useCallback(async () => {
    try {
      const n = await api.notes.get(noteId);
      setSseNote(n);
    } catch { /* ignore transient fetch errors */ }
  }, [noteId]);

  useEffect(() => {
    if (!enabled) {
      setSseNote(null);
      esRef.current?.close();
      esRef.current = null;
      if (reconnectTimer.current) clearTimeout(reconnectTimer.current);
      return;
    }

    let cancelled = false;
    attemptRef.current = 0;

    function connect() {
      if (cancelled) return;
      const es = new EventSource(`${API_PUBLIC_BASE}/api/v1/notifications/stream`);
      esRef.current = es;

      es.onopen = () => { attemptRef.current = 0; };

      es.onmessage = (e) => {
        try {
          const msg = JSON.parse(e.data) as { type: string; note_id?: string };
          if (msg.type === "note_status_changed" && msg.note_id === noteId) {
            fetchNote();
          }
        } catch { /* ignore malformed events */ }
      };

      es.onerror = () => {
        es.close();
        esRef.current = null;
        if (cancelled) return;
        // Exponential backoff: 1s → 2s → 4s → ⋯ → 30s max
        const delay = Math.min(1_000 * Math.pow(2, attemptRef.current), 30_000);
        attemptRef.current++;
        reconnectTimer.current = setTimeout(connect, delay);
      };
    }

    connect();

    return () => {
      cancelled = true;
      esRef.current?.close();
      esRef.current = null;
      if (reconnectTimer.current) clearTimeout(reconnectTimer.current);
    };
  }, [enabled, noteId, fetchNote]);

  // Fallback polling (safety net at low frequency)
  const { data: polledNote } = useQuery({
    queryKey: ["note-poll", noteId, opts.reanalyzeTick],
    queryFn: () => api.notes.get(noteId),
    enabled: opts.reanalyzeEnabled,
    refetchInterval: 10_000,
    staleTime: 0,
    gcTime: 0,
    refetchOnMount: "always",
  });

  const { data: relinkPoll } = useQuery({
    queryKey: ["note-relink-poll", noteId],
    queryFn: () => api.notes.get(noteId),
    enabled: opts.relinkEnabled,
    refetchInterval: 10_000,
  });

  // SSE result takes precedence over background poll when enabled
  const resolvedPolledNote = opts.reanalyzeEnabled ? (sseNote ?? polledNote) : polledNote;
  const resolvedRelinkPoll = opts.relinkEnabled ? (sseNote ?? relinkPoll) : relinkPoll;

  return { polledNote: resolvedPolledNote, relinkPoll: resolvedRelinkPoll };
}

// ─── NoteDetailView ──────────────────────────────────────────────────────────

interface ViewProps {
  note: Note;
  displayTags: string[];
  connections: NoteConnection[] | undefined;
  usage: NoteUsage | undefined;
  isReanalyzing: boolean;
  isRelinking: boolean;
  busy: boolean;
  normalizing: boolean;
  triggeringRelink: boolean;
  onEdit: () => void;
  onReanalyze: () => void;
  onNormalizeText: () => void;
  onRelink: () => void;
  onOpenRelated?: (id: string) => void | Promise<void>;
  onOpenDraft: () => void;
  onDelete: () => void;
}

function NoteDetailView({
  note,
  displayTags,
  connections,
  usage,
  isReanalyzing,
  isRelinking,
  busy,
  normalizing,
  triggeringRelink,
  onEdit,
  onReanalyze,
  onNormalizeText,
  onRelink,
  onOpenRelated,
  onOpenDraft,
  onDelete,
}: ViewProps) {
  const body = note.processed_text || note.raw_content;

  return (
    <div className="px-7 py-6 pb-28">
      {/* Status strip */}
      <div
        className="flex flex-wrap items-center gap-x-4 gap-y-1.5 mb-4 px-3 py-2 rounded-lg text-sm"
        style={{ background: "var(--ap-fill)", color: "var(--ap-text-2)" }}
      >
        {/* 只說使用者在意的：連了幾則、幾個字。清理、向量是工程狀態，只在卡住時用人話冒出來（審查 #40） */}
        {note.status === "ready" && note.has_embedding && (
          <span>連結 <span className="tabular-nums tabular-nums">{note.connection_count}</span> 則</span>
        )}
        {(note.status === "linking_pending" || (note.status === "ready" && !note.has_embedding)) && (
          <span>還在接連結</span>
        )}
        {(note.status === "pending" || note.status === "processing") && <span>還在讀這則</span>}
        {note.status === "duplicate" && (
          <span className="inline-flex items-center gap-1">
            與另一篇重複，已併進那篇
            {note.duplicate_of && onOpenRelated && (
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                onClick={() => onOpenRelated(note.duplicate_of!)}
              >
                看留下的那篇
              </button>
            )}
          </span>
        )}
        {note.word_count > 0 && (
          <>
            {note.status !== "error" && note.status !== "junk" && <span style={{ color: "var(--ap-sep-soft)" }}>·</span>}
            <span><span className="tabular-nums tabular-nums">{note.word_count}</span> 字</span>
          </>
        )}
      </div>

      {/* 長在哪：領域 › 子題 */}
      {usage?.domain && (
        <div className="note-eyebrow">
          <span>{usage.domain.name}</span>
          {usage.subtopic && (
            <>
              <span className="note-eyebrow-sep" aria-hidden="true">›</span>
              <span>{usage.subtopic.name}</span>
            </>
          )}
        </div>
      )}

      {/* Title */}
      <h2 className="note-title-serif">
        {note.title ?? "(無標題)"}
      </h2>

      {/* Summary */}
      {note.summary && (
        <p className="italic mb-5" style={{ fontSize: "var(--fs-body)", color: "var(--ap-text-2)" }}>
          {note.summary}
        </p>
      )}

      {/* Tags (view-only) */}
      {displayTags.length > 0 && (
        <div className="flex gap-1.5 flex-wrap mb-5">
          {displayTags.map((t) => (
            <span key={t} className="chip">#{t}</span>
          ))}
        </div>
      )}

      {/* Pending warning banner */}
      {note.status === "pending" && note.error_message && (
        <div
          className="mb-4 rounded-lg px-3 py-2.5 text-sm leading-relaxed"
          style={{ background: "var(--ap-warning-bg)", color: "var(--ap-warning)", border: "1px solid var(--sj-warning-line)" }}
        >
          <div className="flex items-center gap-1.5 mb-1 font-semibold">
            <Icon name="info" style={{ fontSize: 13 }} />
            擱置說明（API 額度／帳務）
          </div>
          <p className="whitespace-pre-wrap break-words">{friendlyErrorMessage(note.error_message)}</p>
          <p className="mt-1.5 opacity-80">加值或檢查設定後，從下方「⋯」按「重新分析」。</p>
        </div>
      )}

      {/* Error banner */}
      {note.status === "error" && note.error_message && (
        <div
          className="mb-4 rounded-lg px-3 py-2.5 text-sm leading-relaxed"
          style={{ background: "var(--ap-danger-bg)", color: "var(--ap-danger)", border: "1px solid var(--sj-danger-line)" }}
        >
          <div className="flex items-center gap-1.5 mb-1 font-semibold">
            <Icon name="error" style={{ fontSize: 13 }} />
            失敗原因
          </div>
          <p className="whitespace-pre-wrap break-words">{friendlyErrorMessage(note.error_message)}</p>
          <p className="mt-1.5 opacity-75">
            {/claude cli|claude login|failed to start claude/i.test(note.error_message)
              ? "從下方「⋯」按「重新分析」，系統會再試一次。"
              : /rate.?limit|429/i.test(note.error_message)
              ? "送得太快被擋了：系統等一下會自己重試，也可以從下方「⋯」按「重新分析」。"
              : /逾時|timeout|timed out/i.test(note.error_message)
              ? "連線逾時：請確認後端服務與網路正常後重試。"
              : /額度|quota|credit|billing/i.test(note.error_message)
              ? "API 額度不足：請至服務商帳戶加值後重試。"
              : /金鑰|api.?key|authentication|401/i.test(note.error_message)
              ? "API 金鑰問題：請至設定頁更新金鑰。"
              : "可以從下方「⋯」按「重新分析」再試一次；一直失敗的話，到設定頁確認 AI 引擎有接上。"}
          </p>
        </div>
      )}

      {/* Content body */}
      <article
        className="read-body whitespace-pre-wrap"
      >
        {body}
      </article>

      {/* 用在這些文章 */}
      {usage && (usage.drafts.length > 0 || note.status === "ready") && (
        <div className="mt-10 pt-6 hairline-t">
          <div className="panel-title mb-2">
            用在這些文章{usage.drafts.length > 0 ? <span className="tabular-nums"> · {usage.drafts.length}</span> : null}
          </div>
          {usage.drafts.length > 0 ? (
            <div className="note-usage-list">
              {usage.drafts.map((d) => (
                <a key={d.id} href={`/drafts#${d.id}`} className="note-usage-item" onClick={onOpenDraft}>
                  <Icon name="article" style={{ fontSize: 15, color: "var(--ap-text-2)" }} />
                  <span className="note-usage-title">{d.title}</span>
                  <span className="note-usage-meta tabular-nums">{formatAgo(d.created_at)}</span>
                </a>
              ))}
            </div>
          ) : (
            <p className="text-sm" style={{ color: "var(--ap-text-2)" }}>
              還沒有文章用到這則。
            </p>
          )}
        </div>
      )}

      {/* Related notes */}
      {note.status === "ready" && (
        <div className="mt-10 pt-6 hairline-t">
          <div className="flex items-center justify-between mb-3">
            <div className="panel-title">
              相關筆記{connections && connections.length > 0 ? <span className="tabular-nums"> · {connections.length}</span> : null}
            </div>
            <button
              onClick={onRelink}
              disabled={triggeringRelink || isRelinking}
              className="btn btn-ghost btn-sm" title="重新找一次跟這則相關的筆記"
            >
              <Icon name={isRelinking || triggeringRelink ? "autorenew" : "refresh"} style={{ fontSize: 13 }} />
              {note.has_embedding ? "重新找" : "現在處理"}
            </button>
          </div>
          {!note.has_embedding && !isRelinking && (
            <p className="text-sm mb-3" style={{ color: "var(--ap-text-2)" }}>
              還沒幫這則找相關筆記，系統會自己排隊處理。等很久都沒動靜，按上面的「現在處理」。
            </p>
          )}
          {(connections ?? []).length > 0 ? (
            <div className="space-y-2">
              {connections!.slice(0, 6).map(({ note: rel, strength, connection_type }) => (
                <button
                  key={rel.id}
                  onClick={() => onOpenRelated?.(rel.id)}
                  disabled={!onOpenRelated}
                  className="paper hover-lift w-full text-left px-4 py-3 disabled:cursor-default"
                >
                  <div className="flex items-center justify-between gap-2 mb-0.5">
                    <div className="text-base font-medium truncate flex-1">
                      {rel.title ?? "(無標題)"}
                    </div>
                    <div className="flex items-center gap-1.5 shrink-0">
                      {connection_type && (
                        <span className="tabular-nums text-xs" style={{ color: "var(--ap-text-2)" }}>
                          {connectionLabel(connection_type)}
                        </span>
                      )}
                      <span className="tabular-nums text-xs tabular-nums" style={{ color: "var(--ap-text-2)" }}>
                        {Math.round(strength * 100)}%
                      </span>
                    </div>
                  </div>
                  <div className="text-sm truncate" style={{ color: "var(--ap-text-2)" }}>
                    {rel.summary ?? ""}
                  </div>
                </button>
              ))}
            </div>
          ) : (
            note.has_embedding && !isRelinking && (
              <p className="text-sm" style={{ color: "var(--ap-text-2)" }}>
                還沒找到相關的筆記。
              </p>
            )
          )}
        </div>
      )}

      {/* Actions：常用的擺出來，清理文字、重新分析收進「⋯」 */}
      <div className="mt-8 pb-2 flex flex-wrap items-center gap-2">
        <button onClick={onEdit} className="btn btn-ghost">
          <Icon name="edit" filled style={{ fontSize: 15 }} />
          編輯
        </button>
        <a href={askAboutNoteHref(note)} className="btn btn-ink">
          <Icon name="chat" filled style={{ fontSize: 16 }} />
          問問這則
        </a>
        <MoreMenu>
          {(close) => (
            <>
              <button
                role="menuitem"
                className="menu-item"
                onClick={() => { close(); onNormalizeText(); }}
                disabled={busy || normalizing}
                title="簡體轉繁體，拿掉從網頁帶進來的程式碼殘渣"
              >
                <Icon name={normalizing ? "autorenew" : "auto_fix_high"} style={{ fontSize: 16 }} />
                {normalizing ? "清理中⋯" : "清理文字"}
              </button>
              <button
                role="menuitem"
                className="menu-item"
                onClick={() => { close(); onReanalyze(); }}
                disabled={busy || note.text_cleaned === false}
                title={note.text_cleaned === false ? "先清理文字，才能重新分析" : "請 AI 重讀這則，會用到 AI 額度"}
              >
                <Icon name={busy ? "autorenew" : "auto_awesome"} style={{ fontSize: 16 }} />
                {busy ? "AI 分析中⋯" : "重新分析"}
              </button>
            </>
          )}
        </MoreMenu>
        <button
          onClick={onDelete}
          className="btn btn-ghost"
          style={{ color: "var(--ap-danger)" }}
        >
          <Icon name="delete" filled style={{ fontSize: 15 }} />
          刪除
        </button>
      </div>
    </div>
  );
}

// ─── NoteEditForm ─────────────────────────────────────────────────────────────

interface EditFormProps {
  note: Note;
  rawContent: string;
  onRawContentChange: (v: string) => void;
  tagInput: string;
  onTagInputChange: (v: string) => void;
  tagInputRef: React.RefObject<HTMLInputElement>;
  displayTags: string[];
  onRemoveTag: (t: string) => void;
  onSubmitTag: () => void;
  onSave: () => void;
  onCancel: () => void;
  saving: boolean;
  autoSaved: boolean;
  assigningTag: boolean;
}

function NoteEditForm({
  rawContent,
  onRawContentChange,
  tagInput,
  onTagInputChange,
  tagInputRef,
  displayTags,
  onRemoveTag,
  onSubmitTag,
  onSave,
  onCancel,
  saving,
  autoSaved,
  assigningTag,
}: EditFormProps) {
  return (
    <>
      {/* Body */}
      <div className="px-7 py-6 pb-28">
        {/* Tags in edit mode */}
        <div className="flex gap-1.5 flex-wrap mb-5 items-center">
          {displayTags.map((t) => (
            <span key={t} className="chip flex items-center gap-1" style={{ paddingRight: 6 }}>
              #{t}
              <button
                onClick={() => onRemoveTag(t)}
                className="ui-hit-sm ui-hover opacity-60 hover:opacity-100"
                style={{ lineHeight: 1 }}
                title={`移除 #${t}`}
                aria-label={`移除 #${t}`}
              >
                <Icon name="close" style={{ fontSize: 12 }} />
              </button>
            </span>
          ))}
          <button
            onClick={() => tagInputRef.current?.focus()}
            className="chip flex items-center gap-1"
            style={{ background: "transparent", border: "1px dashed var(--ap-border)", color: "var(--ap-text-2)" }}
          >
            <Icon name="add" style={{ fontSize: 12 }} />
            新增標籤
          </button>
        </div>

        {/* Tag input */}
        <div
          className="field flex items-center gap-2 mb-5 px-3 py-2 rounded-lg"
          style={{ background: "var(--ap-fill)" }}
        >
          <Icon name="label" style={{ fontSize: 16, color: "var(--ap-text-3)" }} />
          <input
            ref={tagInputRef}
            value={tagInput}
            onChange={(e) => onTagInputChange(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") { e.preventDefault(); onSubmitTag(); }
              if (e.key === "," || e.key === " ") { e.preventDefault(); onSubmitTag(); }
            }}
            placeholder="輸入標籤後按 Enter⋯"
            disabled={assigningTag}
            className="flex-1 bg-transparent text-sm"
          />
        </div>

        {/* Content — markdown 編輯器（存純文字 markdown） */}
        <NoteMarkdownEditor value={rawContent} onChange={onRawContentChange} />
      </div>

      {/* Footer */}
      <div
        className="absolute left-0 right-0 bottom-0 px-7 py-3.5 hairline-t flex items-center justify-between"
        style={{ background: "var(--ap-surface)" }}
      >
        <button onClick={onCancel} className="btn btn-ghost">取消</button>
        <div className="flex items-center gap-2">
          {autoSaved && (
            <span className="flex items-center gap-1 text-xs" style={{ color: "var(--ap-text-2)" }}>
              <Icon name="cloud_done" style={{ fontSize: 13 }} />
              已自動儲存
            </span>
          )}
          <span className="tabular-nums text-xs" style={{ color: "var(--ap-text-2)" }}>
            {rawContent.length} 字
          </span>
          <button onClick={onSave} disabled={saving} className="btn btn-ink">
            <Icon name="check" filled style={{ fontSize: 15 }} />
            {saving ? "儲存中⋯" : "儲存變更"}
          </button>
        </div>
      </div>
    </>
  );
}

// ─── NoteDetailModal (orchestrator) ──────────────────────────────────────────

interface Props {
  note: Note;
  onClose: () => void;
  onOpenRelated?: (id: string) => void | Promise<void>;
  onNotePatched?: (n: Note) => void;
}

export function NoteDetailModal({ note, onClose, onOpenRelated, onNotePatched }: Props) {
  const qc = useQueryClient();
  const [editMode, setEditMode] = useState(false);
  const [rawContent, setRawContent] = useState(note.raw_content ?? "");
  const [autoSaved, setAutoSaved] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [tagInput, setTagInput] = useState("");
  const tagInputRef = useRef<HTMLInputElement>(null);
  const lastSavedRef = useRef(note.raw_content ?? "");
  const [isReanalyzing, setIsReanalyzing] = useState(false);
  const [isRelinking, setIsRelinking] = useState(false);
  const [reanalyzeTick, setReanalyzeTick] = useState(0);

  // ── SSE-backed polling ───────────────────────────────────────────────────
  const { polledNote, relinkPoll } = useNoteSSEPoller(note.id, {
    reanalyzeEnabled: isReanalyzing,
    relinkEnabled: isRelinking,
    reanalyzeTick,
  });

  useEffect(() => {
    if (!isReanalyzing || !polledNote) return;
    if (polledNote.status === "ready") {
      setIsReanalyzing(false);
      setReanalyzeTick(0);
      setRawContent(polledNote.raw_content ?? "");
      onNotePatched?.(polledNote);
      qc.invalidateQueries({ queryKey: ["notes"] });
      qc.invalidateQueries({ queryKey: ["note-tags", note.id] });
      qc.invalidateQueries({ queryKey: ["notes-stats"] });
      qc.invalidateQueries({ queryKey: ["connections", note.id] });
    } else if (polledNote.status === "error" || polledNote.status === "junk" || polledNote.status === "duplicate") {
      setIsReanalyzing(false);
      setReanalyzeTick(0);
      onNotePatched?.(polledNote);
      qc.invalidateQueries({ queryKey: ["notes"] });
      qc.invalidateQueries({ queryKey: ["notes-stats"] });
    }
  }, [isReanalyzing, polledNote, onNotePatched, qc, note.id]);

  useEffect(() => {
    if (relinkPoll && isRelinking && relinkPoll.has_embedding) {
      setIsRelinking(false);
      onNotePatched?.(relinkPoll);
      qc.invalidateQueries({ queryKey: ["notes"] });
      qc.invalidateQueries({ queryKey: ["connections", note.id] });
    }
  }, [relinkPoll?.has_embedding, isRelinking, relinkPoll, qc, note.id, onNotePatched]);

  // Resolved display note: polling result takes precedence when active
  const displayNote: Note = useMemo(() => {
    if (isReanalyzing && polledNote) return polledNote;
    if (isRelinking && relinkPoll) return relinkPoll;
    return note;
  }, [isReanalyzing, polledNote, isRelinking, relinkPoll, note]);

  // Reset when navigating to a different note
  useEffect(() => {
    setEditMode(false);
    setRawContent(note.raw_content ?? "");
    lastSavedRef.current = note.raw_content ?? "";
    setTagInput("");
    setIsReanalyzing(false);
    setIsRelinking(false);
    setReanalyzeTick(0);
  }, [note.id]);

  // 焦點進出、Tab 循環、Escape、背景不捲動都交給 <Dialog>（審查 #46、C6）

  // ── Data queries ─────────────────────────────────────────────────────────
  const { data: connections } = useQuery({
    queryKey: ["connections", note.id],
    queryFn: () => api.notes.connections(note.id),
    enabled: displayNote.status === "ready" && !isRelinking,
    staleTime: 30_000,
  });

  const { data: usage } = useQuery({
    queryKey: ["note-usage", note.id],
    queryFn: () => api.notes.usage(note.id),
    staleTime: 60_000,
  });

  const { data: noteTags } = useQuery({
    queryKey: ["note-tags", note.id],
    queryFn: () => api.tags.forNote(note.id),
    staleTime: 30_000,
  });
  const displayTags = noteTags?.map((t) => t.name) ?? note.tag_names ?? [];

  // ── Mutations ────────────────────────────────────────────────────────────
  const { mutate: saveNote, isPending: saving } = useMutation({
    mutationFn: () => api.notes.update(note.id, { raw_content: rawContent }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["notes"] });
      qc.invalidateQueries({ queryKey: ["note-tags", note.id] });
      lastSavedRef.current = rawContent;
      setEditMode(false);
    },
  });

  // 自動儲存（不關閉編輯模式，只把內容寫回）
  const { mutate: autosaveNote } = useMutation({
    mutationFn: (content: string) => api.notes.update(note.id, { raw_content: content }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["notes"] });
      setAutoSaved(true);
      setTimeout(() => setAutoSaved(false), 1800);
    },
  });
  const autosave = useAutosave(1200);
  const handleRawContentChange = useCallback(
    (v: string) => {
      setRawContent(v);
      autosave.schedule(() => {
        if (v === lastSavedRef.current) return;
        lastSavedRef.current = v;
        autosaveNote(v);
      });
    },
    [autosave, autosaveNote]
  );

  const { mutate: reanalyze, isPending: triggeringReanalyze } = useMutation({
    mutationFn: () => api.notes.reanalyze(note.id),
    onSuccess: (n) => {
      const { analysis_queued, ...rest } = n;
      onNotePatched?.(rest as Note);
      qc.invalidateQueries({ queryKey: ["notes"] });
      qc.invalidateQueries({ queryKey: ["note-tags", note.id] });
      if (!analysis_queued) {
        toast("還沒設定 AI 引擎，這則沒辦法重新分析。", {
          tone: "error",
          action: { label: "去設定", run: () => { window.location.href = "/settings"; } },
        });
        return;
      }
      setReanalyzeTick((t) => t + 1);
      setIsReanalyzing(true);
    },
    onError: (e: Error) => toast(e.message || "重新分析失敗", { tone: "error" }),
  });

  const { mutate: normalizeText, isPending: normalizing } = useMutation({
    mutationFn: () => api.notes.normalizeText(note.id),
    onSuccess: (n) => {
      setRawContent(n.raw_content ?? "");
      onNotePatched?.(n);
      qc.invalidateQueries({ queryKey: ["notes"] });
      qc.invalidateQueries({ queryKey: ["note-tags", note.id] });
    },
    onError: (e: Error) => toast(e.message || "清理失敗", { tone: "error" }),
  });

  const { mutate: relink, isPending: triggeringRelink } = useMutation({
    mutationFn: () => api.notes.relink(note.id),
    onSuccess: () => setIsRelinking(true),
    onError: (e: Error) => toast(e.message || "重新連結失敗", { tone: "error" }),
  });

  // 刪除跟清單頁同一套：先關掉、從清單藏起來，6 秒內可復原，時間到才真的刪。
  // 6 秒內重新整理或關掉視窗（pagehide）就當場送出，免得「說已刪除其實沒刪」。
  const requestDelete = useCallback(() => {
    const id = note.id;
    let state: "pending" | "sent" | "undone" = "pending";
    const send = (keepalive: boolean) => {
      if (state !== "pending") return undefined;
      state = "sent";
      window.removeEventListener("pagehide", onPageHide);
      return api.notes.delete(id, { keepalive });
    };
    const onPageHide = () => { void send(true)?.catch(() => {}); };
    window.addEventListener("pagehide", onPageHide);
    deferDelete({
      message: `已刪除「${note.title?.trim() || "這則筆記"}」`,
      hide: () => {
        hideNoteEverywhere(qc, id);
        onClose();
      },
      restore: () => {
        if (state === "pending") state = "undone";
        window.removeEventListener("pagehide", onPageHide);
        unhideNote(id);
        qc.invalidateQueries({ queryKey: ["notes"] });
        qc.invalidateQueries({ queryKey: ["search"] });
      },
      commit: async () => {
        const req = send(false);
        if (req) {
          const res = await req;
          if (!res.ok && res.status !== 404) throw new Error("沒刪成功，已放回去");
        }
        unhideNote(id);
        qc.invalidateQueries({ queryKey: ["notes"] });
        qc.invalidateQueries({ queryKey: ["notes-stats"] });
        qc.invalidateQueries({ queryKey: ["search"] });
      },
    });
  }, [note.id, note.title, qc, onClose]);

  const { mutate: assignTag, isPending: assigningTag } = useMutation({
    mutationFn: (name: string) => api.tags.assign([note.id], name),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["note-tags", note.id] });
      qc.invalidateQueries({ queryKey: ["notes"] });
      setTagInput("");
    },
    onError: (e: Error) => toast(e.message || "標籤沒加上去", { tone: "error" }),
  });

  const { mutate: removeTag } = useMutation({
    mutationFn: (name: string) => api.tags.unassign([note.id], name),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["note-tags", note.id] });
      qc.invalidateQueries({ queryKey: ["notes"] });
    },
    onError: (e: Error) => toast(e.message || "標籤沒拿掉", { tone: "error" }),
  });

  const submitTag = useCallback(() => {
    const name = tagInput.trim().replace(/^#/, "");
    if (!name) return;
    if (displayTags.includes(name)) { setTagInput(""); return; }
    assignTag(name);
  }, [tagInput, displayTags, assignTag]);

  const busy = isReanalyzing || triggeringReanalyze || normalizing || displayNote.status === "processing";

  // ── Render ───────────────────────────────────────────────────────────────
  return (
    <Dialog
      onClose={onClose}
      label={note.title || "筆記"}
      scrimStyle={{ padding: 24 }}
      className="dialog pop-in overflow-y-auto relative"
      style={{
          width: expanded ? "min(1100px, 96vw)" : "min(720px, 94vw)",
          height: expanded ? "96vh" : undefined,
          maxHeight: expanded ? "96vh" : "92vh",

          transition: "width var(--dur-base) ease, height var(--dur-base) ease",
        }}
    >
        {/* Header */}
        <div
          className="px-6 h-12 hairline-b flex items-center justify-between sticky top-0"
          style={{ background: "var(--ap-surface)", zIndex: 2 }}
        >
          <div className="flex items-center gap-2">
            {editMode ? (
              <span className="chip chip-accent flex items-center gap-1">
                <Icon name="edit" style={{ fontSize: 13 }} />
                編輯中
              </span>
            ) : isReanalyzing ? (
              <span className="chip chip-accent flex items-center gap-1">
                <Icon name="autorenew" filled style={{ fontSize: 13 }} />
                AI 重新分析中⋯
              </span>
            ) : isRelinking ? (
              <span className="chip chip-accent flex items-center gap-1">
                <Icon name="hub" filled style={{ fontSize: 13 }} />
                正在找相關筆記⋯
              </span>
            ) : (
              <>
                <NoteStatusDot status={displayNote.status} />
                <span className="tabular-nums text-xs" style={{ color: "var(--ap-text-2)" }}>
                  {formatAgo(displayNote.updated_at)}
                </span>
              </>
            )}
          </div>
          <div className="flex items-center gap-1">
            <button
              onClick={() => setExpanded((v) => !v)}
              className="btn-icon"
              aria-label={expanded ? "縮小" : "展開"}
              title={expanded ? "縮小" : "展開（更大的書寫空間）"}
            >
              <Icon name={expanded ? "close_fullscreen" : "open_in_full"} style={{ fontSize: 18 }} />
            </button>
            <button
              onClick={onClose}
              className="btn-icon"
              aria-label="關閉"
            >
              <Icon name="close" style={{ fontSize: 19 }} />
            </button>
          </div>
        </div>

        {/* Body: view or edit */}
        {editMode ? (
          <NoteEditForm
            note={displayNote}
            rawContent={rawContent}
            onRawContentChange={handleRawContentChange}
            tagInput={tagInput}
            onTagInputChange={setTagInput}
            tagInputRef={tagInputRef}
            displayTags={displayTags}
            onRemoveTag={removeTag}
            onSubmitTag={submitTag}
            onSave={() => { autosave.cancel(); saveNote(); }}
            onCancel={() => {
              autosave.cancel();
              setEditMode(false);
              setRawContent(note.raw_content ?? "");
              lastSavedRef.current = note.raw_content ?? "";
              setTagInput("");
            }}
            saving={saving}
            autoSaved={autoSaved}
            assigningTag={assigningTag}
          />
        ) : (
          <NoteDetailView
            note={displayNote}
            displayTags={displayTags}
            connections={connections}
            usage={usage}
            isReanalyzing={isReanalyzing}
            isRelinking={isRelinking}
            busy={busy}
            normalizing={normalizing}
            triggeringRelink={triggeringRelink}
            onEdit={() => setEditMode(true)}
            onReanalyze={() => reanalyze()}
            onNormalizeText={() => normalizeText()}
            onRelink={() => relink()}
            onOpenRelated={onOpenRelated}
            onOpenDraft={onClose}
            onDelete={requestDelete}
          />
        )}
    </Dialog>
  );
}
