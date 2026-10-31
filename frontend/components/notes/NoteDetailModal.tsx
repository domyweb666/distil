"use client";

import { useEffect, useState, useCallback, useRef, useMemo } from "react";
import { useEscape } from "@/lib/escapeStack";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, API_PUBLIC_BASE, type Note, type NoteConnection } from "@/lib/api";
import { formatAgo } from "@/lib/time";
import { useAutosave } from "@/lib/useAutosave";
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
    return "API 請求過於頻繁（rate limit），稍後系統會自動重試。";
  if ((low.includes("404") && (low.includes("not_found") || low.includes("model"))) || low.includes("模型已下架"))
    return "指定的模型已下架或無權限，請至設定頁更新模型。";
  if (low.includes("timeout") || low.includes("timed out") || low.includes("逾時") || low.includes("connection"))
    return "連線逾時，請確認網路與後端服務後重試。";
  if (low.includes("json") && (low.includes("parse") || low.includes("decode") || low.includes("invalid")))
    return "AI 回傳內容無法解析（非標準 JSON），可嘗試重新分析。";
  return raw;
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
        // Exponential backoff: 1s → 2s → 4s → … → 30s max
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
  isReanalyzing: boolean;
  isRelinking: boolean;
  busy: boolean;
  normalizing: boolean;
  triggeringRelink: boolean;
  deleting: boolean;
  showDeleteConfirm: boolean;
  onSetShowDeleteConfirm: (v: boolean) => void;
  onEdit: () => void;
  onReanalyze: () => void;
  onNormalizeText: () => void;
  onRelink: () => void;
  onOpenRelated?: (id: string) => void | Promise<void>;
  onDelete: () => void;
}

