import type { Note } from "@/lib/api";
import { formatAgo } from "@/lib/time";
import { NoteStatusDot } from "./NoteStatusDot";

function friendlyErrorMessage(raw: string): string {
  const low = raw.toLowerCase();
  if (low.includes("failed to start claude code") || low.includes("claude code sdk returned error"))
    return "Claude CLI 無法啟動，請執行 claude login";
  if (low.includes("credit balance") || low.includes("too low") || low.includes("quota") || low.includes("額度"))
    return "API 額度不足，請加值後重試";
  if (low.includes("api_key") || low.includes("authentication") || low.includes("401") || low.includes("金鑰"))
    return "API 金鑰無效，請至設定頁更新";
  if (low.includes("rate_limit") || low.includes("429"))
    return "請求過於頻繁，稍後自動重試";
  if (low.includes("timeout") || low.includes("逾時"))
    return "連線逾時，請重試";
  return raw;
}

const SRC_ICON: Record<string, string> = {
  pdf:     "picture_as_pdf",
  text:    "subject",
  youtube: "smart_display",
  image:   "image",
  url:     "link",
  podcast: "graphic_eq",
};


interface Props {
  note: Note;
  onOpen?: (note: Note) => void;
  selectable?: boolean;
  selected?: boolean;
  onToggleSelect?: (id: string) => void;
}

export function NoteCard({ note, onOpen, selectable, selected, onToggleSelect }: Props) {
  const icon   = SRC_ICON[note.source_type] ?? "subject";
  const tags   = note.tag_names ?? [];
  const isJunk = note.status === "junk";
  const isFailed  = note.status === "error";
  const isPending = note.status === "pending";
  const [firstTag, ...restTags] = tags;

  const handleClick = () => {
    if (selectable) { onToggleSelect?.(note.id); return; }
    onOpen?.(note);
  };

  return (
    <article
      onClick={handleClick}
      role="button"
      tabIndex={0}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); handleClick(); }
      }}
      className="paper hover-lift flex flex-col cursor-pointer relative"
      style={{
        padding: "22px",
        minHeight: 200,
        outline: selected ? "2px solid var(--ink)" : "none",
        outlineOffset: selected ? -2 : 0,
        opacity: isJunk ? 0.5 : isPending ? 0.82 : 1,
      }}
    >
      {/* Checkbox overlay for selection mode */}
      {selectable && (
        <div
          className="absolute top-3 left-3 w-5 h-5 rounded flex items-center justify-center"
          style={{
            background: selected ? "var(--ink)" : "var(--paper)",
            border: "1.5px solid " + (selected ? "var(--ink)" : "var(--line-2)"),
          }}
        >
          {selected && (
            <span className="material-symbols-outlined" style={{ fontSize: 14, color: "var(--paper)" }}>check</span>
          )}
        </div>
      )}

      {/* ── Header: source icon + first tag chip + time ── */}
      <header
        className="flex items-center justify-between mb-3"
        style={{ paddingLeft: selectable ? 22 : 0 }}
      >
        <div className="flex items-center gap-2">
          <span className="material-symbols-outlined" style={{ fontSize: 15, color: "var(--ink-3)" }}>
            {icon}
          </span>
          {firstTag && (
            <span className="chip chip-accent" style={{ fontSize: 10.5 }}>
              {firstTag}
            </span>
          )}
        </div>
        <span className="font-mono text-[11px]" style={{ color: "var(--ink-4)" }}>
          {formatAgo(note.updated_at)}
        </span>
      </header>

      {/* ── Title ── */}
      <h3
        className="font-serif font-medium leading-tight mb-2"
        style={{
          fontSize: 17,
          textDecoration: isJunk ? "line-through" : "none",
          color: "var(--ink)",
        }}
      >
        {note.title ?? "(無標題)"}
      </h3>

      {/* ── Summary ── */}
      <p
        className="text-[13px] leading-relaxed flex-1"
        style={{ color: isJunk ? "var(--ink-4)" : "var(--ink-2)" }}
      >
        {note.summary ?? (isPending ? "尚未分析⋯" : "")}
      </p>

      {/* ── Status pills ── */}
      <div className="flex flex-wrap gap-1.5 mt-2.5">
        {/* Connection status：有連結才說話；「已向量化/未向量」是工程術語，不外漏 */}
        {note.status === "ready" && (
          note.has_embedding
            ? (note.connection_count > 0 && (
              <span className="chip chip-accent" style={{ fontSize: 10 }}>
                <span className="material-symbols-outlined" style={{ fontSize: 11 }}>hub</span>
                {`連結 ${note.connection_count}`}
              </span>
            ))
            : (
              <span className="chip" style={{ fontSize: 10, color: "var(--ink-3)" }}>
                <span className="material-symbols-outlined" style={{ fontSize: 11 }}>schedule</span>
                連結準備中
              </span>
            )
        )}

        {/* Text-cleaning needed */}
        {(note.status === "pending" || note.status === "processing" || note.status === "error") &&
          note.text_cleaned === false && (
          <span className="chip chip-warn" style={{ fontSize: 10 }}>待清理文字</span>
        )}

        {/* Queued for analysis */}
        {note.status === "pending" && note.text_cleaned === true && (
          <span className="chip chip-accent" style={{ fontSize: 10 }}>
            <span className="material-symbols-outlined" style={{ fontSize: 11 }}>schedule</span>
            排隊分析中
          </span>
        )}
      </div>

      {/* ── Pending error message ── */}
      {isPending && note.error_message && (
        <div
          className="mt-2 text-[11px] leading-snug px-2.5 py-1.5 rounded"
          style={{ background: "oklch(0.97 0.03 80)", color: "oklch(0.50 0.12 65)", border: "1px solid oklch(0.85 0.09 80)" }}
        >
          {(() => { const m = friendlyErrorMessage(note.error_message); return m.length > 140 ? m.slice(0, 140) + "…" : m; })()}
        </div>
      )}

      {/* ── Failure banner ── */}
      {isFailed && (
        <div
          className="mt-2 text-[11px] leading-snug px-2.5 py-1.5 rounded flex items-center gap-1.5"
          style={{ background: "rgba(181,68,58,0.07)", color: "#96362e", border: "1px solid rgba(181,68,58,0.18)" }}
        >
          <span className="material-symbols-outlined shrink-0" style={{ fontSize: 12 }}>error</span>
          <span>分析失敗 · 點擊重試</span>
        </div>
      )}

      {/* ── Footer: status dot + remaining tags + counts ── */}
      <footer className="flex items-center justify-between mt-3 pt-3 hairline-t">
        <div className="flex items-center gap-1.5 flex-wrap">
          <NoteStatusDot status={note.status} />
          {restTags.slice(0, 4).map((t) => (
            <span key={t} className="chip" style={{ fontSize: 10 }}>{t}</span>
          ))}
          {restTags.length > 4 && (
            <span className="chip" style={{ fontSize: 10, color: "var(--ink-3)" }}
              title={restTags.slice(4).join("、")}>
              +{restTags.length - 4}
            </span>
          )}
        </div>
        <div className="flex items-center gap-3 font-mono text-[11px]" style={{ color: "var(--ink-4)" }}>
          {note.word_count > 0 && <span>{note.word_count} 字</span>}
          {note.connection_count > 0 && (
            <span className="flex items-center gap-0.5">
              <span className="material-symbols-outlined" style={{ fontSize: 12 }}>star</span>
              {note.connection_count}
            </span>
          )}
        </div>
      </footer>
    </article>
  );
}
