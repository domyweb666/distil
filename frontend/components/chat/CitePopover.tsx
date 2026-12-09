"use client";

import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";

export type CiteAnchor = { id: string; title: string; rect: DOMRect };

const WIDTH = 320;
const EDGE = 8;

/** 筆記摘要（膠囊滑過、引用面板共用同一份快取） */
export function useCitedNote(id: string | null) {
  return useQuery({
    queryKey: ["chat-cite-note", id],
    queryFn: () => api.notes.get(id!),
    enabled: !!id,
    staleTime: 5 * 60_000,
  });
}

/** 滑過或聚焦引用膠囊時，在膠囊下方顯示標題與摘要。只顯示，不能點 */
export function CitePopover({ anchor }: { anchor: CiteAnchor | null }) {
  const { data, isLoading } = useCitedNote(anchor?.id ?? null);
  if (!anchor) return null;

  const left = Math.max(EDGE, Math.min(anchor.rect.left, window.innerWidth - WIDTH - EDGE));
  const below = anchor.rect.bottom + 6;
  const flip = below + 140 > window.innerHeight;
  const style = flip
    ? { left, bottom: window.innerHeight - anchor.rect.top + 6, width: WIDTH }
    : { left, top: below, width: WIDTH };

  const summary = data?.summary?.trim() || data?.processed_text?.trim().slice(0, 140) || "";

  return (
    <div role="tooltip" className="chat-cite-pop popover" style={style}>
      <span className="chat-cite-pop-title">{data?.title || anchor.title}</span>
      {isLoading ? (
        <span className="chat-cite-pop-body">讀取中⋯</span>
      ) : summary ? (
        <span className="chat-cite-pop-body">{summary}</span>
      ) : (
        <span className="chat-cite-pop-body">這則還沒有摘要</span>
      )}
      <span className="chat-cite-pop-hint">點一下打開筆記</span>
    </div>
  );
}
