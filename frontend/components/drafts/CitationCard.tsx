"use client";

import { useEffect, useRef } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { DraftSourceItem } from "@/lib/draftContent";
import { formatAgo } from "@/lib/time";
import { useEscape } from "@/lib/escapeStack";
import { Icon } from "@/components/ui/Icon";
import type { DraftPath } from "./useDraftPath";

/**
 * 引用卡：點正文的 [n] 原地打開，不跳頁。
 * 草稿只存 meta.note_ids，沒有句子跟筆記的對應，所以只放筆記標題與摘錄開頭，不標出被引用的句子。
 */
export function CitationCard({
  items,
  index,
  pos,
  path,
  onIndex,
  onClose,
  onOpenNote,
}: {
  items: DraftSourceItem[];
  index: number;
  /** 相對於捲動容器內容的位置（卡片左上角） */
  pos: { top: number; left: number };
  path: DraftPath;
  onIndex: (i: number) => void;
  onClose: () => void;
  onOpenNote: (noteId: string) => void;
}) {
  const cardRef = useRef<HTMLDivElement | null>(null);
  const returnFocusRef = useRef<HTMLElement | null>(null);
  // 點外面關的時候焦點跟著滑鼠走，不搶回來；Esc 或按鈕關才把焦點還回去
  const restoreFocusRef = useRef(true);
  const item = items[index];
  const total = items.length;

  // 打開時把焦點移進卡片，關掉時還給原本的地方
  useEffect(() => {
    returnFocusRef.current = document.activeElement as HTMLElement | null;
    cardRef.current?.focus({ preventScroll: true });
    return () => {
      const el = returnFocusRef.current;
      if (restoreFocusRef.current && el && document.contains(el)) el.focus({ preventScroll: true });
    };
  }, []);

  // 卡片開著時又點了另一個 [n]：卡片搬過去，焦點也跟過去，[ ] 才不會打進正文
  useEffect(() => {
    cardRef.current?.focus({ preventScroll: true });
  }, [pos.top, pos.left]);

  useEscape(true, onClose);

  // 點卡片外面關；點另一個 [n] 由編輯器換內容，不在這裡關
  useEffect(() => {
    const onDown = (e: MouseEvent) => {
      const t = e.target as HTMLElement;
      if (cardRef.current?.contains(t)) return;
      if (t.closest?.(".footnote-ref, [data-cite-trigger]")) return;
      restoreFocusRef.current = false;
      onClose();
    };
    window.addEventListener("mousedown", onDown);
    return () => window.removeEventListener("mousedown", onDown);
  }, [onClose]);

  const noteId = item?.noteId || "";
  const { data: note } = useQuery({
    queryKey: ["cite-note", noteId],
    queryFn: () => api.notes.get(noteId),
    enabled: !!noteId,
    staleTime: 5 * 60_000,
    retry: false,
  });

  if (!item) return null;

  const prev = () => onIndex((index - 1 + total) % total);
  const next = () => onIndex((index + 1) % total);

  const onKey = (e: React.KeyboardEvent) => {
    if (e.nativeEvent.isComposing) return;
    if (e.key === "[" || e.key === "ArrowLeft") { e.preventDefault(); prev(); }
    else if (e.key === "]" || e.key === "ArrowRight") { e.preventDefault(); next(); }
  };

  const title = item.title || note?.title || `筆記 ${item.refIndex}`;
  const excerpt = item.preview || note?.summary || (note?.processed_text ?? note?.raw_content ?? "").slice(0, 240);
  const inSub = !!noteId && path.subtopic && path.subNoteIds.has(noteId);
  const metaParts: string[] = [];
  if (inSub && path.domain) metaParts.push(`${path.domain.name} › ${path.subtopic}`);
  if (note?.created_at) metaParts.push(`種下於 ${formatAgo(note.created_at)}`);

  return (
    <div
      ref={cardRef}
      role="dialog"
      aria-label={`來源 ${item.refIndex}：${title}`}
      tabIndex={-1}
      className="popover pop-in art-cite"
      style={{ top: pos.top, left: pos.left }}
      onKeyDown={onKey}
    >
      <div className="art-cite-head">
        <span className="art-cite-title">{title}</span>
        {metaParts.length > 0 && <span className="art-cite-meta">{metaParts.join("・")}</span>}
      </div>
      {excerpt && <p className="art-cite-excerpt">{excerpt}</p>}
      <div className="art-cite-foot">
        <button type="button" className="btn-icon btn-icon-sm" aria-label="上一則來源" onClick={prev} disabled={total < 2}>
          <Icon name="chevron_left" size={14} />
        </button>
        <span className="art-cite-count" aria-live="polite">{index + 1} / {total}</span>
        <button type="button" className="btn-icon btn-icon-sm" aria-label="下一則來源" onClick={next} disabled={total < 2}>
          <Icon name="chevron_right" size={14} />
        </button>
        {total > 1 && <span className="kbd art-cite-kbd" aria-hidden="true">[ ]</span>}
        <span className="flex-1" />
        <button
          type="button"
          className="btn btn-soft btn-sm"
          disabled={!noteId}
          onClick={() => { if (!noteId) return; restoreFocusRef.current = false; onOpenNote(noteId); }}
          title={noteId ? undefined : "這則來源沒有對應的筆記"}
        >
          打開筆記
        </button>
      </div>
    </div>
  );
}
