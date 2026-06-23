"use client";

import { useState, useEffect, useRef, useMemo } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api, type ClusterInfo, type ClusterNoteItem, type SuperCluster, type LearningPath } from "@/lib/api";
import { formatAgo } from "@/lib/time";

// ─── helpers ──────────────────────────────────────────────────────────────────

function blockerLabel(reason: string): { label: string; color: string } {
  switch (reason) {
    case "ready":            return { label: "可生成草稿", color: "var(--accent)" };
    case "drafted":          return { label: "草稿完成",   color: "var(--ink-3)" };
    case "has_draft":        return { label: "草稿暫存",   color: "var(--ink-3)" };
    case "in_progress":      return { label: "生成中",     color: "oklch(0.55 0.14 250)" };
    case "in_debounce":      return { label: "冷卻中",     color: "#c58a2e" };
    case "below_score":      return { label: "分數不足",   color: "#c58a2e" };
    case "not_enough_notes": return { label: "筆記太少",   color: "var(--ink-4)" };
    default:                 return { label: reason,       color: "var(--ink-4)" };
  }
}

function ProgressBar({ value }: { value: number }) {
  const pct = Math.min(1, value) * 100;
  return (
    <div className="relative w-full rounded-full overflow-hidden" style={{ height: 4, background: "var(--canvas-dim)" }}>
      <div
        className="absolute left-0 top-0 h-full rounded-full transition-all"
        style={{
          width: `${pct}%`,
          background: pct >= 100 ? "var(--accent)" : "var(--ink-3)",
        }}
      />
    </div>
  );
}

// ─── ClusterNoteRow ────────────────────────────────────────────────────────────

function ClusterNoteRow({
  note,
  clusterId,
  onRemoved,
}: {
  note: ClusterNoteItem;
  clusterId: string;
  onRemoved: (noteId: string) => void;
}) {
  const qc = useQueryClient();
  const [confirming, setConfirming] = useState(false);

  const { mutate: remove, isPending } = useMutation({
    mutationFn: () => api.clusters.removeNote(clusterId, note.id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["cluster-notes", clusterId] });
      qc.invalidateQueries({ queryKey: ["cluster-stats"] });
      onRemoved(note.id);
    },
  });

  return (
    <div
      className="flex items-start gap-3 px-4 py-3 rounded-xl transition-colors"
      style={{ background: "var(--canvas-dim)" }}
    >
      <div className="flex-1 min-w-0">
        <p className="font-serif text-[13px] leading-snug truncate">
          {note.title ?? "(未命名筆記)"}
        </p>
        {note.summary && (
          <p className="font-mono text-[11px] mt-0.5 line-clamp-2" style={{ color: "var(--ink-3)" }}>
            {note.summary}
          </p>
        )}
        <div className="flex items-center gap-2 mt-1.5">
          <span className="chip text-[10px]">{note.source_type}</span>
          <span className="font-mono text-[10px]" style={{ color: "var(--ink-4)" }}>
            {formatAgo(note.updated_at)}
          </span>
          <span className="font-mono text-[10px]" style={{ color: "var(--ink-4)" }}>
            {note.word_count} 字
          </span>
        </div>
      </div>

      {confirming ? (
        <div className="flex items-center gap-1 shrink-0">
          <button
            onClick={() => remove()}
            disabled={isPending}
            className="btn text-[11px] px-2 py-1 rounded-lg"
            style={{ background: "#b5443a", color: "#fff" }}
          >
            {isPending ? "移除中…" : "確認移除"}
          </button>
          <button
            onClick={() => setConfirming(false)}
            className="btn btn-ghost text-[11px] px-2 py-1"
          >
            取消
          </button>
        </div>
      ) : (
        <button
          onClick={() => setConfirming(true)}
          title="從叢集移除"
          className="shrink-0 w-7 h-7 rounded-lg flex items-center justify-center hover:bg-black/5 transition-colors"
          style={{ color: "var(--ink-4)" }}
        >
          <span className="material-symbols-outlined" style={{ fontSize: 16 }}>remove_circle_outline</span>
        </button>
      )}
    </div>
  );
}

// ─── DomainChip ────────────────────────────────────────────────────────────────

function DomainChip({
  label,
  active,
  onClick,
}: {
  label: string;
  active: boolean;
  onClick: () => void;
}) {
  return (
    <button
      onClick={onClick}
      className="rounded-full px-2.5 py-1 text-[10.5px] transition-colors"
      style={{
        background: active ? "var(--ink)" : "var(--canvas-dim)",
        color: active ? "var(--paper)" : "var(--ink-2)",
        border: active ? "1px solid var(--ink)" : "1px solid var(--line-2)",
      }}
    >
      {label}
    </button>
  );
}

// ─── ClusterRow (緊湊列表行，取代舊 ClusterCard) ──────────────────────────────

