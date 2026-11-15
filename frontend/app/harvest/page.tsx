"use client";

import { useMemo } from "react";
import { toast } from "@/lib/toast";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { api, type DraftListItem } from "@/lib/api";
import { Capture } from "@/components/home/Capture";
import { SetupBanner } from "@/components/home/SetupBanner";
import { useCoachHint } from "@/components/coach/CoachProvider";
import { Icon, type IconName } from "@/components/ui/Icon";
import { parseUTC, formatAgo } from "@/lib/time";

/**
 * 收成（首頁）：打開 app 先看「今天長出幾篇」。
 * 主欄：種下（萬能輸入）→ 剛長出來（最近的文章）。
 * 右欄（1008 以上；窄的時候排到主欄下面）：快長好了（還沒寫進文章的筆記快夠寫一篇的子題）、收成之後。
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
      className="paper hover-lift flex flex-col gap-2 p-4"
      style={{ color: "var(--ap-text)", textDecoration: "none" }}
    >
      <div className="flex items-center gap-2 text-xs" style={{ color: "var(--ap-text-2)" }}>
        {fresh && <span className="chip chip-accent">新</span>}
        {domain && <span className="truncate">{domain}</span>}
        <span className="ml-auto shrink-0">{formatAgo(d.updated_at)}</span>
      </div>
      <div className="text-lg font-semibold leading-snug">{d.title || "（還沒有標題）"}</div>
      {d.preview && (
        <div className="text-base leading-relaxed line-clamp-2" style={{ color: "var(--ap-text-2)" }}>
          {d.preview}
        </div>
      )}
      <div className="mt-auto pt-1 text-xs" style={{ color: "var(--ap-text-2)" }}>
        {d.note_count} 則筆記
      </div>
    </Link>
  );
}

/** 右欄的一列捷徑：圖示、名字、一句說明 */
function NextStep({ href, icon, title, hint }: { href: string; icon: IconName; title: string; hint: string }) {
  return (
    <Link href={href} className="row flex items-start gap-3 px-4 py-3" style={{ color: "var(--ap-text)", textDecoration: "none" }}>
      <Icon name={icon} size={16} style={{ color: "var(--ap-accent-text)", marginTop: 2 }} />
      <div className="flex flex-col gap-0.5 min-w-0">
        <div className="text-base font-medium">{title}</div>
        <div className="text-sm leading-normal" style={{ color: "var(--ap-text-2)" }}>{hint}</div>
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

  useCoachHint("hint.ripening", ripening.length > 0);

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
    <div className="page">
      <header className="page-head">
        <h1 className="page-title">{headline}</h1>
        <span className="text-sm" style={{ color: "var(--ap-text-2)" }}>{todayLabel()}</span>
        <Link href="/drafts" className="btn btn-ghost ml-auto">
          <Icon name="article" size={16} />
          所有文章
        </Link>
      </header>

      <div className="grid gap-6 items-start nav:grid-cols-[minmax(0,1fr)_300px]">
        <div className="flex flex-col gap-6 min-w-0">
          <section aria-label="種下一則筆記" className="flex flex-col gap-3">
            <SetupBanner />
            <div data-coach="home.capture">
              <Capture onToast={(msg, ok = true) => toast(msg, { tone: ok ? "ok" : "error" })} />
            </div>
          </section>

          <section className="flex flex-col gap-3">
            <h2 className="section-title">剛長出來</h2>
            {draftsLoading ? (
              <div className="grid gap-3" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(240px, 1fr))" }}>
                {[0, 1, 2].map((i) => (
                  <div key={i} className="paper shimmer h-[132px]" />
                ))}
              </div>
            ) : recent.length === 0 ? (
              <div className="paper p-8 text-center" style={{ borderStyle: "dashed" }}>
                <Icon name="sprout" size={24} style={{ color: "var(--ap-accent-text)" }} />
                <div className="mt-3 text-lg font-semibold">還在土裡</div>
                <div className="mt-1 text-base leading-relaxed" style={{ color: "var(--ap-text-2)" }}>
                  丟幾則同一個主題的筆記進來，主題夠熟，文章就會自己冒出來。
                </div>
              </div>
            ) : (
              <div className="grid gap-3" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(240px, 1fr))" }}>
                {recent.map((d) => <DraftCard key={d.id} d={d} />)}
              </div>
            )}
          </section>
        </div>

        <aside className="flex flex-col gap-6 min-w-0">
          {ripening.length > 0 && (
            <section className="flex flex-col gap-3">
              <div className="flex items-center justify-between gap-3">
                <h2 className="section-title">快長好了</h2>
                <Link href="/map" className="btn-link text-sm">看全部主題</Link>
              </div>
              <div className="paper flex flex-col overflow-hidden" data-coach="home.ripening">
                {ripening.map((c, i) => {
                  const pct = Math.round(Math.min(1, c.uncovered / minNotes) * 100);
                  return (
                    <Link
                      key={c.key}
                      href="/map"
                      className="row flex flex-col gap-2 px-4 py-3"
                      style={{
                        borderBottom: i < ripening.length - 1 ? "1px solid var(--ap-sep-soft)" : "none",
                        color: "var(--ap-text)",
                        textDecoration: "none",
                      }}
                    >
                      <div className="flex flex-col gap-0.5 min-w-0">
                        <div className="text-base font-medium truncate">{c.name}</div>
                        <div className="text-sm truncate" style={{ color: "var(--ap-text-2)" }}>
                          {ripenHint(c, minNotes)}
                        </div>
                      </div>
                      <div
                        className="h-1 rounded-full overflow-hidden meter"
                        style={{ background: "var(--ap-fill)" }}
                        role="progressbar"
                        aria-valuemin={0}
                        aria-valuemax={100}
                        aria-valuenow={pct}
                        aria-label={`離夠寫一篇 ${pct}%`}
                      >
                        <div className="h-full rounded-full meter-fill" style={{ width: `${pct}%`, background: "var(--ap-accent)" }} />
                      </div>
                    </Link>
                  );
                })}
              </div>
            </section>
          )}

          <section className="flex flex-col gap-3" aria-label="收成之後">
            <h2 className="section-title">收成之後</h2>
            <div className="paper flex flex-col overflow-hidden">
              <NextStep href="/books" icon="menu_book" title="編成一本書" hint="挑一個長得夠多的領域，排目錄、逐章寫出來。" />
              <div style={{ height: 1, background: "var(--ap-sep-soft)" }} />
              <NextStep href="/write" icon="edit_square" title="出個題目寫一篇" hint="你給題目，從筆記裡找材料，馬上寫成一篇文章。" />
            </div>
          </section>
        </aside>
      </div>
    </div>
  );
}
