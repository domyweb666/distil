"use client";

/**
 * Analysis diagnostic panel for /gaps and /contradictions pages.
 *
 * Shows users:
 * - A "立即分析" button to bypass the 10-minute debounce and trigger draft generation
 * - Summary counts (total clusters, ready/below-threshold/missing-embedding)
 * - Expandable per-cluster list with concept_score progress bars + blocker reasons
 * - "Why empty?" helper card when no cluster is ready to generate
 */

import { useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type ClusterInfo } from "@/lib/api";

/** insight 頁專屬：跨領域 insight 統計區塊 */
function InsightStatsPanel() {
  const [toast, setToast] = useState<string | null>(null);
  const qc = useQueryClient();

  const { data, isFetching } = useQuery({
    queryKey: ["insight-stats"],
    queryFn: () => api.drafts.insightStats(),
    refetchInterval: 30_000,
    staleTime: 15_000,
  });

  const { mutate: trigger, isPending: triggering } = useMutation({
    mutationFn: async () => {
      const [gen, analysis] = await Promise.all([
        api.drafts.generate(),
        api.drafts.generateAnalysis(),
      ]);
      return { gen, analysis };
    },
    onSuccess: ({ gen, analysis }) => {
      qc.invalidateQueries({ queryKey: ["insight-stats"] });
      qc.invalidateQueries({ queryKey: ["drafts", "insight"] });
      const pieces: string[] = [];
      if (gen.clusters_queued > 0) pieces.push(`${gen.clusters_queued} 篇文章`);
      if (analysis.queued > 0) pieces.push(`${analysis.queued} 篇抽象連結`);
      if (pieces.length > 0) {
        setToast(`已排入佇列：${pieces.join(" + ")}（每篇約 30–60 秒，下方數字會持續更新）`);
      } else {
        setToast(analysis.already_exists > 0
          ? `目前沒有新任務（${analysis.already_exists} 個已生成）`
          : "目前沒有叢集達到生成條件"
        );
      }
      setTimeout(() => setToast(null), 8000);
      // 輪詢 stats：每 5 秒 × 24 次 = 2 分鐘，讓「已生成」數字 live 遞增
      for (let i = 1; i <= 24; i++) {
        setTimeout(() => {
          qc.invalidateQueries({ queryKey: ["insight-stats"] });
          qc.invalidateQueries({ queryKey: ["drafts", "insight"] });
        }, i * 5_000);
      }
    },
    onError: (err) => {
      setToast(`失敗：${(err as Error).message}`);
      setTimeout(() => setToast(null), 5000);
    },
  });

  return (
    <div className="mx-10 mb-6">
      <div className="paper rounded-2xl overflow-hidden" style={{ background: "var(--paper)" }}>
        {/* Header */}
        <div className="flex items-center gap-3 px-5 py-3.5 hairline-b" style={{ background: "var(--canvas)" }}>
          <span className="material-symbols-outlined msf" style={{ fontSize: 16, color: "var(--accent)" }}>auto_awesome</span>
          <span className="text-[13px] font-medium" style={{ color: "var(--ink)" }}>分析診斷</span>
          {data && (
            <span className="font-mono text-[10.5px]" style={{ color: "var(--ink-4)" }}>
              {data.total_with_article} 個叢集有文章草稿 · {data.pending_insight} 個待生成跨領域連結
            </span>
          )}
          <button
            onClick={() => trigger()}
            disabled={triggering}
            className="btn btn-ink shrink-0 ml-auto"
            style={{ fontSize: 12 }}
            title="補產所有尚未生成的分析草稿：文章 → 缺漏 → 矛盾 → 跨領域抽象連結"
          >
            {triggering ? (
              <>
                <span className="material-symbols-outlined" style={{ fontSize: 14, animation: "spin 1s linear infinite" }}>progress_activity</span>
                分析中…
              </>
            ) : (
              <>
                <span className="material-symbols-outlined msf" style={{ fontSize: 14 }}>bolt</span>
                立即抽象分析
              </>
            )}
          </button>
        </div>

        {/* Stats */}
        <div className="px-5 py-4">
          {isFetching && !data ? (
            <div className="text-[12px]" style={{ color: "var(--ink-4)" }}>載入中…</div>
          ) : data ? (
            <div className="grid grid-cols-3 gap-3">
              <StatBox label="有文章草稿的叢集" value={data.total_with_article} color="var(--ink)" />
              <StatBox label="可生成跨領域連結" value={data.pending_insight} color="var(--accent)" />
              <StatBox label="已生成跨領域連結" value={data.cross_domain_insight} color="var(--ink-3)" />
            </div>
          ) : null}
          {data && data.pending_insight === 0 && data.cross_domain_insight > 0 && (
            <p className="text-[11.5px] mt-3" style={{ color: "var(--ink-3)" }}>
              · 所有叢集已生成跨領域抽象連結，點按鈕可重新觸發補漏
            </p>
          )}
          {data && data.total_with_article === 0 && (
            <div className="rounded-xl px-4 py-3 mt-3" style={{ background: "var(--warn-soft)", color: "var(--warn)" }}>
              <div className="text-[12.5px] font-medium mb-1">為什麼還沒有抽象連結？</div>
              <ul className="text-[11.5px] space-y-1" style={{ color: "var(--ink-2)" }}>
                <li>· 尚無叢集達到文章草稿門檻——先到 <Link href="/notes" className="underline">筆記</Link> 累積更多同主題內容</li>
              </ul>
            </div>
          )}
        </div>
      </div>

      {/* Toast */}
      {toast && (
        <div
          className="mt-3 paper rounded-xl px-4 py-2.5 text-[12.5px] flex items-center gap-2"
          style={{ color: "var(--ink-2)" }}
        >
          <span className="material-symbols-outlined msf" style={{ fontSize: 15, color: "var(--accent)" }}>info</span>
          {toast}
        </div>
      )}

      <style jsx>{`
        @keyframes spin { from { transform: rotate(0deg); } to { transform: rotate(360deg); } }
      `}</style>
    </div>
  );
}

