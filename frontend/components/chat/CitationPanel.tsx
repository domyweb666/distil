"use client";

import { useEffect, useRef } from "react";
import { useEscape } from "@/lib/escapeStack";
import { Icon } from "@/components/ui/Icon";
import { useCitedNote } from "./CitePopover";
import { noteLabel, type RefNote } from "./citations";

function CitationRow({
  note,
  idx,
  loading,
  onOpen,
}: {
  note: RefNote;
  idx: number;
  loading: boolean;
  onOpen: (id: string) => void;
}) {
  const { data } = useCitedNote(note.id || null);
  const summary = data?.summary?.trim() || "";
  return (
    <button
      type="button"
      className="chat-src"
      onClick={() => onOpen(note.id)}
      disabled={!note.id || loading}
    >
      <span className="chat-src-title">{data?.title || noteLabel(note, idx)}</span>
      {summary && <span className="chat-src-body">{summary}</span>}
      {loading && <span className="chat-src-meta">打開中⋯</span>}
    </button>
  );
}

/** 右側面板：一則回答引用的全部筆記。點一則開筆記詳情，Esc 或叉叉關掉 */
export function CitationPanel({
  notes,
  loadingNoteId,
  onOpenNote,
  onClose,
}: {
  notes: RefNote[];
  loadingNoteId: string | null;
  onOpenNote: (id: string) => void;
  onClose: () => void;
}) {
  useEscape(true, onClose);
  const closeRef = useRef<HTMLButtonElement>(null);
  useEffect(() => { closeRef.current?.focus(); }, [notes]);

  return (
    <aside className="chat-cite-panel" aria-label="引用的筆記">
      <div className="chat-cite-panel-head">
        <span className="chat-cite-panel-title">
          引用的筆記<span className="tabular-nums">・{notes.length}</span>
        </span>
        <button ref={closeRef} type="button" onClick={onClose} className="btn-icon btn-icon-sm" aria-label="關閉">
          <Icon name="close" style={{ fontSize: 16 }} />
        </button>
      </div>
      <div className="chat-cite-panel-list">
        {notes.map((n, i) => (
          <CitationRow
            key={n.id || i}
            note={n}
            idx={i + 1}
            loading={loadingNoteId === n.id}
            onOpen={onOpenNote}
          />
        ))}
      </div>
    </aside>
  );
}
