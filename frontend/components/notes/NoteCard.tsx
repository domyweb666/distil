import type { Note } from "@/lib/api";
import { formatAgo } from "@/lib/time";
import { NoteStatusDot } from "./NoteStatusDot";
import { Icon, type IconName } from "@/components/ui/Icon";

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

const SRC_ICON: Record<string, IconName> = {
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
  const isDup = note.status === "duplicate";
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
        padding: "var(--sp-4)",
        minHeight: 148,
        outline: selected ? "2px solid var(--ap-accent)" : "none",
        outlineOffset: selected ? -2 : 0,
        opacity: isJunk || isDup ? 0.5 : isPending ? 0.82 : 1,
      }}
    >
      {/* Checkbox overlay for selection mode */}
      {selectable && (
        <div
          className="absolute top-3 left-3 w-4 h-4 rounded-sm flex items-center justify-center"
          style={{
            background: selected ? "var(--ap-accent)" : "var(--ap-surface)",
            border: "1px solid " + (selected ? "var(--ap-accent)" : "var(--ap-border-strong)"),
          }}
        >
          {selected && (
            <Icon name="check" style={{ fontSize: 14, color: "var(--ap-text-on-color)" }} />
          )}
        </div>
      )}

      {/* ── Header: source icon + first tag chip + time ── */}
      <header
        className="flex items-center justify-between mb-3"
        style={{ paddingLeft: selectable ? 22 : 0 }}
      >
        <div className="flex items-center gap-2">
          <Icon name={icon} style={{ fontSize: 15, color: "var(--ap-text-2)" }} />
          {firstTag && (
            <span className="chip chip-accent" style={{ fontSize: "var(--fs-caption)" }}>
              {firstTag}
            </span>
          )}
        </div>
        <span className="tabular-nums text-xs" style={{ color: "var(--ap-text-2)" }}>
          {formatAgo(note.updated_at)}
        </span>
      </header>

      {/* ── Title ── */}
      <h3
        className="font-medium leading-tight mb-2"
        style={{
          fontSize: "var(--fs-heading)",
          textDecoration: isJunk ? "line-through" : "none",
          color: "var(--ap-text)",
        }}
      >
        {note.title ?? "(無標題)"}
      </h3>

      {/* ── Summary ── */}
      <p
        className="text-sm leading-relaxed flex-1"
        style={{ color: isJunk ? "var(--ap-text-3)" : "var(--ap-text-body)" }}
      >
        {note.summary ?? (isPending ? "尚未分析⋯" : "")}
      </p>

      {/* ── Status pills ── */}
      <div className="flex flex-wrap gap-1.5 mt-2.5">
        {/* Connection status：有連結才說話；「已向量化/未向量」是工程術語，不外漏 */}
        {note.status === "ready" && (
          note.has_embedding
            ? (note.connection_count > 0 && (
              <span className="chip chip-accent" style={{ fontSize: "var(--fs-caption)" }}>
                <Icon name="hub" style={{ fontSize: 11 }} />
                {`連結 ${note.connection_count}`}
              </span>
            ))
            : (
              <span className="chip" style={{ fontSize: "var(--fs-caption)", color: "var(--ap-text-2)" }}>
                <Icon name="schedule" style={{ fontSize: 11 }} />
                連結準備中
              </span>
            )
        )}

        {/* Text-cleaning needed */}
        {(note.status === "pending" || note.status === "processing" || note.status === "error") &&
          note.text_cleaned === false && (
          <span className="chip chip-warn" style={{ fontSize: "var(--fs-caption)" }}>待清理文字</span>
        )}

        {/* Queued for analysis */}
        {note.status === "pending" && note.text_cleaned === true && (
          <span className="chip chip-accent" style={{ fontSize: "var(--fs-caption)" }}>
            <Icon name="schedule" style={{ fontSize: 11 }} />
            排隊分析中
          </span>
        )}
      </div>

      {/* ── Pending error message ── */}
      {isPending && note.error_message && (
        <div
          className="mt-2 text-xs leading-snug px-2.5 py-1.5 rounded"
          style={{ background: "var(--ap-warning-bg)", color: "var(--ap-warning)", border: "1px solid var(--sj-warning-line)" }}
        >
          {(() => { const m = friendlyErrorMessage(note.error_message); return m.length > 140 ? m.slice(0, 140) + "⋯" : m; })()}
        </div>
      )}

      {/* ── Failure banner ── */}
      {isFailed && (
        <div
          className="mt-2 text-xs leading-snug px-2.5 py-1.5 rounded flex items-center gap-1.5"
          style={{ background: "var(--ap-danger-bg)", color: "var(--ap-danger)", border: "1px solid var(--sj-danger-line)" }}
        >
          <Icon name="error" className="shrink-0" style={{ fontSize: 12 }} />
          <span>分析失敗 · 點擊重試</span>
        </div>
      )}

      {/* ── Footer: status dot + remaining tags + counts ── */}
      <footer className="flex items-center justify-between mt-3 pt-3 hairline-t">
        <div className="flex items-center gap-1.5 flex-wrap">
          <NoteStatusDot status={note.status} />
          {restTags.slice(0, 4).map((t) => (
            <span key={t} className="chip" style={{ fontSize: "var(--fs-caption)" }}>{t}</span>
          ))}
          {restTags.length > 4 && (
            <span className="chip" style={{ fontSize: "var(--fs-caption)", color: "var(--ap-text-2)" }}
              title={restTags.slice(4).join("、")}>
              +{restTags.length - 4}
            </span>
          )}
        </div>
        <div className="flex items-center gap-3 tabular-nums text-xs" style={{ color: "var(--ap-text-2)" }}>
          {note.word_count > 0 && <span>{note.word_count} 字</span>}
          {note.connection_count > 0 && (
            <span className="flex items-center gap-0.5">
              <Icon name="star" style={{ fontSize: 12 }} />
              {note.connection_count}
            </span>
          )}
        </div>
      </footer>
    </article>
  );
}
