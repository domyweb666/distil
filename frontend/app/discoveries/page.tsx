"use client";

/**
 * AI 發現 — 缺漏 / 矛盾 / 抽象連結 三合一頁。
 * 原本的 /gaps、/contradictions、/insights 三頁佈局幾乎相同（左清單 + 右詳情 + 封存/刪除），
 * 合併成一頁三 tab，舊路由由 next.config.mjs redirect 進來（?tab=）。
 */

import { Suspense, useState, useEffect } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useRouter, useSearchParams } from "next/navigation";
import { api, type DraftListItem } from "@/lib/api";
import { formatAgo } from "@/lib/time";
import { markdownToHtmlBody, splitDraftContent } from "@/lib/draftContent";
import { AnalysisDiagnostic } from "@/components/ui/AnalysisDiagnostic";

type Tab = "gap" | "contradiction" | "insight";

const TABS: {
  key: Tab;
  label: string;
  icon: string;
  chipClass: string;
  colorVar: string;
  kicker: (n: number) => string;
  emptyTitle: string;
  emptyDesc: string;
  untitled: string;
  deleteLabel: string;
}[] = [
  {
    key: "gap",
    label: "缺漏",
    icon: "target",
    chipClass: "chip-gap",
    colorVar: "var(--gap)",
    kicker: (n) => `AI 找到的缺漏 · ${n} 則待補`,
    emptyTitle: "尚未偵測到知識缺漏",
    emptyDesc: "繼續新增筆記，AI 會定期分析並找出待補充的領域。",
    untitled: "(未命名缺漏)",
    deleteLabel: "刪除此缺漏",
  },
  {
    key: "contradiction",
    label: "矛盾",
    icon: "compare_arrows",
    chipClass: "chip-warn",
    colorVar: "var(--warn)",
    kicker: (n) => `AI 偵測 · ${n} 個矛盾觀點`,
    emptyTitle: "尚未偵測到觀點矛盾",
    emptyDesc: "AI 會在你的筆記中尋找對同一主題持相反觀點的段落。",
    untitled: "(未命名矛盾)",
    deleteLabel: "刪除此矛盾",
  },
  {
    key: "insight",
    label: "抽象連結",
    icon: "lightbulb",
    chipClass: "chip-accent",
    colorVar: "var(--accent)",
    kicker: (n) => `AI 推演 · ${n} 組底層共鳴`,
    emptyTitle: "尚未挖掘出抽象連結",
    emptyDesc: "AI 會在你的筆記中尋找跨領域的底層同構與類比映射。",
    untitled: "(未命名連結)",
    deleteLabel: "刪除此連結",
  },
];

function confidenceColor(score: number) {
  if (score >= 0.75) return "oklch(0.56 0.16 38)";
  if (score >= 0.5) return "oklch(0.55 0.14 155)";
  return "var(--ink-3)";
}