interface Props {
  /** Copy-only distinction between gap vs contradiction vs insight framing */
  scope: "gap" | "contradiction" | "insight";
}

const LABEL = {
  gap: { noun: "缺漏", verb: "缺漏分析" },
  contradiction: { noun: "矛盾", verb: "矛盾分析" },
  insight: { noun: "抽象連結", verb: "抽象連結分析" },
} as const;

function blockerCopy(b: string): { label: string; color: string; bg: string } {
  switch (b) {
    case "ready":
      return { label: "可生成", color: "var(--accent)", bg: "var(--accent-soft)" };
    case "not_enough_notes":
      return { label: "筆記不足", color: "var(--warn)", bg: "var(--warn-soft)" };
    case "below_score":
      return { label: "分數未達", color: "var(--warn)", bg: "var(--warn-soft)" };
    case "in_debounce":
      return { label: "冷靜期", color: "var(--gap)", bg: "var(--gap-soft)" };
    case "has_draft":
      return { label: "已生成", color: "var(--ink-3)", bg: "var(--canvas-dim)" };
    case "in_progress":
      return { label: "生成中", color: "oklch(0.55 0.14 250)", bg: "oklch(0.95 0.03 250)" };
    default:
      return { label: b, color: "var(--ink-3)", bg: "var(--canvas-dim)" };
  }
}

function ClusterRow({ c, threshold }: { c: ClusterInfo; threshold: number }) {
  const blk = blockerCopy(c.blocker_reason);
  const pct = Math.round(c.threshold_progress * 100);
  return (
    <div
      className="flex items-center gap-3 px-4 py-2.5 rounded-lg"
      style={{ background: "var(--canvas)" }}
    >
      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-2 mb-1">
          <span className="text-[13px] font-medium truncate" style={{ color: "var(--ink)" }}>
            {c.label}
          </span>
          <span className="font-mono text-[10.5px] shrink-0" style={{ color: "var(--ink-4)" }}>
            {c.note_count} 則
          </span>
        </div>
        {/* Progress bar */}
        <div className="flex items-center gap-2">
          <div
            className="flex-1 rounded-full"
            style={{ height: 4, background: "var(--canvas-dim)" }}
          >
            <div
              className="h-full rounded-full transition-all"
              style={{
                width: `${pct}%`,
                background: c.threshold_progress >= 1 ? "var(--accent)" : "var(--warn)",
              }}
            />
          </div>
          <span
            className="font-mono text-[10px] shrink-0 w-[72px] text-right"
            style={{ color: "var(--ink-4)" }}
          >
            {c.concept_score.toFixed(1)} / {threshold.toFixed(0)}
          </span>
        </div>
      </div>
      <span
        className="chip shrink-0 text-[10.5px]"
        style={{ background: blk.bg, color: blk.color, border: "none" }}
      >
        {blk.label}
      </span>
    </div>
  );
}

