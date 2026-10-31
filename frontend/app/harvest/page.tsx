"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { api, type ClusterInfo, type DraftListItem } from "@/lib/api";
import { Capture } from "@/components/home/Capture";
import { SetupBanner } from "@/components/home/SetupBanner";
import { Icon } from "@/components/ui/Icon";
import { parseUTC, formatAgo } from "@/lib/time";

/**
 * 收成（首頁）：打開 app 先看「今天長出幾篇」。
 * 三段：種下（萬能輸入）→ 剛長出來（最近的文章）→ 快長好了（threshold_progress 高但還沒成篇的主題）。
 * 設計稿：筍記 設計稿 / Harvest.dc.html、HarvestNarrow.dc.html。
 */

const WEEKDAY = ["日", "一", "二", "三", "四", "五", "六"];

function todayLabel(): string {
  const d = new Date();
  return `${d.getMonth() + 1} 月 ${d.getDate()} 日 星期${WEEKDAY[d.getDay()]}`;
}

function isToday(iso: string): boolean {
  const d = parseUTC(iso);
  const n = new Date();
  return d.getFullYear() === n.getFullYear() && d.getMonth() === n.getMonth() && d.getDate() === n.getDate();
}

function daysAgo(iso: string): number {
  return (Date.now() - parseUTC(iso).getTime()) / 86_400_000;
}

/** 「快長好了」的一句話：把 blocker_reason 翻成人話 */
function ripenHint(c: ClusterInfo, minNotes: number): string {
  switch (c.blocker_reason) {
    case "not_enough_notes":
      return `還差 ${Math.max(1, minNotes - c.note_count)} 則筆記`;
    case "below_score":
      return "主題還在長，再丟幾則相關的";
    case "in_debounce":
      return "剛有新筆記進來，等一下就會生";
    case "ready":
      return "夠了，下一輪就會長出來";
    case "has_draft":
      return "已經有一篇，看看要不要更新";
    default:
      return `${c.note_count} 則筆記`;
  }
}

function DraftCard({ d }: { d: DraftListItem }) {
  const fresh = daysAgo(d.updated_at) < 2;
  const domain = d.linked_clusters?.[0]?.name;
  return (
    <Link
      href={`/drafts#${d.id}`}
      className="flex flex-col gap-3 p-5 rounded-2xl transition-shadow hover:shadow-[0_8px_24px_rgba(0,0,0,0.06)]"
      style={{ background: "var(--paper)", border: "1px solid var(--line-2)", color: "var(--ink)", textDecoration: "none" }}
    >
      <div className="flex items-center gap-2 text-[13px]" style={{ color: "var(--ink-3)" }}>
        {fresh && (
          <span className="text-[12px] font-bold rounded-full px-2.5 py-0.5" style={{ background: "var(--accent-soft)", color: "var(--accent-ink)" }}>
            新
          </span>
        )}
        {domain && <span className="truncate">{domain}</span>}
        <span className="ml-auto shrink-0">{formatAgo(d.updated_at)}</span>
      </div>
      <div className="text-[18px] font-bold leading-[1.45]">{d.title || "（還沒有標題）"}</div>
      {d.preview && (
        <div className="text-[14px] leading-[1.7] line-clamp-2" style={{ color: "var(--ink-2)" }}>
          {d.preview}
        </div>
      )}
      <div className="mt-auto text-[13px]" style={{ color: "var(--ink-3)" }}>
        {d.note_count} 則筆記
      </div>
    </Link>
  );
}