function ClusterRow({
  cluster,
  active,
  onClick,
}: {
  cluster: ClusterInfo;
  active: boolean;
  onClick: () => void;
}) {
  const { label: bLabel, color: bColor } = blockerLabel(cluster.blocker_reason);
  const pct = Math.round(cluster.threshold_progress * 100);

  return (
    <button
      onClick={onClick}
      className="w-full text-left px-3 py-2 rounded-lg transition-all group"
      style={{
        background: active ? "var(--canvas-dim)" : "transparent",
        outline: active ? "1.5px solid var(--accent)" : "1.5px solid transparent",
        outlineOffset: -1.5,
      }}
    >
      {/* 第一行：名稱 + 狀態 */}
      <div className="flex items-center gap-1.5 min-w-0">
        <p
          className="font-serif text-[13px] leading-snug truncate flex-1 text-left"
          style={{ color: active ? "var(--ink)" : "var(--ink-2)" }}
        >
          {cluster.label}
        </p>
        <span
          className="font-mono text-[9.5px] shrink-0"
          style={{ color: bColor }}
        >
          {bLabel}
        </span>
      </div>
      {/* 第二行：進度條 + 筆記數 + 百分比 */}
      <div className="flex items-center gap-2 mt-1">
        <div className="flex-1">
          <ProgressBar value={cluster.threshold_progress} />
        </div>
        <span className="font-mono text-[9.5px] shrink-0" style={{ color: "var(--ink-4)" }}>
          {cluster.note_count}則 · {pct}%
        </span>
      </div>
    </button>
  );
}

// ─── LearningPathPanel ────────────────────────────────────────────────────────

function LearningPathPanel({ superclusterId, scName }: { superclusterId: string; scName: string | null }) {
  const qc = useQueryClient();
  const [lpToast, setLpToast] = useState<string | null>(null);

  const { data: lp, isLoading, error } = useQuery({
    queryKey: ["learning-path", superclusterId],
    queryFn: () => api.superclusters.getLearningPath(superclusterId),
    retry: false,
    staleTime: 120_000,
  });

  const { mutate: generate, isPending: generating } = useMutation({
    mutationFn: () => api.superclusters.generateLearningPath(superclusterId),
    onSuccess: () => {
      setLpToast("已排入學習路徑生成任務，約需 10 秒，請稍候…");
      setTimeout(() => {
        qc.invalidateQueries({ queryKey: ["learning-path", superclusterId] });
        setLpToast(null);
      }, 10_000);
    },
    onError: (err: Error) => {
      // Backend returns 404 if supercluster not found; other errors might be "not enough drafts"
      if (err.message?.includes("404") || err.message?.includes("not enough")) {
        setLpToast("此領域底下的文章草稿不足（需要 ≥ 2 篇），等 AI 生成更多文章後再試");
      } else {
        setLpToast(`生成失敗：${err.message}`);
      }
      setTimeout(() => setLpToast(null), 8_000);
    },
  });

  const { mutate: analyzePrereq, isPending: analyzingPrereq } = useMutation({
    mutationFn: () => api.superclusters.analyzePrerequisites(superclusterId),
    onError: () => {
      setLpToast("前置知識分析失敗，請確認此領域有足夠的文章草稿");
      setTimeout(() => setLpToast(null), 6_000);
    },
  });

  return (
    <div className="flex flex-col gap-4 py-6 px-6" style={{ maxWidth: 520 }}>
      <div className="flex items-center justify-between">
        <div>
          <h2 className="font-serif text-[17px] font-semibold">
            {scName ?? "（未命名領域）"}
          </h2>
          <p className="font-mono text-[11px] mt-0.5" style={{ color: "var(--ink-4)" }}>
            領域學習路徑
          </p>
        </div>
        <div className="flex gap-2">
          <button
            onClick={() => generate()}
            disabled={generating}
            className="btn btn-ghost text-[11px] px-2.5 py-1 rounded-lg"
            style={{ color: "var(--accent)", border: "1px solid var(--line-2)" }}
          >
            <span className="material-symbols-outlined" style={{ fontSize: 13 }}>
              {generating ? "hourglass_top" : "auto_awesome"}
            </span>
            {generating ? "生成中…" : lp ? "重新生成" : "生成學習路徑"}
          </button>
        </div>
      </div>

      {isLoading && (
        <div className="space-y-3">
          {[1, 2, 3].map((i) => (
            <div key={i} className="shimmer rounded-xl" style={{ height: 72 }} />
          ))}
        </div>
      )}

      {!isLoading && !lp && !generating && (
        <div className="rounded-xl px-5 py-8 text-center" style={{ background: "var(--canvas-dim)" }}>
          <span className="material-symbols-outlined mb-2 block" style={{ fontSize: 28, color: "var(--ink-4)" }}>
            school
          </span>
          <p className="font-mono text-[12px]" style={{ color: "var(--ink-4)" }}>
            尚未生成學習路徑<br />點擊右上角按鈕讓 AI 排定閱讀順序
          </p>
        </div>
      )}

      {generating && !lp && (
        <div className="rounded-xl px-5 py-8 text-center" style={{ background: "var(--canvas-dim)" }}>
          <p className="font-mono text-[12px]" style={{ color: "var(--ink-4)" }}>
            AI 正在分析此領域的文章順序，約需 10 秒…
          </p>
        </div>
      )}

      {/* Toast feedback */}
      {lpToast && (
        <div
          className="rounded-xl px-4 py-2.5 text-[11.5px] leading-snug flex items-start gap-2"
          style={{ background: "var(--canvas-dim)", color: "var(--ink-2)" }}
        >
          <span className="material-symbols-outlined msf shrink-0" style={{ fontSize: 14, color: "var(--accent)", marginTop: 1 }}>info</span>
          {lpToast}
        </div>
      )}

      {lp && (
        <div className="space-y-3">
          {lp.steps.map((step, i) => (
            <a
              key={step.draft_id}
              href={`/drafts#${step.draft_id}`}
              className="block rounded-xl px-4 py-3.5 hover-lift transition-colors"
              style={{ background: "var(--canvas-dim)", border: "1px solid var(--line-2)", textDecoration: "none" }}
            >
              <div className="flex items-start gap-3">
                <div
                  className="shrink-0 w-6 h-6 rounded-full flex items-center justify-center font-mono text-[11px] font-bold"
                  style={{ background: "var(--ink)", color: "var(--paper)" }}
                >
                  {i + 1}
                </div>
                <div className="flex-1 min-w-0">
                  <p className="font-serif font-medium text-[13.5px] leading-snug mb-1 flex items-center gap-1.5">
                    <span className="flex-1 min-w-0">{step.title ?? "(無標題)"}</span>
                    <span className="material-symbols-outlined msf shrink-0" style={{ fontSize: 13, color: "var(--ink-4)" }}>
                      arrow_outward
                    </span>
                  </p>
                  {step.explanation && (
                    <p className="font-mono text-[11px] leading-relaxed" style={{ color: "var(--ink-3)" }}>
                      {step.explanation}
                    </p>
                  )}
                </div>
              </div>
            </a>
          ))}
          <p className="font-mono text-[10px] text-right" style={{ color: "var(--ink-4)" }}>
            生成於 {formatAgo(lp.generated_at)}
          </p>
        </div>
      )}
    </div>
  );
}