export function AnalysisDiagnostic({ scope }: Props) {
  const [expanded, setExpanded] = useState(true);
  const [showDetail, setShowDetail] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  const qc = useQueryClient();

  const { data: stats, isFetching } = useQuery({
    queryKey: ["clusters-stats"],
    queryFn: () => api.clusters.stats(),
    // 診斷面板不需 10 秒即時性；clusters/stats 是全表端點(約 4000 舊叢集、~1.4MB)，
    // 10 秒輪詢等於頁面開著時後端持續重建+傳整包。放寬到 60 秒(2026-07-11)。
    refetchInterval: 60_000,
    staleTime: 30_000,
    enabled: scope !== "insight",
  });

  const { mutate: triggerAnalysis, isPending: triggering } = useMutation({
    mutationFn: async () => {
      // 同時觸發兩條路徑：
      //   (1) /drafts/generate：讓新達標的 growing 叢集排入「文章草稿」
      //   (2) /drafts/generate-analysis：讓已有文章草稿的叢集補 gap/contradiction/insight
      // article 完成後會自動 chain 分析（backend fix），這裡 generateAnalysis 處理的是
      // 先前已有 article draft 但尚未補齊分析的歷史叢集。
      const [gen, analysis] = await Promise.all([
        api.drafts.generate(),
        api.drafts.generateAnalysis(),
      ]);
      return { gen, analysis };
    },
    onSuccess: ({ gen, analysis }) => {
      qc.invalidateQueries({ queryKey: ["clusters-stats"] });
      qc.invalidateQueries({ queryKey: ["drafts", scope] });
      qc.invalidateQueries({ queryKey: ["drafts", "gap"] });
      qc.invalidateQueries({ queryKey: ["drafts", "contradiction"] });
      qc.invalidateQueries({ queryKey: ["drafts", "insight"] });

      const pieces: string[] = [];
      if (gen.clusters_queued > 0) pieces.push(`${gen.clusters_queued} 篇文章`);
      if (analysis.queued > 0) pieces.push(`${analysis.queued} 篇分析`);

      if (pieces.length > 0) {
        setToast(`已排入佇列：${pieces.join(" + ")}（每篇約 30–60 秒，請稍等幾分鐘後重新整理）`);
      } else {
        const why: string[] = [];
        if (gen.clusters_below_threshold > 0) why.push(`${gen.clusters_below_threshold} 個未達門檻`);
        if (gen.clusters_in_debounce > 0) why.push(`${gen.clusters_in_debounce} 個仍在冷靜期`);
        if (analysis.already_exists > 0) why.push(`${analysis.already_exists} 個分析已存在`);
        setToast(why.length > 0
          ? `目前沒有新任務（${why.join("、")}）`
          : "目前沒有任何叢集達到生成條件"
        );
      }
      setTimeout(() => setToast(null), 7000);
    },
    onError: (err) => {
      setToast(`分析失敗：${(err as Error).message}`);
      setTimeout(() => setToast(null), 5000);
    },
  });

  const { noun, verb } = LABEL[scope];

  // insight 頁用獨立元件，有更精準的跨領域統計（自帶 mutation + toast）
  if (scope === "insight") {
    return <InsightStatsPanel />;
  }

  return (
    <div className="mx-10 mb-6">
      <div
        className="paper rounded-2xl overflow-hidden"
        style={{ background: "var(--paper)" }}
      >
        {/* Header */}
        <div
          className="flex items-center gap-3 px-5 py-3.5 hairline-b"
          style={{ background: "var(--canvas)" }}
        >
          <button
            onClick={() => setExpanded((v) => !v)}
            className="flex items-center gap-2 flex-1 text-left"
            aria-label={expanded ? "收起診斷面板" : "展開診斷面板"}
          >
            <span className="material-symbols-outlined msf" style={{ fontSize: 16, color: "var(--accent)" }}>
              auto_awesome
            </span>
            <span className="text-[13px] font-medium" style={{ color: "var(--ink)" }}>
              分析診斷
            </span>
            {stats && (
              <span className="font-mono text-[10.5px]" style={{ color: "var(--ink-4)" }}>
                {stats.total_clusters} 個叢集 · {stats.ready_to_generate} 個可生成
              </span>
            )}
            <span className="material-symbols-outlined ml-auto" style={{ fontSize: 16, color: "var(--ink-4)" }}>
              {expanded ? "expand_less" : "expand_more"}
            </span>
          </button>
          <button
            onClick={() => triggerAnalysis()}
            disabled={triggering}
            className="btn btn-ink shrink-0"
            style={{ fontSize: 12 }}
          >
            {triggering ? (
              <>
                <span className="material-symbols-outlined" style={{ fontSize: 14, animation: "spin 1s linear infinite" }}>progress_activity</span>
                分析中…
              </>
            ) : (
              <>
                <span className="material-symbols-outlined msf" style={{ fontSize: 14 }}>bolt</span>
                立即{verb}
              </>
            )}
          </button>
        </div>

        {/* Body */}
        {expanded && (
          <div className="px-5 py-4">
            {isFetching && !stats ? (
              <div className="text-[12px]" style={{ color: "var(--ink-4)" }}>載入診斷資料中…</div>
            ) : !stats ? (
              <div className="text-[12px]" style={{ color: "var(--ink-4)" }}>無法取得叢集資料</div>
            ) : (
              <>
                {/* Stats row */}
                <div className="grid grid-cols-4 gap-3 mb-4">
                  <StatBox label="叢集總數" value={stats.total_clusters} color="var(--ink)" />
                  <StatBox label="可生成" value={stats.ready_to_generate} color="var(--accent)" />
                  <StatBox label="未達門檻" value={stats.below_threshold} color="var(--warn)" />
                  <StatBox
                    label="無 embedding"
                    value={stats.notes_without_embedding}
                    color={stats.notes_without_embedding > 0 ? "oklch(0.55 0.18 25)" : "var(--ink-4)"}
                  />
                </div>

                {/* Threshold hint */}
                <p className="font-mono text-[10.5px] mb-3" style={{ color: "var(--ink-4)" }}>
                  門檻：概念分 ≥ {stats.article_threshold.toFixed(0)} · 最少 {stats.min_notes_per_cluster} 則筆記 · 冷靜期 {stats.draft_debounce_minutes} 分鐘
                </p>

                {/* Why empty helper */}
                {stats.ready_to_generate === 0 && stats.total_clusters > 0 && (
                  <div
                    className="rounded-xl px-4 py-3 mb-3"
                    style={{ background: "var(--warn-soft)", color: "var(--warn)" }}
                  >
                    <div className="text-[12.5px] font-medium mb-1.5">為什麼還沒有{noun}？</div>
                    <ul className="text-[11.5px] space-y-1" style={{ color: "var(--ink-2)" }}>
                      {stats.below_threshold > 0 && (
                        <li>· {stats.below_threshold} 個叢集的概念分或筆記數還不夠，再加幾則同主題筆記</li>
                      )}
                      {stats.notes_without_embedding > 0 && (
                        <li>· 有 {stats.notes_without_embedding} 則筆記還沒產生 embedding，請到 <Link href="/settings" className="underline">設定</Link> 檢查 OpenAI API key</li>
                      )}
                      <li>· 同主題筆記彼此語意距離太遠（相似度 &lt; 0.65）不會形成叢集</li>
                    </ul>
                  </div>
                )}

                {stats.total_clusters === 0 && (
                  <div
                    className="rounded-xl px-4 py-3"
                    style={{ background: "var(--canvas-dim)", color: "var(--ink-3)" }}
                  >
                    <div className="text-[12.5px] font-medium mb-1" style={{ color: "var(--ink-2)" }}>尚無叢集</div>
                    <p className="text-[11.5px]">
                      叢集會在 Stage 2（embedding + 連結偵測）完成後自動形成。請先到 <Link href="/notes" className="underline">筆記</Link> 新增更多同主題內容，或到 <Link href="/settings" className="underline">設定</Link> 確認 API key 正確。
                    </p>
                  </div>
                )}

                {/* Cluster detail list */}
                {stats.clusters.length > 0 && (
                  <>
                    <button
                      onClick={() => setShowDetail((v) => !v)}
                      className="flex items-center gap-1.5 text-[11.5px] transition-colors"
                      style={{ color: "var(--ink-3)" }}
                    >
                      <span className="material-symbols-outlined" style={{ fontSize: 14 }}>
                        {showDetail ? "expand_less" : "expand_more"}
                      </span>
                      {showDetail ? "收起詳細列表" : `查看叢集詳細（${stats.clusters.length}）`}
                    </button>
                    {showDetail && (
                      <div className="mt-3 space-y-1.5">
                        {stats.clusters.map((c) => (
                          <ClusterRow key={c.id} c={c} threshold={stats.article_threshold} />
                        ))}
                      </div>
                    )}
                  </>
                )}
              </>
            )}
          </div>
        )}
      </div>

      {/* Inline toast */}
      {toast && (
        <div
          className="mt-3 paper rounded-xl px-4 py-2.5 text-[12.5px] flex items-center gap-2"
          style={{ color: "var(--ink-2)" }}
        >
          <span className="material-symbols-outlined msf" style={{ fontSize: 15, color: "var(--accent)" }}>info</span>
          {toast}
        </div>
      )}

      <style jsx>{`
        @keyframes spin {
          from { transform: rotate(0deg); }
          to { transform: rotate(360deg); }
        }
      `}</style>
    </div>
  );
}

function StatBox({ label, value, color }: { label: string; value: number; color: string }) {
  return (
    <div
      className="rounded-xl px-3 py-2.5"
      style={{ background: "var(--canvas)", border: "1px solid var(--line-2)" }}
    >
      <div className="font-mono text-[9.5px] uppercase tracking-[0.15em]" style={{ color: "var(--ink-4)" }}>
        {label}
      </div>
      <div className="font-bold text-[22px] leading-tight mt-0.5" style={{ color }}>
        {value.toLocaleString()}
      </div>
    </div>
  );
}
