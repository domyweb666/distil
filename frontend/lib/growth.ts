/**
 * 子題的成長階段：把「還沒寫進文章的筆記數」對到種下→長出→收成的說法。
 * 門檻跟生成器同一把尺（leiden_draft.py 的 _pair_pending：未入文 ≥ min_notes 才寫）。
 */
export type Stage = "seed" | "sprout" | "breaking" | "ripe";

export const STAGE_LABEL: Record<Stage, string> = {
  seed: "埋土",
  sprout: "冒芽",
  breaking: "破土",
  ripe: "可收成",
};

/** 1～2 則埋土、3～5 冒芽、6～門檻前一則破土、到門檻可收成（門檻不是 8 時照比例切） */
export function stageOf(uncovered: number, minNotes: number): Stage {
  if (uncovered >= minNotes) return "ripe";
  const r = uncovered / minNotes;
  if (r >= 0.75) return "breaking";
  if (r >= 0.375) return "sprout";
  return "seed";
}

/** 長出頁的子題網址參數：領域編號＋子題名（子題沒有穩定 id，重建後編號會洗牌） */
export function subtopicHref(domainIdx: number, name: string): string {
  return `/map?d=${domainIdx}&s=${encodeURIComponent(name)}`;
}