// ─── GapsPanel（缺口聚合：撈現有 gap/contradiction 草稿）────────────────────────

function GapsPanel({ superclusterId, scName }: { superclusterId: string; scName: string | null }) {
  const { data, isLoading } = useQuery({
    queryKey: ["sc-gaps", superclusterId],
    queryFn: () => api.superclusters.gaps(superclusterId),
    staleTime: 60_000,
  });

  return (
    <div className="flex flex-col gap-4 py-6 px-6" style={{ maxWidth: 560 }}>
      <div>
        <h2 className="font-serif text-[17px] font-semibold">{scName ?? "（未命名領域）"}</h2>
        <p className="font-mono text-[11px] mt-0.5" style={{ color: "var(--ink-4)" }}>
          缺口分析 · 此領域底下叢集已產出的「缺漏」與「矛盾」
        </p>
      </div>

      {isLoading && (
        <div className="space-y-3">
          {[1, 2, 3].map((i) => <div key={i} className="shimmer rounded-xl" style={{ height: 64 }} />)}
        </div>
      )}

      {!isLoading && data && (
        <>
          <div className="flex items-center gap-2">
            <span className="chip text-[10px]" style={{ color: "#c58a2e" }}>缺漏 {data.gap_count}</span>
            <span className="chip text-[10px]" style={{ color: "oklch(0.55 0.14 250)" }}>矛盾 {data.contradiction_count}</span>
          </div>

          {data.items.length === 0 ? (
            <div className="rounded-xl px-5 py-8 text-center" style={{ background: "var(--canvas-dim)" }}>
              <span className="material-symbols-outlined mb-2 block" style={{ fontSize: 28, color: "var(--ink-4)" }}>search_insights</span>
              <p className="font-mono text-[12px]" style={{ color: "var(--ink-4)" }}>
                這個領域還沒有缺漏／矛盾分析<br />等叢集成熟產出草稿後會自動出現
              </p>
            </div>
          ) : (
            <div className="space-y-2.5">
              {data.items.map((it) => (
                <a
                  key={it.draft_id}
                  href={`/drafts#${it.draft_id}`}
                  className="block rounded-xl px-4 py-3.5 hover-lift transition-colors"
                  style={{ background: "var(--canvas-dim)", border: "1px solid var(--line-2)", textDecoration: "none" }}
                >
                  <div className="flex items-center gap-2 mb-1.5">
                    <span
                      className="chip text-[9.5px]"
                      style={{ color: it.draft_type === "gap" ? "#c58a2e" : "oklch(0.55 0.14 250)" }}
                    >
                      {it.draft_type === "gap" ? "缺漏" : "矛盾"}
                    </span>
                    {it.cluster_name && (
                      <span className="font-mono text-[10px] truncate" style={{ color: "var(--ink-4)" }}>
                        {it.cluster_name}
                      </span>
                    )}
                    <span className="flex-1" />
                    <span className="font-mono text-[10px] shrink-0" style={{ color: "var(--ink-4)" }}>{formatAgo(it.updated_at)}</span>
                  </div>
                  <p className="font-serif font-medium text-[13.5px] leading-snug mb-1">{it.title ?? "(無標題)"}</p>
                  {it.snippet && (
                    <p className="font-mono text-[11px] leading-relaxed" style={{ color: "var(--ink-3)" }}>{it.snippet}…</p>
                  )}
                </a>
              ))}
            </div>
          )}
        </>
      )}
    </div>
  );
}