function NoteDetailView({
  note,
  displayTags,
  connections,
  isReanalyzing,
  isRelinking,
  busy,
  normalizing,
  triggeringRelink,
  deleting,
  showDeleteConfirm,
  onSetShowDeleteConfirm,
  onEdit,
  onReanalyze,
  onNormalizeText,
  onRelink,
  onOpenRelated,
  onDelete,
}: ViewProps) {
  const body = note.processed_text || note.raw_content;

  return (
    <div className="px-7 py-6 pb-28">
      {/* Status strip */}
      <div
        className="flex flex-wrap items-center gap-x-4 gap-y-1.5 mb-4 px-3 py-2 rounded-lg text-[12px]"
        style={{ background: "var(--canvas-dim)", color: "var(--ink-3)" }}
      >
        <span>
          <span style={{ color: "var(--ink-4)" }}>文字清理：</span>
          {note.text_cleaned === true ? "是" : note.text_cleaned === false ? "否" : "—"}
        </span>
        {note.status === "ready" && (
          <>
            <span style={{ color: "var(--line-2)" }}>·</span>
            <span>
              <span style={{ color: "var(--ink-4)" }}>向量：</span>
              {note.has_embedding ? "已向量化" : "未向量"}
            </span>
            <span style={{ color: "var(--line-2)" }}>·</span>
            <span>
              <span style={{ color: "var(--ink-4)" }}>連結：</span>
              <span className="font-mono tabular-nums">{note.connection_count}</span> 則
            </span>
          </>
        )}
        {note.word_count > 0 && (
          <>
            <span style={{ color: "var(--line-2)" }}>·</span>
            <span>
              <span style={{ color: "var(--ink-4)" }}>字數：</span>
              <span className="font-mono tabular-nums">{note.word_count}</span>
            </span>
          </>
        )}
      </div>

      {/* Title */}
      <h2
        className="font-serif font-medium mb-3"
        style={{ fontSize: 26, lineHeight: 1.25, letterSpacing: "-0.01em" }}
      >
        {note.title ?? "(無標題)"}
      </h2>

      {/* Summary */}
      {note.summary && (
        <p className="font-serif italic mb-5" style={{ fontSize: 15, color: "var(--ink-3)" }}>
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
          className="mb-4 rounded-lg px-3 py-2.5 text-[12px] leading-relaxed"
          style={{ background: "oklch(0.97 0.03 80)", color: "oklch(0.42 0.10 65)", border: "1px solid oklch(0.85 0.09 80)" }}
        >
          <div className="flex items-center gap-1.5 mb-1 font-semibold">
            <Icon name="info" style={{ fontSize: 13 }} />
            擱置說明（API 額度／帳務）
          </div>
          <p className="whitespace-pre-wrap break-words">{friendlyErrorMessage(note.error_message)}</p>
          <p className="mt-1.5 opacity-80">請加值或檢查設定後，按下方「重新分析」。</p>
        </div>
      )}

      {/* Error banner */}
      {note.status === "error" && note.error_message && (
        <div
          className="mb-4 rounded-lg px-3 py-2.5 text-[12px] leading-relaxed"
          style={{ background: "rgba(181,68,58,0.07)", color: "#96362e", border: "1px solid rgba(181,68,58,0.18)" }}
        >
          <div className="flex items-center gap-1.5 mb-1 font-semibold">
            <Icon name="error" style={{ fontSize: 13 }} />
            失敗原因
          </div>
          <p className="whitespace-pre-wrap break-words">{friendlyErrorMessage(note.error_message)}</p>
          <p className="mt-1.5 opacity-75">
            {/claude cli|claude login|failed to start claude/i.test(note.error_message)
              ? "修復方式：可直接點「重新分析」，系統會重新嘗試。"
              : /rate.?limit|429/i.test(note.error_message)
              ? "速率限制：系統稍後會自動重試，或可手動點「重新分析」。"
              : /逾時|timeout|timed out/i.test(note.error_message)
              ? "連線逾時：請確認後端服務與網路正常後重試。"
              : /額度|quota|credit|billing/i.test(note.error_message)
              ? "API 額度不足：請至服務商帳戶加值後重試。"
              : /金鑰|api.?key|authentication|401/i.test(note.error_message)
              ? "API 金鑰問題：請至設定頁更新金鑰。"
              : "可嘗試點「重新分析」；若持續失敗請檢查後端 logs。"}
          </p>
        </div>
      )}

      {/* Content body */}
      <article
        className="font-serif whitespace-pre-wrap"
        style={{ fontSize: 15, lineHeight: 1.75, color: "var(--ink-2)" }}
      >
        {body}
      </article>

      {/* Related notes */}
      {note.status === "ready" && (
        <div className="mt-10 pt-6 hairline-t">
          <div className="flex items-center justify-between mb-3">
            <div className="font-mono text-[10px] uppercase tracking-[0.2em]" style={{ color: "var(--ink-3)" }}>
              相關筆記{connections && connections.length > 0 ? ` · ${connections.length}` : ""}
            </div>
            <button
              onClick={onRelink}
              disabled={triggeringRelink || isRelinking}
              className="text-[11px] flex items-center gap-1 px-2 py-1 rounded-md ui-hover disabled:opacity-50"
              style={{ color: "var(--ink-3)" }}
              title={note.has_embedding ? "重建語意連結" : "生成向量並建立連結"}
            >
              <Icon name={isRelinking || triggeringRelink ? "autorenew" : "refresh"} style={{ fontSize: 13 }} />
              {note.has_embedding ? "重新連結" : "生成向量"}
            </button>
          </div>
          {!note.has_embedding && !isRelinking && (
            <p className="text-[12px] mb-3" style={{ color: "var(--ink-4)" }}>
              尚未向量化。後台會自動排隊；久未更新可按上方「生成向量」重試。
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
                    <div className="font-serif text-[14px] font-medium truncate flex-1">
                      {rel.title ?? "(無標題)"}
                    </div>
                    <div className="flex items-center gap-1.5 shrink-0">
                      {connection_type && (
                        <span className="font-mono text-[9px] uppercase tracking-[0.14em]" style={{ color: "var(--ink-4)" }}>
                          {connection_type}
                        </span>
                      )}
                      <span className="font-mono text-[10px] tabular-nums" style={{ color: "var(--ink-3)" }}>
                        {Math.round(strength * 100)}%
                      </span>
                    </div>
                  </div>
                  <div className="text-[12px] truncate" style={{ color: "var(--ink-3)" }}>
                    {rel.summary ?? ""}
                  </div>
                </button>
              ))}
            </div>
          ) : (
            note.has_embedding && !isRelinking && (
              <p className="text-[12px]" style={{ color: "var(--ink-4)" }}>
                尚未發現相關筆記。
              </p>
            )
          )}
        </div>
      )}

      {/* Actions */}
      {!showDeleteConfirm && (
        <div className="mt-8 pb-2 flex flex-wrap items-center gap-2">
          <button onClick={onEdit} className="btn btn-ghost">
            <Icon name="edit" filled style={{ fontSize: 15 }} />
            編輯
          </button>
          <a href="/chat" className="btn btn-ink">
            <Icon name="chat" filled style={{ fontSize: 16 }} />
            問 AI 關於這則
          </a>
          <button
            onClick={onNormalizeText}
            disabled={busy || normalizing}
            className="btn btn-ghost"
            title="簡繁統一 + 去除 HTML/CSS，完成後標記「已清理文字」"
          >
            <Icon name={normalizing ? "autorenew" : "auto_fix_high"} filled style={{ fontSize: 15 }} />
            {normalizing ? "清理中…" : "清理文字"}
          </button>
          <button
            onClick={onReanalyze}
            disabled={busy || note.text_cleaned === false}
            className="btn btn-ghost"
            title={note.text_cleaned === false ? "請先清理文字後，才能重新分析" : "呼叫 AI，可能產生費用"}
          >
            <Icon name={busy ? "autorenew" : "auto_awesome"} filled style={{ fontSize: 15 }} />
            {busy ? "AI 分析中⋯" : "重新分析"}
          </button>
          <button
            onClick={() => onSetShowDeleteConfirm(true)}
            className="btn btn-ghost"
            style={{ color: "oklch(0.55 0.18 25)" }}
          >
            <Icon name="delete" filled style={{ fontSize: 15 }} />
            刪除
          </button>
        </div>
      )}

      {/* Delete confirm */}
      {showDeleteConfirm && (
        <div
          className="mt-8 px-4 py-3 rounded-lg flex flex-wrap items-center gap-2"
          style={{ background: "rgba(181,68,58,0.06)", border: "1px solid rgba(181,68,58,0.22)" }}
        >
          <span className="text-[13px] font-semibold" style={{ color: "#96362e" }}>
            確定刪除此筆記？此動作無法復原。
          </span>
          <div className="flex items-center gap-2 ml-auto">
            <button onClick={() => onSetShowDeleteConfirm(false)} className="btn btn-ghost">取消</button>
            <button
              onClick={onDelete}
              disabled={deleting}
              className="btn"
              style={{ background: "#96362e", color: "white" }}
            >
              <Icon name={deleting ? "autorenew" : "delete"} filled style={{ fontSize: 15 }} />
              {deleting ? "刪除中…" : "確認刪除"}
            </button>
          </div>
        </div>
      )}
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
            style={{ background: "transparent", border: "1px dashed var(--line)", color: "var(--ink-3)" }}
          >
            <Icon name="add" style={{ fontSize: 12 }} />
            新增標籤
          </button>
        </div>

        {/* Tag input */}
        <div
          className="field flex items-center gap-2 mb-5 px-3 py-2 rounded-lg"
          style={{ background: "var(--canvas-dim)" }}
        >
          <Icon name="label" style={{ fontSize: 16, color: "var(--ink-4)" }} />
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
            className="flex-1 bg-transparent text-[13px]"
          />
        </div>

        {/* Content — markdown 編輯器（存純文字 markdown） */}
        <NoteMarkdownEditor value={rawContent} onChange={onRawContentChange} />
      </div>

      {/* Footer */}
      <div
        className="absolute left-0 right-0 bottom-0 px-7 py-3.5 hairline-t flex items-center justify-between"
        style={{ background: "var(--paper)" }}
      >
        <button onClick={onCancel} className="btn btn-ghost">取消</button>
        <div className="flex items-center gap-2">
          {autoSaved && (
            <span className="flex items-center gap-1 text-[11px]" style={{ color: "var(--ink-4)" }}>
              <Icon name="cloud_done" style={{ fontSize: 13 }} />
              已自動儲存
            </span>
          )}
          <span className="font-mono text-[11px]" style={{ color: "var(--ink-4)" }}>
            {rawContent.length} 字
          </span>
          <button onClick={onSave} disabled={saving} className="btn btn-ink">
            <Icon name="check" filled style={{ fontSize: 15 }} />
            {saving ? "儲存中…" : "儲存變更"}
          </button>
        </div>
      </div>
    </>
  );
}

