"use client";

import { useMemo } from "react";
import { toast } from "@/lib/toast";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { api, type DraftListItem } from "@/lib/api";
import { Capture } from "@/components/home/Capture";
import { SetupBanner } from "@/components/home/SetupBanner";
import { Icon } from "@/components/ui/Icon";
import { parseUTC, formatAgo } from "@/lib/time";

/**
 * 收成（首頁）：打開 app 先看「今天長出幾篇」。
 * 三段：種下（萬能輸入）→ 剛長出來（最近的文章）→ 快長好了（長出頁的子題裡，還沒寫進文章的筆記快夠寫一篇的）。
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

/** 「快長好了」的一列：長出頁地圖裡的一個子題 */
type Ripening = { key: string; name: string; domain: string; uncovered: number };

/** 一句話：跟生成器用同一把尺——還沒寫進文章的筆記 ≥ min_notes 就夠寫一篇 */
function ripenHint(r: Ripening, minNotes: number): string {
  return r.uncovered >= minNotes
    ? `${r.domain} · ${r.uncovered} 則還沒寫進文章，夠寫一篇了`
    : `${r.domain} · 再種 ${minNotes - r.uncovered} 則就夠寫一篇`;
}

function DraftCard({ d }: { d: DraftListItem }) {
  const fresh = daysAgo(d.updated_at) < 2;
  const domain = d.linked_clusters?.[0]?.name;
  return (
    <Link
      href={`/drafts#${d.id}`}
      className="flex flex-col gap-3 p-5 rounded-2xl transition-shadow hover:shadow-[0_8px_24px_rgba(0,0,0,0.06)]"
      style={{ background: "var(--ap-surface)", border: "1px solid var(--ap-sep-soft)", color: "var(--ap-text)", textDecoration: "none" }}
    >
      <div className="flex items-center gap-2 text-sm" style={{ color: "var(--ap-text-2)" }}>
        {fresh && (
          <span className="text-sm font-bold rounded-full px-2.5 py-0.5" style={{ background: "var(--ap-accent-bg)", color: "var(--ap-accent-deep)" }}>
            新
          </span>
        )}
        {domain && <span className="truncate">{domain}</span>}
        <span className="ml-auto shrink-0">{formatAgo(d.updated_at)}</span>
      </div>
      <div className="text-lg font-bold leading-[1.45]">{d.title || "（還沒有標題）"}</div>
      {d.preview && (
        <div className="text-base leading-[1.7] line-clamp-2" style={{ color: "var(--ap-text-body)" }}>
          {d.preview}
        </div>
      )}
      <div className="mt-auto text-sm" style={{ color: "var(--ap-text-2)" }}>
        {d.note_count} 則筆記
      </div>
    </Link>
  );
}