/** 矛盾 body：抓「AI 推薦的直覺」段（建議/推薦/直覺/調和 標題之後） */
function extractInsight(body: string): string {
  const lines = body.split("\n");
  let insightStart = -1;
  for (let i = 0; i < lines.length; i++) {
    if (/^#+\s.*(建議|推薦|直覺|調和|reconcil)/i.test(lines[i])) {
      insightStart = i + 1;
      break;
    }
  }
  if (insightStart < 0) return "";
  const insightLines: string[] = [];
  for (let i = insightStart; i < lines.length; i++) {
    if (/^#+/.test(lines[i])) break;
    insightLines.push(lines[i]);
  }
  return insightLines.join("\n").trim();
}

/** 矛盾 body：拆兩個對立觀點（直覺段之前、以第二個 h2/h3 切分） */
function extractViewpoints(body: string): { a: string; b: string } {
  const lines = body.split("\n");
  let insightStart = lines.length;
  for (let i = 0; i < lines.length; i++) {
    if (/^#+\s.*(建議|推薦|直覺|調和|reconcil)/i.test(lines[i])) {
      insightStart = i;
      break;
    }
  }
  const viewBody = lines.slice(0, insightStart).join("\n");
  const h2Matches = Array.from(viewBody.matchAll(/^#{2,3} .+/gm));
  if (h2Matches.length >= 2) {
    const cut = h2Matches[1].index!;
    return { a: viewBody.slice(0, cut).trim(), b: viewBody.slice(cut).trim() };
  }
  return { a: viewBody, b: "" };
}

function DiscoveryCard({
  draft,
  tab,
  active,
  onClick,
}: {
  draft: DraftListItem;
  tab: (typeof TABS)[number];
  active: boolean;
  onClick: () => void;
}) {
  const pct = Math.round((draft.threshold_progress ?? 0) * 100);
  const crossDomainCount = draft.cluster_ids?.length ?? 0;
  const isCrossDomain = tab.key === "insight" && crossDomainCount >= 2;
  return (
    <button
      onClick={onClick}
      className="w-full text-left px-4 py-3.5 rounded-xl transition-all hover-lift"
      style={{
        background: active ? "var(--canvas-dim)" : "transparent",
        outline: active ? `1.5px solid ${tab.colorVar}` : "1.5px solid transparent",
        outlineOffset: -1.5,
      }}
    >
      <div className="flex items-center gap-1.5 mb-1.5 flex-wrap">
        <span className={`chip ${tab.chipClass} flex items-center gap-1`} style={{ fontSize: 10 }}>
          <span className="material-symbols-outlined" style={{ fontSize: 11 }}>{tab.icon}</span>
          {tab.label}
        </span>
        {isCrossDomain ? (
          <span className="chip flex items-center gap-1" style={{ fontSize: 10 }}>
            <span className="material-symbols-outlined" style={{ fontSize: 11 }}>hub</span>
            跨 {crossDomainCount} 領域
          </span>
        ) : draft.cluster_id ? (
          <span className="chip" style={{ fontSize: 10 }}>{draft.cluster_id}</span>
        ) : null}
        <span
          className="ml-auto font-mono text-[10px] font-semibold"
          style={{ color: confidenceColor(draft.threshold_progress ?? 0) }}
        >
          {pct}%
        </span>
      </div>
      <p className="font-serif font-medium text-[14px] leading-snug text-left line-clamp-2">
        {draft.title ?? tab.untitled}
      </p>
      <p className="font-mono text-[10px] mt-1" style={{ color: "var(--ink-4)" }}>
        {draft.note_count > 0 ? `筆記 ${draft.note_count} 則 · ` : ""}{formatAgo(draft.updated_at)}
      </p>
    </button>
  );
}

function DiscoveriesInner() {
  const searchParams = useSearchParams();
  const paramTab = searchParams.get("tab");
  const initialTab: Tab =
    paramTab === "contradiction" || paramTab === "insight" ? paramTab : "gap";

  const [tabKey, setTabKey] = useState<Tab>(initialTab);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [showDeleteConfirm, setShowDeleteConfirm] = useState(false);
  const router = useRouter();
  const qc = useQueryClient();

  const tab = TABS.find((t) => t.key === tabKey)!;

  const { data: drafts, isFetching } = useQuery({
    queryKey: ["drafts", tabKey],
    queryFn: () => api.drafts.listAll(tabKey),
    staleTime: 30_000,
  });

  // 進頁時 lazy-generate 一次（涵蓋三種分析類型），完成後刷新三個清單
  useEffect(() => {
    api.drafts.generateAnalysis().then(() => {
      for (const t of TABS) qc.invalidateQueries({ queryKey: ["drafts", t.key] });
    }).catch(() => { /* silently ignore */ });
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const switchTab = (t: Tab) => {
    setTabKey(t);
    setActiveId(null);
    setShowDeleteConfirm(false);
    router.replace(`/discoveries?tab=${t}`, { scroll: false });
  };

  const { mutate: archiveDraft, isPending: isArchiving } = useMutation({
    mutationFn: (id: string) => api.drafts.update(id, { status: "archived" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["drafts", tabKey] });
      setActiveId(null);
    },
  });

  const { mutate: deleteDraft, isPending: isDeleting } = useMutation({
    mutationFn: (id: string) => api.drafts.delete(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["drafts", tabKey] });
      setActiveId(null);
      setShowDeleteConfirm(false);
    },
  });

  const list = (drafts ?? []).filter((d) => d.status !== "archived");
  const active = list.find((d) => d.id === activeId) ?? list[0] ?? null;

  // 清單只帶 preview，全文從詳情端點抓
  const { data: activeDetail } = useQuery({
    queryKey: ["draft", active?.id ?? null],
    queryFn: () => api.drafts.get(active!.id),
    enabled: !!active,
    staleTime: 30_000,
  });

  const { bodyHtml, insightHtml, viewA, viewB } = (() => {
    if (!activeDetail?.content || activeDetail.id !== active?.id) {
      return { bodyHtml: "", insightHtml: "", viewA: "", viewB: "" };
    }
    const { body } = splitDraftContent(activeDetail.content);
    if (tabKey !== "contradiction") {
      return { bodyHtml: markdownToHtmlBody(body), insightHtml: "", viewA: "", viewB: "" };
    }
    const insight = extractInsight(body);
    const { a, b } = extractViewpoints(body);
    return {
      bodyHtml: markdownToHtmlBody(body),
      insightHtml: insight ? markdownToHtmlBody(insight) : "",
      viewA: a ? markdownToHtmlBody(a) : "",
      viewB: b ? markdownToHtmlBody(b) : "",
    };
  })();

  const hasViewpoints = tabKey === "contradiction" && viewA && viewB;
  const pct = Math.round((active?.threshold_progress ?? 0) * 100);

  return (
    <div className="min-h-screen" style={{ background: "var(--canvas)" }}>
      {/* Header */}
      <div className="px-10 pt-8 pb-5">
        <div
          className="font-mono text-[10.5px] uppercase tracking-[0.18em] mb-1.5"
          style={{ color: "var(--ink-3)" }}
        >
          {tab.kicker(list.length)}
        </div>
        <div className="flex items-end justify-between flex-wrap gap-3">
          <h1 className="font-serif" style={{ fontSize: 32, letterSpacing: "-0.01em" }}>
            AI 發現
          </h1>
          {/* Tabs */}
          <div className="flex gap-1 rounded-xl p-1" style={{ background: "var(--canvas-dim)" }}>
            {TABS.map((t) => (
              <button
                key={t.key}
                onClick={() => switchTab(t.key)}
                className="flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-[13px] transition-colors"
                style={{
                  background: t.key === tabKey ? "var(--paper)" : "transparent",
                  color: t.key === tabKey ? "var(--ink)" : "var(--ink-3)",
                  fontWeight: t.key === tabKey ? 500 : 400,
                }}
              >
                <span className="material-symbols-outlined" style={{ fontSize: 15 }}>{t.icon}</span>
                {t.label}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* Analysis diagnostic */}
      <AnalysisDiagnostic scope={tabKey} />

      {/* Body */}
      {isFetching && list.length === 0 ? (
        <div className="px-10 grid grid-cols-3 gap-4">
          {Array.from({ length: 4 }).map((_, i) => (
            <div key={i} className="paper shimmer rounded-xl" style={{ height: 100 }} />
          ))}
        </div>
      ) : list.length === 0 ? (
        <div className="mx-10 paper p-14 text-center rounded-2xl" style={{ color: "var(--ink-3)" }}>
          <span
            className="material-symbols-outlined mb-4 block"
            style={{ fontSize: 40, color: tab.colorVar }}
          >
            {tab.icon}
          </span>
          <div className="font-serif" style={{ fontSize: 20 }}>{tab.emptyTitle}</div>
          <div className="text-[13px] mt-2">{tab.emptyDesc}</div>
        </div>
      ) : (
        <div className="flex gap-0" style={{ alignItems: "flex-start" }}>
          {/* Left narrow list */}
          <div
            className="shrink-0 px-4 pb-10 overflow-y-auto"
            style={{ width: 300, maxHeight: "calc(100vh - 140px)", position: "sticky", top: 72 }}
          >
            <div className="space-y-1">
              {list.map((d) => (
                <DiscoveryCard
                  key={d.id}
                  draft={d}
                  tab={tab}
                  active={d.id === (active?.id ?? null)}
                  onClick={() => { setActiveId(d.id); setShowDeleteConfirm(false); }}
                />
              ))}
            </div>
          </div>

          {/* Right detail */}
          <div className="flex-1 px-6 pb-10">
            {active ? (
              <div
                className="paper rounded-2xl px-8 py-6 sticky top-[72px]"
                style={{ maxHeight: "calc(100vh - 100px)", overflowY: "auto" }}
              >
                {/* Meta row */}
                <div className="flex items-center gap-2 mb-4 flex-wrap">
                  <span className={`chip ${tab.chipClass} flex items-center gap-1`}>
                    <span className="material-symbols-outlined" style={{ fontSize: 11 }}>{tab.icon}</span>
                    {tab.label}
                  </span>
                  {tabKey === "insight" && active.linked_clusters && active.linked_clusters.length >= 2 ? (
                    <>
                      <span className="chip flex items-center gap-1">
                        <span className="material-symbols-outlined" style={{ fontSize: 11 }}>hub</span>
                        跨 {active.linked_clusters.length} 領域
                      </span>
                      {active.linked_clusters.map((lc) => (
                        <span key={lc.id} className="chip" style={{ fontSize: 11 }}>
                          {lc.name || lc.id.slice(0, 8)}
                        </span>
                      ))}
                    </>
                  ) : active.cluster_id ? (
                    <span className="chip">{active.cluster_id}</span>
                  ) : null}
                  <span
                    className="font-mono text-[11px] font-semibold"
                    style={{ color: confidenceColor(active.threshold_progress ?? 0) }}
                  >
                    可信度 {pct}%
                  </span>
                  <div
                    className="flex-1 rounded-full"
                    style={{ height: 4, background: "var(--canvas-dim)", minWidth: 60 }}
                  >
                    <div
                      className="rounded-full h-full transition-all"
                      style={{
                        width: `${pct}%`,
                        background: confidenceColor(active.threshold_progress ?? 0),
                      }}
                    />
                  </div>
                  <span className="font-mono text-[10px]" style={{ color: "var(--ink-4)" }}>
                    {formatAgo(active.updated_at)}
                  </span>
                </div>

                {/* Title */}
                <h2 className="font-serif font-medium mb-5" style={{ fontSize: 22, lineHeight: 1.3 }}>
                  {active.title ?? tab.untitled}
                </h2>

                {/* Body — 矛盾 tab 有雙欄觀點 + AI 直覺框，其餘直接渲染 */}
                {hasViewpoints ? (
                  <div className="grid grid-cols-2 gap-4 mb-5">
                    <div
                      className="rounded-xl px-4 py-3"
                      style={{ background: "oklch(0.97 0.015 38)", border: "1px solid oklch(0.88 0.04 38)" }}
                    >
                      <div
                        className="font-mono text-[9.5px] uppercase tracking-widest mb-2"
                        style={{ color: "oklch(0.56 0.12 38)" }}
                      >
                        觀點 A
                      </div>
                      <article
                        className="font-serif text-[13px] leading-relaxed"
                        style={{ color: "var(--ink-2)" }}
                        dangerouslySetInnerHTML={{ __html: viewA }}
                      />
                    </div>
                    <div
                      className="rounded-xl px-4 py-3"
                      style={{ background: "oklch(0.97 0.015 270)", border: "1px solid oklch(0.88 0.04 270)" }}
                    >
                      <div
                        className="font-mono text-[9.5px] uppercase tracking-widest mb-2"
                        style={{ color: "oklch(0.5 0.12 270)" }}
                      >
                        觀點 B
                      </div>
                      <article
                        className="font-serif text-[13px] leading-relaxed"
                        style={{ color: "var(--ink-2)" }}
                        dangerouslySetInnerHTML={{ __html: viewB }}
                      />
                    </div>
                  </div>
                ) : (
                  <article
                    className="font-serif mb-5"
                    style={{ fontSize: 14.5, lineHeight: 1.85, color: "var(--ink-2)" }}
                    dangerouslySetInnerHTML={{ __html: bodyHtml }}
                  />
                )}

                {tabKey === "contradiction" && insightHtml && (
                  <div
                    className="rounded-xl px-5 py-4 mb-5"
                    style={{ background: "oklch(0.96 0.03 155)", border: "1px solid oklch(0.86 0.06 155)" }}
                  >
                    <div className="flex items-center gap-1.5 mb-2">
                      <span
                        className="material-symbols-outlined msf"
                        style={{ fontSize: 14, color: "oklch(0.45 0.14 155)" }}
                      >
                        auto_awesome
                      </span>
                      <span
                        className="font-mono text-[10px] uppercase tracking-widest font-semibold"
                        style={{ color: "oklch(0.45 0.14 155)" }}
                      >
                        AI 推薦的直覺
                      </span>
                    </div>
                    <article
                      className="font-serif text-[13.5px] leading-relaxed"
                      style={{ color: "oklch(0.35 0.08 155)" }}
                      dangerouslySetInnerHTML={{ __html: insightHtml }}
                    />
                  </div>
                )}

                {/* CTA buttons — 各類型不同 */}
                <div className="mt-6 pt-5 hairline-t space-y-2">
                  {tabKey === "gap" && (
                    <>
                      <button
                        onClick={() => router.push("/import")}
                        className="btn btn-ink w-full justify-center"
                      >
                        <span className="material-symbols-outlined msf" style={{ fontSize: 15 }}>upload_file</span>
                        匯入資料補上
                      </button>
                      <a
                        href={`/chat?q=${encodeURIComponent(
                          `請針對以下知識缺漏幫我補充深度內容與研究建議：\n\n${active.title ?? ""}`
                        )}`}
                        className="btn btn-ghost w-full justify-center"
                      >
                        <span className="material-symbols-outlined msf" style={{ fontSize: 15 }}>auto_awesome</span>
                        問 AI 補充
                      </a>
                      <button
                        onClick={() => archiveDraft(active.id)}
                        disabled={isArchiving}
                        className="btn btn-ghost w-full justify-center"
                        style={{ color: "var(--ink-3)" }}
                      >
                        <span className="material-symbols-outlined" style={{ fontSize: 15 }}>visibility_off</span>
                        {isArchiving ? "忽略中…" : "忽略"}
                      </button>
                    </>
                  )}

                  {tabKey === "contradiction" && (
                    <>
                      <a
                        href={`/chat?q=${encodeURIComponent(
                          `請幫我針對以下矛盾觀點生成一篇對照分析筆記，包含兩種觀點的優缺點與可能的調和方式：\n\n${active.title ?? ""}`
                        )}`}
                        className="btn btn-ink w-full justify-center"
                      >
                        <span className="material-symbols-outlined msf" style={{ fontSize: 15 }}>edit_note</span>
                        生成對照筆記
                      </a>
                      <button
                        onClick={() => archiveDraft(active.id)}
                        disabled={isArchiving}
                        className="btn btn-ghost w-full justify-center"
                      >
                        <span className="material-symbols-outlined" style={{ fontSize: 15 }}>check_circle</span>
                        {isArchiving ? "處理中…" : "標記為已解決"}
                      </button>
                      <a
                        href={`/chat?q=${encodeURIComponent(
                          `請幫我釐清以下矛盾觀點，給出深入分析與可能的調和方式：\n\n${active.title ?? ""}`
                        )}`}
                        className="btn btn-ghost w-full justify-center"
                        style={{ color: "var(--ink-3)" }}
                      >
                        <span className="material-symbols-outlined msf" style={{ fontSize: 15 }}>auto_awesome</span>
                        問 AI 釐清
                      </a>
                    </>
                  )}

                  {tabKey === "insight" && (
                    <>
                      <a
                        href={`/chat?q=${encodeURIComponent(
                          `請針對以下抽象連結幫我延伸論述，舉出更多跨領域的例子並說明實務啟發：\n\n${active.title ?? ""}`
                        )}`}
                        className="btn btn-ink w-full justify-center"
                      >
                        <span className="material-symbols-outlined msf" style={{ fontSize: 15 }}>auto_awesome</span>
                        延伸論述
                      </a>
                      <button
                        onClick={() => archiveDraft(active.id)}
                        disabled={isArchiving}
                        className="btn btn-ghost w-full justify-center"
                      >
                        <span className="material-symbols-outlined" style={{ fontSize: 15 }}>check_circle</span>
                        {isArchiving ? "處理中…" : "標記為已消化"}
                      </button>
                      <a
                        href={`/chat?q=${encodeURIComponent(
                          `請針對以下抽象連結給我更多的思辨與反例：\n\n${active.title ?? ""}`
                        )}`}
                        className="btn btn-ghost w-full justify-center"
                        style={{ color: "var(--ink-3)" }}
                      >
                        <span className="material-symbols-outlined msf" style={{ fontSize: 15 }}>psychology</span>
                        問 AI 深挖
                      </a>
                    </>
                  )}

                  {/* Delete */}
                  {showDeleteConfirm ? (
                    <div
                      className="rounded-xl px-4 py-3 flex items-center gap-3"
                      style={{ background: "oklch(0.97 0.02 25)" }}
                    >
                      <span className="text-[12.5px] flex-1" style={{ color: "oklch(0.45 0.18 25)" }}>
                        確定刪除？
                      </span>
                      <button
                        onClick={() => deleteDraft(active.id)}
                        disabled={isDeleting}
                        className="btn"
                        style={{ background: "oklch(0.55 0.18 25)", color: "#fff", fontSize: 12 }}
                      >
                        {isDeleting ? "刪除中…" : "確定刪除"}
                      </button>
                      <button
                        onClick={() => setShowDeleteConfirm(false)}
                        className="btn btn-ghost"
                        style={{ fontSize: 12 }}
                      >
                        取消
                      </button>
                    </div>
                  ) : (
                    <button
                      onClick={() => setShowDeleteConfirm(true)}
                      className="w-full text-[11px] font-mono mt-1 py-1 rounded-lg hover:bg-black/5 transition-colors"
                      style={{ color: "var(--ink-4)" }}
                    >
                      {tab.deleteLabel}
                    </button>
                  )}
                </div>
              </div>
            ) : null}
          </div>
        </div>
      )}
    </div>
  );
}

export default function DiscoveriesPage() {
  return (
    <Suspense fallback={<div className="min-h-screen" style={{ background: "var(--canvas)" }} />}>
      <DiscoveriesInner />
    </Suspense>
  );
}