// ─── CoveragePanel（領域覆蓋盤點：on-demand 叫 Claude）──────────────────────────

function CoveragePanel({ superclusterId, scName }: { superclusterId: string; scName: string | null }) {
  const qc = useQueryClient();
  const [toast, setToast] = useState<string | null>(null);

  const { data, isLoading } = useQuery({
    queryKey: ["sc-coverage", superclusterId],
    queryFn: () => api.superclusters.getCoverage(superclusterId),
    retry: false,
    staleTime: 120_000,
  });

  const { mutate: trigger, isPending } = useMutation({
    mutationFn: () => api.superclusters.triggerCoverage(superclusterId),
    onSuccess: () => {
      setToast("已排入覆蓋盤點任務，AI 正在判斷這領域還缺哪些面向，約需 10–20 秒…");
      setTimeout(() => {
        qc.invalidateQueries({ queryKey: ["sc-coverage", superclusterId] });
        setToast(null);
      }, 15_000);
    },
    onError: (err: Error) => {
      setToast(`盤點失敗：${err.message}`);
      setTimeout(() => setToast(null), 8_000);
    },
  });

  const report = data?.report;

  return (
    <div className="flex flex-col gap-4 py-6 px-6" style={{ maxWidth: 560 }}>
      <div className="flex items-center justify-between">
        <div>
          <h2 className="font-serif text-[17px] font-semibold">{scName ?? "（未命名領域）"}</h2>
          <p className="font-mono text-[11px] mt-0.5" style={{ color: "var(--ink-4)" }}>
            覆蓋盤點 · 這領域我講透了沒
          </p>
        </div>
        <button
          onClick={() => trigger()}
          disabled={isPending}
          className="btn btn-ghost text-[11px] px-2.5 py-1 rounded-lg"
          style={{ color: "var(--accent)", border: "1px solid var(--line-2)" }}
        >
          <span className="material-symbols-outlined" style={{ fontSize: 13 }}>
            {isPending ? "hourglass_top" : "fact_check"}
          </span>
          {isPending ? "盤點中…" : report ? "重新盤點" : "開始盤點"}
        </button>
      </div>

      {toast && (
        <div className="rounded-xl px-4 py-2.5 text-[11.5px] leading-snug flex items-start gap-2"
          style={{ background: "var(--canvas-dim)", color: "var(--ink-2)" }}>
          <span className="material-symbols-outlined msf shrink-0" style={{ fontSize: 14, color: "var(--accent)", marginTop: 1 }}>info</span>
          {toast}
        </div>
      )}

      {isLoading && <div className="shimmer rounded-xl" style={{ height: 120 }} />}

      {!isLoading && !report && !isPending && (
        <div className="rounded-xl px-5 py-8 text-center" style={{ background: "var(--canvas-dim)" }}>
          <span className="material-symbols-outlined mb-2 block" style={{ fontSize: 28, color: "var(--ink-4)" }}>fact_check</span>
          <p className="font-mono text-[12px]" style={{ color: "var(--ink-4)" }}>
            尚未盤點此領域<br />點右上角，讓 AI 從外部視角列出你還沒碰的面向
          </p>
        </div>
      )}

      {report && (
        <div className="space-y-5">
          {/* 整體涵蓋程度 */}
          {report.summary && (
            <div className="rounded-xl px-4 py-3.5" style={{ background: "var(--canvas-dim)", border: "1px solid var(--line-2)" }}>
              <p className="font-mono text-[10px] uppercase tracking-[0.1em] mb-1.5" style={{ color: "var(--ink-4)" }}>整體涵蓋</p>
              <p className="font-serif text-[13.5px] leading-relaxed" style={{ color: "var(--ink-2)" }}>{report.summary}</p>
            </div>
          )}

          {/* 已涵蓋 */}
          {report.covered.length > 0 && (
            <div>
              <p className="font-mono text-[10px] uppercase tracking-[0.1em] mb-2" style={{ color: "var(--ink-4)" }}>已涵蓋方向</p>
              <div className="flex flex-wrap gap-1.5">
                {report.covered.map((c, i) => (
                  <span key={i} className="chip text-[11px]" style={{ color: "var(--accent)" }}>{c}</span>
                ))}
              </div>
            </div>
          )}

          {/* 缺的面向 */}
          <div>
            <p className="font-mono text-[10px] uppercase tracking-[0.1em] mb-2" style={{ color: "#c58a2e" }}>
              還缺的面向（{report.missing.length}）
            </p>
            {report.missing.length === 0 ? (
              <p className="font-mono text-[12px]" style={{ color: "var(--ink-4)" }}>AI 認為這領域涵蓋得相當完整，沒抓到明顯缺口。</p>
            ) : (
              <div className="space-y-2.5">
                {report.missing.map((m, i) => (
                  <div key={i} className="rounded-xl px-4 py-3" style={{ background: "var(--canvas-dim)", border: "1px solid var(--line-2)" }}>
                    <p className="font-serif font-medium text-[13.5px] mb-1" style={{ color: "var(--ink)" }}>{m.topic}</p>
                    {m.why && <p className="font-mono text-[11px] leading-relaxed" style={{ color: "var(--ink-3)" }}>{m.why}</p>}
                  </div>
                ))}
              </div>
            )}
          </div>

          {data?.generated_at && (
            <p className="font-mono text-[10px] text-right" style={{ color: "var(--ink-4)" }}>盤點於 {formatAgo(data.generated_at)}</p>
          )}
        </div>
      )}
    </div>
  );
}