export default function HarvestPage() {
  const { data: drafts, isLoading: draftsLoading } = useQuery({
    queryKey: ["drafts", "article"],
    queryFn: () => api.drafts.listAll("article"),
    staleTime: 30_000,
  });

  // 跟長出頁同一份地圖（Leiden）。以前讀舊叢集的 threshold_progress，
  // 但文章早就全走 Leiden 生成，舊叢集的進度滿了也不會長出東西
  const { data: knowledgeMap } = useQuery({
    queryKey: ["leiden-map"],
    queryFn: () => api.leiden.map(),
    staleTime: 60_000,
  });
  const minNotes = knowledgeMap?.min_notes ?? 8;

  const recent = useMemo(() => {
    if (!drafts) return [];
    return [...drafts]
      .filter((d) => d.status !== "archived")
      .sort((a, b) => parseUTC(b.updated_at).getTime() - parseUTC(a.updated_at).getTime())
      .slice(0, 6);
  }, [drafts]);

  const todayCount = useMemo(() => (drafts ?? []).filter((d) => isToday(d.created_at)).length, [drafts]);
  const weekCount = useMemo(() => (drafts ?? []).filter((d) => daysAgo(d.created_at) < 7).length, [drafts]);

  const ripening = useMemo<Ripening[]>(() => {
    if (!knowledgeMap) return [];
    const min = knowledgeMap.min_notes;
    const rows: Ripening[] = [];
    for (const d of knowledgeMap.domains) {
      for (const s of d.subs) {
        const uncovered = s.total - s.covered;
        // 差一半以內才算「快」；已經寫得差不多的（未寫進文章的少）不列
        if (uncovered < Math.ceil(min / 2)) continue;
        rows.push({ key: `${d.idx}-${s.idx}`, name: s.name, domain: d.name, uncovered });
      }
    }
    // 夠寫一篇的排前面（未寫進的越多越前），其次是越接近門檻的
    return rows
      .sort((a, b) => {
        const ra = a.uncovered >= min, rb = b.uncovered >= min;
        if (ra !== rb) return ra ? -1 : 1;
        return b.uncovered - a.uncovered;
      })
      .slice(0, 5);
  }, [knowledgeMap]);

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
          <div className="text-base" style={{ color: "var(--ap-text-2)" }}>{todayLabel()}</div>
          <h1 className="page-title">{headline}</h1>
        </div>
      </header>

      <section aria-label="種下一則筆記" className="flex flex-col gap-3">
        <SetupBanner />
        <Capture onToast={(msg, ok = true) => toast(msg, { tone: ok ? "ok" : "error" })} />
      </section>

      <section className="flex flex-col gap-4">
        <div className="flex items-baseline justify-between gap-3">
          <h2 className="section-title">剛長出來</h2>
          <Link href="/drafts" className="text-base" style={{ color: "var(--ap-accent-text)" }}>
            所有文章
          </Link>
        </div>
        {draftsLoading ? (
          <div className="grid gap-4" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(260px, 1fr))" }}>
            {[0, 1, 2].map((i) => (
              <div key={i} className="h-[180px] rounded-2xl shimmer" style={{ background: "var(--ap-surface)" }} />
            ))}
          </div>
        ) : recent.length === 0 ? (
          <div className="rounded-2xl p-8 text-center" style={{ background: "var(--ap-surface)", border: "1px dashed var(--ap-border)" }}>
            <Icon name="sprout" size={28} style={{ color: "var(--ap-accent)" }} />
            <div className="mt-3 text-base font-bold">還在土裡</div>
            <div className="mt-1 text-base leading-[1.7]" style={{ color: "var(--ap-text-2)" }}>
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
            <h2 className="section-title">快長好了</h2>
            <Link href="/map" className="text-base" style={{ color: "var(--ap-accent-text)" }}>
              看全部主題
            </Link>
          </div>
          <div className="rounded-2xl flex flex-col" style={{ background: "var(--ap-surface)", border: "1px solid var(--ap-sep-soft)" }}>
            {ripening.map((c, i) => (
              <Link
                key={c.key}
                href="/map"
                className="flex items-center gap-4 px-5 py-4"
                style={{
                  borderBottom: i < ripening.length - 1 ? "1px solid var(--ap-sep-soft)" : "none",
                  color: "var(--ap-text)",
                  textDecoration: "none",
                }}
              >
                <div className="flex-1 min-w-0 flex flex-col gap-1">
                  <div className="text-base font-bold truncate">{c.name}</div>
                  <div className="text-sm truncate" style={{ color: "var(--ap-text-2)" }}>
                    {ripenHint(c, minNotes)}
                  </div>
                </div>
                <div
                  className="w-[88px] mid:w-[160px] h-1.5 rounded-full overflow-hidden shrink-0 meter"
                  style={{ background: "var(--ap-fill)" }}
                  role="progressbar"
                  aria-valuemin={0}
                  aria-valuemax={100}
                  aria-valuenow={Math.round(Math.min(1, c.uncovered / minNotes) * 100)}
                  aria-label={`離夠寫一篇 ${Math.round(Math.min(1, c.uncovered / minNotes) * 100)}%`}
                >
                  <div
                    className="h-full rounded-full meter-fill"
                    style={{
                      width: `${Math.round(Math.min(1, c.uncovered / minNotes) * 100)}%`,
                      background: c.uncovered >= minNotes ? "var(--ap-accent)" : "var(--ap-accent)",
                    }}
                  />
                </div>
              </Link>
            ))}
          </div>
        </section>
      )}

      <section className="flex flex-col gap-4" aria-label="收成之後">
        <h2 className="section-title">收成之後</h2>
        <div className="grid gap-4" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(260px, 1fr))" }}>
          <Link
            href="/books"
            className="flex items-start gap-4 p-5 rounded-2xl transition-shadow hover:shadow-[0_8px_24px_rgba(0,0,0,0.06)]"
            style={{ background: "var(--ap-surface)", border: "1px solid var(--ap-sep-soft)", color: "var(--ap-text)", textDecoration: "none" }}
          >
            <Icon name="menu_book" size={22} style={{ color: "var(--ap-accent-text)", marginTop: 2 }} />
            <div className="flex flex-col gap-1 min-w-0">
              <div className="text-lg font-bold">編成一本書</div>
              <div className="text-base leading-[1.7]" style={{ color: "var(--ap-text-2)" }}>
                挑一個長得夠多的領域，排目錄、逐章寫出來。
              </div>
            </div>
          </Link>
          <Link
            href="/write"
            className="flex items-start gap-4 p-5 rounded-2xl transition-shadow hover:shadow-[0_8px_24px_rgba(0,0,0,0.06)]"
            style={{ background: "var(--ap-surface)", border: "1px solid var(--ap-sep-soft)", color: "var(--ap-text)", textDecoration: "none" }}
          >
            <Icon name="edit_square" size={22} style={{ color: "var(--ap-accent-text)", marginTop: 2 }} />
            <div className="flex flex-col gap-1 min-w-0">
              <div className="text-lg font-bold">出個題目寫一篇</div>
              <div className="text-base leading-[1.7]" style={{ color: "var(--ap-text-2)" }}>
                你給題目，從筆記裡找材料，馬上寫成一篇文章。
              </div>
            </div>
          </Link>
        </div>
      </section>

    </div>
  );
}