// ─── NoteDetailModal (orchestrator) ──────────────────────────────────────────

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"]), [contenteditable="true"]';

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
  const modalRef = useRef<HTMLElement>(null);
  const lastSavedRef = useRef(note.raw_content ?? "");
  const [isReanalyzing, setIsReanalyzing] = useState(false);
  const [isRelinking, setIsRelinking] = useState(false);
  const [showDeleteConfirm, setShowDeleteConfirm] = useState(false);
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
    } else if (polledNote.status === "error" || polledNote.status === "junk") {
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
    setShowDeleteConfirm(false);
    setIsReanalyzing(false);
    setIsRelinking(false);
    setReanalyzeTick(0);
  }, [note.id]);

  // 進得去、出得來、回得去（W2-8 怎麼做八；審查 #46）：
  // 開啟時記住是誰打開的，焦點放到面板裡第一個可操作項；關閉（卸載）時還回去。
  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null;
    const first = modalRef.current?.querySelector<HTMLElement>(FOCUSABLE);
    (first ?? modalRef.current)?.focus();
    return () => {
      if (opener && document.contains(opener)) opener.focus();
    };
  }, []);

  // Tab 在面板裡循環，不會跑到底下的頁面
  const trapTab = (e: React.KeyboardEvent) => {
    if (e.key !== "Tab" || !modalRef.current) return;
    const nodes = Array.from(modalRef.current.querySelectorAll<HTMLElement>(FOCUSABLE))
      .filter((el) => !el.hasAttribute("disabled") && el.offsetParent !== null);
    if (nodes.length === 0) { e.preventDefault(); return; }
    const first = nodes[0];
    const last = nodes[nodes.length - 1];
    const active = document.activeElement;
    if (e.shiftKey && (active === first || active === modalRef.current)) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && active === last) { e.preventDefault(); first.focus(); }
  };

  // ESC 走全站堆疊（只關最上面那層）；body scroll lock
  useEscape(true, onClose);
  useEffect(() => {
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { document.body.style.overflow = prev; };
  }, []);

  // ── Data queries ─────────────────────────────────────────────────────────
  const { data: connections } = useQuery({
    queryKey: ["connections", note.id],
    queryFn: () => api.notes.connections(note.id),
    enabled: displayNote.status === "ready" && !isRelinking,
    staleTime: 30_000,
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
        alert("尚未設定 Anthropic API 金鑰（或金鑰為空白）。請至設定頁填寫後再按「重新分析」。");
        return;
      }
      setReanalyzeTick((t) => t + 1);
      setIsReanalyzing(true);
    },
    onError: (e: Error) => alert(e.message || "重新分析失敗"),
  });

  const { mutate: normalizeText, isPending: normalizing } = useMutation({
    mutationFn: () => api.notes.normalizeText(note.id),
    onSuccess: (n) => {
      setRawContent(n.raw_content ?? "");
      onNotePatched?.(n);
      qc.invalidateQueries({ queryKey: ["notes"] });
      qc.invalidateQueries({ queryKey: ["note-tags", note.id] });
    },
    onError: (e: Error) => alert(e.message || "清理失敗"),
  });

  const { mutate: relink, isPending: triggeringRelink } = useMutation({
    mutationFn: () => api.notes.relink(note.id),
    onSuccess: () => setIsRelinking(true),
    onError: (e: Error) => alert(e.message || "重新連結失敗"),
  });

  const { mutate: deleteNote, isPending: deleting } = useMutation({
    mutationFn: () => api.notes.delete(note.id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["notes"] });
      qc.invalidateQueries({ queryKey: ["notes-stats"] });
      onClose();
    },
  });

  const { mutate: assignTag, isPending: assigningTag } = useMutation({
    mutationFn: (name: string) => api.tags.assign([note.id], name),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["note-tags", note.id] });
      qc.invalidateQueries({ queryKey: ["notes"] });
      setTagInput("");
    },
    onError: (e: Error) => alert(e.message || "無法新增標籤"),
  });

  const { mutate: removeTag } = useMutation({
    mutationFn: (name: string) => api.tags.unassign([note.id], name),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["note-tags", note.id] });
      qc.invalidateQueries({ queryKey: ["notes"] });
    },
    onError: (e: Error) => alert(e.message || "無法移除標籤"),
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
    <div
      onClick={onClose}
      className="fixed inset-0 flex items-center justify-center p-6"
      style={{ background: "rgba(0,0,0,0.32)", zIndex: "var(--z-modal)" }}
    >
      <aside
        ref={modalRef}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-label={note.title || "筆記"}
        onKeyDown={trapTab}
        onClick={(e) => e.stopPropagation()}
        className="paper overflow-y-auto relative"
        style={{ outline: "none",
          width: expanded ? "min(1100px, 96vw)" : "min(720px, 94vw)",
          height: expanded ? "96vh" : undefined,
          maxHeight: expanded ? "96vh" : "92vh",
          boxShadow: "0 40px 100px -20px rgba(0,0,0,.35)",
          transition: "width 0.18s ease, height 0.18s ease",
        }}
      >
        {/* Header */}
        <div
          className="px-7 py-5 hairline-b flex items-center justify-between sticky top-0"
          style={{ background: "var(--paper)", zIndex: 2 }}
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
                語意連結更新中⋯
              </span>
            ) : (
              <>
                <NoteStatusDot status={displayNote.status} />
                <span className="font-mono text-[11px]" style={{ color: "var(--ink-4)" }}>
                  {formatAgo(displayNote.updated_at)}
                </span>
              </>
            )}
          </div>
          <div className="flex items-center gap-1">
            <button
              onClick={() => setExpanded((v) => !v)}
              className="w-8 h-8 rounded-lg ui-hover flex items-center justify-center"
              aria-label={expanded ? "縮小" : "展開"}
              title={expanded ? "縮小" : "展開（更大的書寫空間）"}
            >
              <Icon name={expanded ? "close_fullscreen" : "open_in_full"} style={{ fontSize: 18 }} />
            </button>
            <button
              onClick={onClose}
              className="w-8 h-8 rounded-lg ui-hover flex items-center justify-center"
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
            isReanalyzing={isReanalyzing}
            isRelinking={isRelinking}
            busy={busy}
            normalizing={normalizing}
            triggeringRelink={triggeringRelink}
            deleting={deleting}
            showDeleteConfirm={showDeleteConfirm}
            onSetShowDeleteConfirm={setShowDeleteConfirm}
            onEdit={() => setEditMode(true)}
            onReanalyze={() => reanalyze()}
            onNormalizeText={() => normalizeText()}
            onRelink={() => relink()}
            onOpenRelated={onOpenRelated}
            onDelete={() => deleteNote()}
          />
        )}
      </aside>
    </div>
  );
}