// ─── DomainDetailPanel（領域右側面板：學習路徑／缺口／覆蓋盤點 分頁）──────────────

function DomainDetailPanel({ superclusterId, scName }: { superclusterId: string; scName: string | null }) {
  const [tab, setTab] = useState<"path" | "gaps" | "coverage">("path");
  const TABS: { id: typeof tab; label: string; icon: string }[] = [
    { id: "path", label: "學習路徑", icon: "school" },
    { id: "gaps", label: "缺口分析", icon: "search_insights" },
    { id: "coverage", label: "覆蓋盤點", icon: "fact_check" },
  ];

  return (
    <div className="flex flex-col">
      {/* Tab switcher */}
      <div className="px-6 pt-6 flex items-center gap-0.5 rounded-full self-start" >
        <div className="flex items-center gap-0.5 rounded-full px-0.5 py-0.5" style={{ background: "var(--canvas-dim)", border: "1px solid var(--line-2)" }}>
          {TABS.map((t) => (
            <button
              key={t.id}
              onClick={() => setTab(t.id)}
              className="rounded-full px-3 py-1 text-[11px] transition-colors flex items-center gap-1"
              style={{
                background: tab === t.id ? "var(--ink)" : "transparent",
                color: tab === t.id ? "var(--paper)" : "var(--ink-3)",
              }}
            >
              <span className="material-symbols-outlined" style={{ fontSize: 13 }}>{t.icon}</span>
              {t.label}
            </button>
          ))}
        </div>
      </div>

      {tab === "path" && <LearningPathPanel superclusterId={superclusterId} scName={scName} />}
      {tab === "gaps" && <GapsPanel superclusterId={superclusterId} scName={scName} />}
      {tab === "coverage" && <CoveragePanel superclusterId={superclusterId} scName={scName} />}
    </div>
  );
}

// ─── Page ──────────────────────────────────────────────────────────────────────