export default function HarvestPage() {
  const [toast, setToast] = useState<{ msg: string; ok: boolean } | null>(null);
  const captureRef = useRef<HTMLDivElement>(null);

  // Ctrl+N（AppShell 發出）→ 把游標放進「丟一則筆記」
  useEffect(() => {
    const h = () => {
      const ta = captureRef.current?.querySelector("textarea, input") as HTMLElement | null;
      ta?.focus();
      ta?.click();
    };
    window.addEventListener("sunji:capture", h);
    return () => window.removeEventListener("sunji:capture", h);
  }, []);

  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(null), 3200);
    return () => clearTimeout(t);
  }, [toast]);

  const { data: drafts, isLoading: draftsLoading } = useQuery({
    queryKey: ["drafts", "article"],
    queryFn: () => api.drafts.listAll("article"),
    staleTime: 30_000,
  });

  const { data: clusterStats } = useQuery({
    queryKey: ["cluster-stats"],
    queryFn: () => api.clusters.stats(),
    staleTime: 60_000,
  });

  const recent = useMemo(() => {
    if (!drafts) return [];
    return [...drafts]
      .filter((d) => d.status !== "archived")
      .sort((a, b) => parseUTC(b.updated_at).getTime() - parseUTC(a.updated_at).getTime())
      .slice(0, 6);
  }, [drafts]);

  const todayCount = useMemo(() => (drafts ?? []).filter((d) => isToday(d.created_at)).length, [drafts]);
  const weekCount = useMemo(() => (drafts ?? []).filter((d) => daysAgo(d.created_at) < 7).length, [drafts]);

  const ripening = useMemo(() => {
    const list = clusterStats?.clusters ?? [];
    return list
      .filter((c) => !c.has_pending_drafts && c.blocker_reason !== "has_draft" && c.threshold_progress > 0.3)
      .sort((a, b) => b.threshold_progress - a.threshold_progress)
      .slice(0, 5);
  }, [clusterStats]);

  const headline = draftsLoading
    ? "看看今天長出什麼"
    : todayCount > 0
      ? `今天長出 ${todayCount} 篇`
      : weekCount > 0
        ? `這週長出 ${weekCount} 篇`
        : recent.length > 0
          ? "最近長出來的"
          : "還沒長出文章";

  return (
    <div className="mx-auto w-full max-w-[1040px] px-5 mid:px-8 nav:px-12 py-7 nav:py-10 flex flex-col gap-8">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div className="flex flex-col gap-1">
          <div className="text-[14px]" style={{ color: "var(--ink-3)" }}>{todayLabel()}</div>
          <h1 className="m-0 text-[26px] nav:text-[32px] font-bold tracking-[0.01em]">{headline}</h1>
        </div>
      </header>

      <section ref={captureRef} aria-label="種下一則筆記" className="flex flex-col gap-3">
        <SetupBanner />
        <Capture onToast={(msg, ok = true) => setToast({ msg, ok })} />
      </section>

      <section className="flex flex-col gap-4">
        <div className="flex items-baseline justify-between gap-3">
          <h2 className="m-0 text-[17px] font-bold">剛長出來</h2>
          <Link href="/drafts" className="text-[14px]" style={{ color: "var(--accent)" }}>
            所有文章
          </Link>
        </div>
        {draftsLoading ? (
          <div className="grid gap-4" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(260px, 1fr))" }}>
            {[0, 1, 2].map((i) => (
              <div key={i} className="h-[180px] rounded-2xl shimmer" style={{ background: "var(--paper)" }} />
            ))}
          </div>
        ) : recent.length === 0 ? (
          <div className="rounded-2xl p-8 text-center" style={{ background: "var(--paper)", border: "1px dashed var(--line)" }}>
            <Icon name="sprout" size={28} style={{ color: "var(--accent-mid)" }} />
            <div className="mt-3 text-[15px] font-bold">還在土裡</div>
            <div className="mt-1 text-[14px] leading-[1.7]" style={{ color: "var(--ink-3)" }}>
              丟幾則同一個主題的筆記進來，主題夠熟，文章就會自己冒出來。
            </div>
          </div>
        ) : (
          <div className="grid gap-4" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(260px, 1fr))" }}>
            {recent.map((d) => <DraftCard key={d.id} d={d} />)}
          </div>
        )}
      </section>

      {ripening.length > 0 && (
        <section className="flex flex-col gap-4">
          <div className="flex items-baseline justify-between gap-3">
            <h2 className="m-0 text-[17px] font-bold">快長好了</h2>
            <Link href="/map" className="text-[14px]" style={{ color: "var(--accent)" }}>
              看全部主題
            </Link>
          </div>
          <div className="rounded-2xl flex flex-col" style={{ background: "var(--paper)", border: "1px solid var(--line-2)" }}>
            {ripening.map((c, i) => (
              <Link
                key={c.id}
                href={c.supercluster_id ? `/clusters?domain=${c.supercluster_id}` : "/clusters"}
                className="flex items-center gap-4 px-5 py-4"
                style={{
                  borderBottom: i < ripening.length - 1 ? "1px solid var(--line-2)" : "none",
                  color: "var(--ink)",
                  textDecoration: "none",
                }}
              >
                <div className="flex-1 min-w-0 flex flex-col gap-1">
                  <div className="text-[15px] font-bold truncate">{c.label || "（還沒命名的主題）"}</div>
                  <div className="text-[13px]" style={{ color: "var(--ink-3)" }}>
                    {ripenHint(c, clusterStats?.min_notes_per_cluster ?? 3)}
                  </div>
                </div>
                <div
                  className="w-[88px] mid:w-[160px] h-1.5 rounded-full overflow-hidden shrink-0"
                  style={{ background: "var(--canvas-dim)" }}
                  role="progressbar"
                  aria-valuemin={0}
                  aria-valuemax={100}
                  aria-valuenow={Math.round(c.threshold_progress * 100)}
                  aria-label={`成熟度 ${Math.round(c.threshold_progress * 100)}%`}
                >
                  <div
                    className="h-full rounded-full"
                    style={{
                      width: `${Math.round(c.threshold_progress * 100)}%`,
                      background: c.blocker_reason === "ready" ? "var(--accent)" : "var(--accent-mid)",
                    }}
                  />
                </div>
              </Link>
            ))}
          </div>
        </section>
      )}

      <section className="flex flex-col gap-4" aria-label="收成之後">
        <h2 className="m-0 text-[17px] font-bold">收成之後</h2>
        <div className="grid gap-4" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(260px, 1fr))" }}>
          <Link
            href="/books"
            className="flex items-start gap-4 p-5 rounded-2xl transition-shadow hover:shadow-[0_8px_24px_rgba(0,0,0,0.06)]"
            style={{ background: "var(--paper)", border: "1px solid var(--line-2)", color: "var(--ink)", textDecoration: "none" }}
          >
            <Icon name="menu_book" size={22} style={{ color: "var(--accent)", marginTop: 2 }} />
            <div className="flex flex-col gap-1 min-w-0">
              <div className="text-[16px] font-bold">編成一本書</div>
              <div className="text-[14px] leading-[1.7]" style={{ color: "var(--ink-3)" }}>
                挑一個長得夠多的領域，排目錄、逐章寫出來。
              </div>
            </div>
          </Link>
          <Link
            href="/write"
            className="flex items-start gap-4 p-5 rounded-2xl transition-shadow hover:shadow-[0_8px_24px_rgba(0,0,0,0.06)]"
            style={{ background: "var(--paper)", border: "1px solid var(--line-2)", color: "var(--ink)", textDecoration: "none" }}
          >
            <Icon name="edit_square" size={22} style={{ color: "var(--accent)", marginTop: 2 }} />
            <div className="flex flex-col gap-1 min-w-0">
              <div className="text-[16px] font-bold">出個題目寫一篇</div>
              <div className="text-[14px] leading-[1.7]" style={{ color: "var(--ink-3)" }}>
                你給題目，從筆記裡找材料，馬上寫成一篇文章。
              </div>
            </div>
          </Link>
        </div>
      </section>

      {toast && (
        <div
          role="status"
          className="fixed bottom-6 left-1/2 -translate-x-1/2 flex items-center gap-2 px-4 py-2.5 rounded-xl text-[13px] z-50"
          style={{ background: "var(--ink)", color: "var(--paper)", boxShadow: "0 8px 24px rgba(0,0,0,0.18)" }}
        >
          <Icon name={toast.ok ? "check_circle" : "info"} size={15} />
          {toast.msg}
        </div>
      )}
    </div>
  );
}
