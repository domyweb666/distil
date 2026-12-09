"use client";

import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, type Draft, type DraftDomains } from "@/lib/api";

/** 文章的「領域 › 子題」路徑。拿不到就是 null，畫面上整段省略。 */
export type DraftPath = {
  /** idx 是當前地圖的領域編號；null = 只知道名字、對不到當前地圖（不能拿來篩清單） */
  domain: { idx: number | null; name: string } | null;
  subtopic: string | null;
  /** 子題裡的筆記 id（引用卡用來判斷某則來源是不是同一個子題） */
  subNoteIds: Set<string>;
};

const EMPTY: DraftPath = { domain: null, subtopic: null, subNoteIds: new Set() };

function readPair(meta: Draft["meta"]): [number, number] | null {
  const p = meta?.pair;
  if (!Array.isArray(p) || p.length !== 2) return null;
  const [d, s] = p;
  return typeof d === "number" && typeof s === "number" ? [d, s] : null;
}

function readNoteIds(meta: Draft["meta"]): string[] {
  const ids = meta?.note_ids;
  return Array.isArray(ids) ? ids.filter((x): x is string => typeof x === "string") : [];
}

/**
 * meta.pair 存的是生成當下的領域／子題編號，Leiden 重建後會洗牌。
 * 所以拿編號去問子題，再用 meta.note_ids 對答案：一半以上的來源筆記還在這個子題裡，才當真。
 * 對不上就只顯示領域（草稿領域歸戶表算的，不吃編號），再拿不到就整段省略。
 */
export function useDraftPath(draft: Draft | null | undefined, domains: DraftDomains | undefined): DraftPath {
  const pair = draft ? readPair(draft.meta) : null;
  const pd = pair?.[0];
  const ps = pair?.[1];
  const noteIds = useMemo(() => (draft ? readNoteIds(draft.meta) : []), [draft]);

  const { data: sub } = useQuery({
    queryKey: ["draft-path-subtopic", pd, ps],
    queryFn: () => api.leiden.subtopic(pd!, undefined, ps!),
    enabled: pd !== undefined && ps !== undefined && noteIds.length > 0,
    staleTime: 5 * 60_000,
    retry: false,
  });

  return useMemo(() => {
    if (!draft) return EMPTY;

    if (pd !== undefined && sub?.found && noteIds.length > 0) {
      const subIds = new Set(sub.notes.map((n) => n.id));
      const hit = noteIds.filter((id) => subIds.has(id)).length;
      if (hit / noteIds.length >= 0.5) {
        return { domain: sub.domain, subtopic: sub.name || null, subNoteIds: subIds };
      }
    }

    // 領域綜述的 meta 記著生成當下的領域編號與名字。編號一樣會被 Leiden 重建洗牌，
    // 所以拿當前地圖對：編號＋名字都對得上最好，其次只認名字
    const metaName = draft.meta?.domain_name;
    const metaIdx = draft.meta?.domain_idx;
    const isCompilation = draft.draft_type === "compilation" && typeof metaName === "string" && metaName.trim() !== "";
    if (isCompilation) {
      const list = domains?.domains ?? [];
      const cur =
        list.find((d) => d.idx === metaIdx && d.name === metaName) ??
        list.find((d) => d.name === metaName);
      if (cur) return { domain: { idx: cur.idx, name: cur.name }, subtopic: null, subNoteIds: new Set() };
    }

    // 其他：草稿領域歸戶表。跨好幾個領域的不挑，免得挑錯
    const idxs = domains?.assignments[draft.id];
    if (idxs && idxs.length === 1) {
      const d = domains?.domains.find((x) => x.idx === idxs[0]);
      if (d) return { domain: { idx: d.idx, name: d.name }, subtopic: null, subNoteIds: new Set() };
    }

    // 綜述對不到當前地圖：照樣顯示存著的名字，但不給點（舊編號會篩到別的領域）
    if (isCompilation) {
      return { domain: { idx: null, name: metaName as string }, subtopic: null, subNoteIds: new Set() };
    }
    return EMPTY;
  }, [draft, pd, sub, noteIds, domains]);
}

/** 導言：草稿有存一句話的摘要才用（主題寫作存的是切角論點）。沒有就省略。 */
export function draftLead(draft: Draft | null | undefined): string | null {
  const m = draft?.meta;
  if (!m) return null;
  for (const k of ["summary", "lead", "angle_thesis"] as const) {
    const v = m[k];
    if (typeof v === "string" && v.trim()) return v.trim();
  }
  return null;
}