export default function ClustersPage() {
  const [activeId, setActiveId] = useState<string | null>(null);
  const [namingDone, setNamingDone] = useState<{ queued: number; remaining: number } | null>(null);
  /** null = 全部；"__unassigned" = 尚未指派領域；else = supercluster_id */
  const [domainFilter, setDomainFilter] = useState<string | null>(null);
  /** "clusters" = 叢集列表；"domains" = 領域列表 */
  const [leftTab, setLeftTab] = useState<"clusters" | "domains">("clusters");
  const [rebuildStarted, setRebuildStarted] = useState(false);
  const [search, setSearch] = useState("");
  const [renamingScId, setRenamingScId] = useState<string | null>(null);
  const [renameValue, setRenameValue] = useState("");
  const qc = useQueryClient();

  // 從領域鳥瞰圖點進來：?domain=<id> → 直接選中該領域並切到領域分頁
  useEffect(() => {
    const id = new URLSearchParams(window.location.search).get("domain");
    if (id) {
      setDomainFilter(id);
      setLeftTab("domains");
    }
  }, []);

  const { data: stats, isLoading } = useQuery({
    queryKey: ["cluster-stats"],
    queryFn: api.clusters.stats,
    refetchInterval: 30_000,
  });

  const { data: superclustersData } = useQuery({
    queryKey: ["superclusters"],
    queryFn: api.superclusters.list,
    staleTime: 60_000,
  });

  // 輪詢重建進度（只在重建啟動後才 poll）
  const { data: rebuildStatus } = useQuery({
    queryKey: ["sc-rebuild-status"],
    queryFn: api.superclusters.rebuildStatus,
    refetchInterval: rebuildStarted ? 3_000 : false,
    enabled: rebuildStarted,
  });

  // 重建完成 → 重新載入資料
  const prevRunning = useRef(false);
  useEffect(() => {
    if (prevRunning.current && rebuildStatus && !rebuildStatus.running) {
      qc.invalidateQueries({ queryKey: ["superclusters"] });
      qc.invalidateQueries({ queryKey: ["cluster-stats"] });
    }
    prevRunning.current = rebuildStatus?.running ?? false;
  }, [rebuildStatus, qc]);

  const { mutate: triggerRebuild, isPending: rebuildPending } = useMutation({
    mutationFn: api.superclusters.rebuild,
    onSuccess: () => setRebuildStarted(true),
  });

  const { mutate: nameAll, isPending: naming } = useMutation({
    // 同時命名叢集（TopicCluster）和領域（SuperCluster）
    mutationFn: async () => {
      const [clusters, superclusters] = await Promise.all([
        api.clusters.nameAllUnnamed(),
        api.superclusters.nameAllUnnamed(),
      ]);
      return { queued: clusters.queued + superclusters.queued, remaining: clusters.remaining };
    },
    onSuccess: (res) => {
      setNamingDone({ queued: res.queued, remaining: res.remaining });
      // 每 5 秒輪詢一次 stats，連續 60 秒；讓未命名數字在頁面上 live 遞減
      for (let i = 1; i <= 12; i++) {
        setTimeout(() => {
          qc.invalidateQueries({ queryKey: ["cluster-stats"] });
          qc.invalidateQueries({ queryKey: ["cluster-notes"] });
          qc.invalidateQueries({ queryKey: ["superclusters"] });
        }, i * 5_000);
      }
    },
  });

  const renameMutation = useMutation({
    mutationFn: ({ id, name }: { id: string; name: string }) =>
      api.superclusters.rename(id, name),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["superclusters"] });
      setRenamingScId(null);
    },
  });

  const { data: clusterNotes, isLoading: notesLoading } = useQuery({
    queryKey: ["cluster-notes", activeId],
    queryFn: () => api.clusters.notes(activeId!),
    enabled: !!activeId,
    staleTime: 30_000,
  });

  const activeCluster = stats?.clusters.find((c) => c.id === activeId);

  const allClusters = stats?.clusters ?? [];
  const superclusters = superclustersData?.superclusters ?? [];
  const unassignedCount = allClusters.filter((c) => !c.supercluster_id).length;

  // 只顯示有名字的 SuperCluster 作為篩選 chip（避免 2000+ 個「未命名領域」chip 爆版）
  const namedSuperclusters = useMemo(
    () => superclusters.filter((sc: SuperCluster) => sc.name),
    [superclusters]
  );
  const unnamedSCCount = useMemo(
    () => superclusters.filter((sc: SuperCluster) => !sc.name).length,
    [superclusters]
  );

  const clusters = useMemo(() => {
    let base: ClusterInfo[];
    if (domainFilter === null) base = allClusters;
    else if (domainFilter === "__unassigned") base = allClusters.filter((c) => !c.supercluster_id);
    else if (domainFilter === "__unnamed_sc") {
      // 屬於未命名 SuperCluster 的叢集
      const namedScIds = new Set(namedSuperclusters.map((sc: SuperCluster) => sc.id));
      base = allClusters.filter((c) => c.supercluster_id && !namedScIds.has(c.supercluster_id));
    } else {
      base = allClusters.filter((c) => c.supercluster_id === domainFilter);
    }
    if (!search.trim()) return base;
    const q = search.trim().toLowerCase();
    return base.filter((c) => c.label.toLowerCase().includes(q));
  }, [domainFilter, allClusters, namedSuperclusters, search]);

  return (
    <div className="flex h-full">
      {/* Left panel — cluster list */}
      <div
        className="shrink-0 flex flex-col"
        style={{ width: 320, borderRight: "1px solid var(--canvas-dim)" }}
      >
        {/* 固定標頭區 */}
        <div className="px-4 pt-5 pb-3 shrink-0" style={{ borderBottom: "1px solid var(--canvas-dim)" }}>
          <div className="flex items-baseline justify-between mb-0.5">
            <h1 className="font-serif text-[17px] font-semibold">叢集透明化</h1>
            {stats && (
              <span className="font-mono text-[10px]" style={{ color: "var(--ink-4)" }}>
                {leftTab === "domains" ? `${superclusters.length} 個領域` : `${clusters.length}/${stats.total_clusters}`}
              </span>
            )}
          </div>

          {/* 叢集 / 領域 tab */}
          <div className="flex gap-1 mt-2 mb-1">
            {(["clusters", "domains"] as const).map((t) => (
              <button
                key={t}
                onClick={() => setLeftTab(t)}
                className="flex-1 text-[11px] py-1 rounded-lg transition-colors"
                style={{
                  background: leftTab === t ? "var(--ink)" : "var(--canvas-dim)",
                  color: leftTab === t ? "var(--paper)" : "var(--ink-3)",
                }}
              >
                {t === "clusters" ? "叢集" : "領域"}
              </button>
            ))}
          </div>

          {/* 搜尋欄 */}
          <div className="relative mt-2">
            <span
              className="material-symbols-outlined absolute left-2.5 top-1/2 -translate-y-1/2"
              style={{ fontSize: 14, color: "var(--ink-4)", pointerEvents: "none" }}
            >
              search
            </span>
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="搜尋叢集名稱…"
              className="w-full pl-8 pr-3 py-1.5 rounded-lg text-[12px] font-mono"
              style={{
                background: "var(--canvas-dim)",
                border: "1px solid var(--line-2)",
                color: "var(--ink)",
                outline: "none",
              }}
            />
          </div>

          {/* 操作按鈕行 */}
          <div className="flex gap-1.5 mt-2">
            <button
              onClick={() => { setNamingDone(null); nameAll(); }}
              disabled={naming}
              className="btn btn-ghost text-[11px] px-2 py-1 rounded-lg flex-1 justify-center"
              style={{ color: naming ? "var(--ink-4)" : "var(--accent)", border: "1px solid var(--line-2)" }}
            >
              <span className="material-symbols-outlined" style={{ fontSize: 12 }}>
                {naming ? "hourglass_top" : "auto_awesome"}
              </span>
              {naming ? "命名中…" : "AI 命名"}
            </button>
            <button
              onClick={() => {
                if (!confirm("重建領域會將所有叢集重新分組，現有領域名稱將被清除。確定要繼續嗎？")) return;
                triggerRebuild();
              }}
              disabled={rebuildPending || rebuildStatus?.running}
              className="btn btn-ghost text-[11px] px-2 py-1 rounded-lg flex-1 justify-center"
              style={{
                color: (rebuildPending || rebuildStatus?.running) ? "var(--ink-4)" : "var(--ink-3)",
                border: "1px solid var(--line-2)",
              }}
            >
              <span className="material-symbols-outlined" style={{ fontSize: 12 }}>
                {rebuildStatus?.running ? "sync" : "category"}
              </span>
              {rebuildStatus?.running
                ? `重建中 ${rebuildStatus.done}/${rebuildStatus.total}`
                : "重建領域"}
            </button>
          </div>

          {namingDone !== null && (
            <p className="font-mono text-[10px] mt-1.5 text-center" style={{ color: "var(--ink-4)" }}>
              已排入 {namingDone.queued} 個命名任務
              {namingDone.remaining > 0 && `，還有 ${namingDone.remaining} 個待命名，可再按一次`}
            </p>
          )}
          {rebuildStarted && rebuildStatus && !rebuildStatus.running && (rebuildStatus.done ?? 0) > 0 && (
            <p className="font-mono text-[10px] mt-1 text-center" style={{ color: "var(--ink-4)" }}>
              重建完成：{rebuildStatus.done} 個叢集 → {superclusters.length} 個領域
            </p>
          )}

          {/* 領域篩選 chip（只顯示已命名 SuperCluster + 未命名歸一組） */}
          {superclusters.length > 0 && (
            <div className="flex flex-wrap gap-1 mt-2.5">
              <DomainChip
                label={`全部（${allClusters.length}）`}
                active={domainFilter === null}
                onClick={() => { setDomainFilter(null); setSearch(""); }}
              />
              {namedSuperclusters.map((sc: SuperCluster) => (
                <DomainChip
                  key={sc.id}
                  label={`${sc.name}（${sc.cluster_count}）`}
                  active={domainFilter === sc.id}
                  onClick={() => { setDomainFilter(sc.id); setSearch(""); }}
                />
              ))}
              {unnamedSCCount > 0 && (
                <DomainChip
                  label={`未命名領域（${unnamedSCCount} 個領域）`}
                  active={domainFilter === "__unnamed_sc"}
                  onClick={() => { setDomainFilter("__unnamed_sc"); setSearch(""); }}
                />
              )}
              {unassignedCount > 0 && (
                <DomainChip
                  label={`未指派（${unassignedCount}）`}
                  active={domainFilter === "__unassigned"}
                  onClick={() => { setDomainFilter("__unassigned"); setSearch(""); }}
                />
              )}
            </div>
          )}
        </div>

        {/* 可捲動的叢集列表 / 領域列表 */}
        {leftTab === "clusters" ? (
          <div className="flex-1 overflow-y-auto px-2 py-2">
            {isLoading && (
              <p className="px-3 py-4 font-mono text-[12px]" style={{ color: "var(--ink-4)" }}>載入中…</p>
            )}
            {clusters.map((c) => (
              <ClusterRow
                key={c.id}
                cluster={c}
                active={c.id === activeId}
                onClick={() => setActiveId((prev) => (prev === c.id ? null : c.id))}
              />
            ))}
            {!isLoading && clusters.length === 0 && (
              <div className="px-3 py-8 text-center">
                <span className="material-symbols-outlined mb-2 block" style={{ fontSize: 28, color: "var(--ink-4)" }}>
                  {search ? "search_off" : "category"}
                </span>
                <p className="font-mono text-[12px]" style={{ color: "var(--ink-4)" }}>
                  {search ? `找不到「${search}」` : "尚未有叢集"}
                </p>
              </div>
            )}
          </div>
        ) : (
          /* 領域列表 */
          <div className="flex-1 overflow-y-auto px-2 py-2">
            {superclusters.length === 0 && (
              <div className="px-3 py-8 text-center">
                <p className="font-mono text-[12px]" style={{ color: "var(--ink-4)" }}>尚無領域，請先重建領域</p>
              </div>
            )}
            {superclusters.map((sc: SuperCluster) => (
              <div
                key={sc.id}
                className="relative group w-full mb-1 rounded-xl"
                style={{
                  background: domainFilter === sc.id ? "var(--canvas-dim)" : "transparent",
                  border: `1.5px solid ${domainFilter === sc.id ? "var(--accent)" : "var(--line-2)"}`,
                }}
              >
                {renamingScId === sc.id ? (
                  /* ── inline edit mode ── */
                  <div className="flex items-center gap-1 px-2 py-1.5">
                    <input
                      autoFocus
                      value={renameValue}
                      onChange={(e) => setRenameValue(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" && renameValue.trim()) {
                          renameMutation.mutate({ id: sc.id, name: renameValue.trim() });
                        } else if (e.key === "Escape") {
                          setRenamingScId(null);
                        }
                      }}
                      onBlur={() => {
                        if (renameValue.trim()) {
                          renameMutation.mutate({ id: sc.id, name: renameValue.trim() });
                        } else {
                          setRenamingScId(null);
                        }
                      }}
                      className="flex-1 text-[13px] font-medium bg-transparent outline-none border-b"
                      style={{ color: "var(--ink)", borderColor: "var(--accent)" }}
                    />
                    <button
                      onMouseDown={(e) => { e.preventDefault(); setRenamingScId(null); }}
                      className="text-[10px] px-1.5 py-0.5 rounded opacity-60 hover:opacity-100"
                      style={{ color: "var(--ink-3)" }}
                    >取消</button>
                  </div>
                ) : (
                  /* ── normal mode ── */
                  <button
                    className="w-full text-left px-3 py-2.5"
                    onClick={() => {
                      setDomainFilter(sc.id);
                      setLeftTab("clusters");
                      setActiveId(null);
                    }}
                  >
                    <div className="flex items-center gap-2">
                      <span className="material-symbols-outlined msf" style={{ fontSize: 13, color: "var(--accent)" }}>category</span>
                      <span className="text-[13px] font-medium flex-1 truncate" style={{ color: "var(--ink)" }}>
                        {sc.name || "(未命名領域)"}
                      </span>
                      <span className="font-mono text-[10px] shrink-0" style={{ color: "var(--ink-4)" }}>
                        {sc.cluster_count} 叢集
                      </span>
                      <span
                        className="material-symbols-outlined opacity-0 group-hover:opacity-60 hover:!opacity-100 transition-opacity shrink-0"
                        style={{ fontSize: 14, color: "var(--ink-3)", cursor: "pointer" }}
                        title="編輯名稱"
                        onClick={(e) => {
                          e.stopPropagation();
                          setRenamingScId(sc.id);
                          setRenameValue(sc.name || "");
                        }}
                      >edit</span>
                    </div>
                  </button>
                )}
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Right panel — cluster detail or domain learning path */}
      <div className="flex-1 overflow-y-auto py-8 px-8">
        {!activeId ? (
          domainFilter && domainFilter !== "__unassigned" ? (
            <DomainDetailPanel
              superclusterId={domainFilter}
              scName={superclusters.find((s: SuperCluster) => s.id === domainFilter)?.name ?? null}
            />
          ) : (
          <div className="flex flex-col items-center justify-center h-full gap-3" style={{ color: "var(--ink-4)" }}>
            <span className="material-symbols-outlined" style={{ fontSize: 40 }}>category</span>
            <p className="font-mono text-[13px]">選擇左側叢集以查看詳情，或點擊領域查看學習路徑</p>
          </div>
          )
        ) : (
          <>
            {/* Cluster header */}
            {activeCluster && (
              <div className="mb-6">
                <h2 className="font-serif text-[22px] font-semibold mb-1">{activeCluster.label}</h2>
                <div className="flex items-center gap-3 flex-wrap">
                  <span className="font-mono text-[11px]" style={{ color: "var(--ink-4)" }}>
                    {activeCluster.note_count} 則筆記
                  </span>
                  <span className="font-mono text-[11px]" style={{ color: "var(--ink-4)" }}>
                    概念分數 {activeCluster.concept_score.toFixed(2)}
                  </span>
                  {activeCluster.minutes_since_update !== null && (
                    <span className="font-mono text-[11px]" style={{ color: "var(--ink-4)" }}>
                      最後更新 {Math.round(activeCluster.minutes_since_update)} 分前
                    </span>
                  )}
                  {(() => {
                    const { label, color } = blockerLabel(activeCluster.blocker_reason);
                    return (
                      <span className="chip text-[10px]" style={{ color }}>
                        {label}
                      </span>
                    );
                  })()}
                </div>

                {/* Threshold progress bar */}
                <div className="mt-4">
                  <div className="flex items-center justify-between mb-1.5">
                    <span className="font-mono text-[11px]" style={{ color: "var(--ink-3)" }}>
                      草稿生成進度
                    </span>
                    <span className="font-mono text-[11px]" style={{ color: "var(--ink-3)" }}>
                      {Math.round(activeCluster.threshold_progress * 100)}%
                    </span>
                  </div>
                  <ProgressBar value={activeCluster.threshold_progress} />
                  <p className="font-mono text-[10px] mt-1" style={{ color: "var(--ink-4)" }}>
                    達到 100% 後，系統自動生成草稿
                  </p>
                </div>
              </div>
            )}

            {/* Divider */}
            <div className="hairline-b mb-5" />

            {/* Notes list */}
            <div className="flex items-center justify-between mb-3">
              <h3 className="font-mono text-[12px] uppercase tracking-[0.1em]" style={{ color: "var(--ink-3)" }}>
                叢集內筆記
              </h3>
              {clusterNotes && (
                <span className="font-mono text-[11px]" style={{ color: "var(--ink-4)" }}>
                  {clusterNotes.notes.length} 則
                </span>
              )}
            </div>

            {notesLoading ? (
              <p className="font-mono text-[12px]" style={{ color: "var(--ink-4)" }}>載入筆記…</p>
            ) : (
              <div className="flex flex-col gap-2">
                {clusterNotes?.notes.map((note) => (
                  <ClusterNoteRow
                    key={note.id}
                    note={note}
                    clusterId={activeId}
                    onRemoved={() => {}}
                  />
                ))}
                {clusterNotes?.notes.length === 0 && (
                  <p className="font-mono text-[12px]" style={{ color: "var(--ink-4)" }}>此叢集沒有筆記</p>
                )}
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}
