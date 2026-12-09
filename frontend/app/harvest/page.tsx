"use client";

import { useMemo, useState } from "react";
import { toast } from "@/lib/toast";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { api, type DraftListItem } from "@/lib/api";
import { Capture } from "@/components/home/Capture";
import { SetupBanner } from "@/components/home/SetupBanner";
import { AutoGenCard } from "@/components/home/AutoGenCard";
import { BambooGrove, type GroveTopic } from "@/components/home/BambooGrove";
import { Pips } from "@/components/growth/Pips";
import { useCoachHint } from "@/components/coach/CoachProvider";
import { Icon, type IconName } from "@/components/ui/Icon";
import { parseUTC, formatAgo } from "@/lib/time";
import { subtopicHref } from "@/lib/growth";

/**
 * 收成（首頁）：打開 app 先看「今天長出幾篇」。12/09 改版方向 B（竹節成長）。
 * 頁首下：自動長文章狀態卡（有事才出現）。
 * 主欄：竹林（快長好的子題，一節一則還沒寫進文章的筆記）→ 種下（一行捕捉框）→ 剛長出來／最近收成。
 * 右欄（1008 以上；窄的時候排到主欄下面）：快長好了（8 格進度）、收成之後。
 * 這頁不放吉祥物。實心綠只給一個主要動作，其他用淡綠或中性。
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

function DraftCard({ d, domain }: { d: DraftListItem; domain?: string }) {
  const fresh = daysAgo(d.created_at) < 2;
  return (
    <Link
      href={`/drafts#${d.id}`}
      className={`paper hover-lift harvest-card${fresh ? " is-fresh" : ""}`}
    >
      {domain && (
        <span className="harvest-card-eyebrow">
          {fresh && <span className="harvest-dot" aria-hidden="true" />}
          <span className="truncate">{domain}</span>
        </span>
      )}
      <span className="text-lead font-semibold leading-snug line-clamp-2">{d.title || "（還沒有標題）"}</span>
      {d.preview && (
        <span className="text-base leading-relaxed line-clamp-2" style={{ color: "var(--ap-text-body)" }}>
          {d.preview}
        </span>
      )}
      <span className="mt-auto pt-1 text-sm" style={{ color: "var(--ap-text-2)" }}>
        {fresh && <span className="sr-only">新的。</span>}
        {formatAgo(d.created_at)}・{d.note_count} 則筆記
      </span>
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

  // 文章卡的 eyebrow：草稿 → 領域（用筆記投票歸戶，跨領域的取第一個）
  const { data: draftDomains } = useQuery({
    queryKey: ["leiden-draft-domains"],
    queryFn: () => api.leiden.draftDomains(),
    staleTime: 60_000,
  });

  // 自動長文章的即時狀態：狀態卡與竹林的「正在寫」共用。寫的時候 5 秒看一次，平常 30 秒
  const { data: autoStatus, dataUpdatedAt: autoStatusAt } = useQuery({
    queryKey: ["auto-generation-status"],
    queryFn: () => api.drafts.getAutoGenerationStatus(),
    staleTime: 5_000,
    refetchInterval: (query) =>
      query.state.data?.running || (query.state.data?.now_generating?.length ?? 0) > 0 ? 5_000 : 30_000,
  });

  const domainName = useMemo(() => {
    const names = new Map<number, string>();
    for (const d of knowledgeMap?.domains ?? []) names.set(d.idx, d.name);
    return (draftId: string): string | undefined => {
      const idx = draftDomains?.assignments?.[draftId]?.[0];
      return idx === undefined ? undefined : names.get(idx);
    };
  }, [knowledgeMap, draftDomains]);

  // 照長出來的時間（created_at）排；改過稿不會把舊文章頂上來
  const live = useMemo(
    () =>
      (drafts ?? [])
        .filter((d) => d.status !== "archived")
        .sort((a, b) => parseUTC(b.created_at).getTime() - parseUTC(a.created_at).getTime()),
    [drafts],
  );
  const recent = live.slice(0, 6);

  const todayCount = useMemo(() => live.filter((d) => isToday(d.created_at)).length, [live]);
  const weekCount = useMemo(() => live.filter((d) => daysAgo(d.created_at) < 7).length, [live]);
  const daysSinceLast = live.length > 0 ? Math.floor(daysAgo(live[0].created_at)) : null;

  // 種下框有字時「種下」是實心綠，狀態卡的按鈕要讓開（一頁只留一個實心綠）
  const [captureFilled, setCaptureFilled] = useState(false);

  // 快長好的子題：同領域同名的子題合併成一列（長出頁也這樣合，抽屜用「領域＋名字」定址）。
  // 合併時取「最接近長出文章的那一組」的數字，不加總：自動長文章是一組一組算夠不夠寫，
  // 兩組各 5 則加起來 10 則也不會長出文章，加總會讓竹子看起來熟了卻永遠收不成
  const ripening = useMemo<GroveTopic[]>(() => {
    if (!knowledgeMap) return [];
    const min = knowledgeMap.min_notes;
    const merged = new Map<string, GroveTopic>();
    for (const d of knowledgeMap.domains) {
      for (const s of d.subs) {
        const key = `${d.idx}|${s.name}`;
        const prev = merged.get(key);
        const uncovered = s.total - s.covered;
        if (prev) prev.uncovered = Math.max(prev.uncovered, uncovered);
        else merged.set(key, { key, name: s.name, domain: d.name, domainIdx: d.idx, uncovered });
      }
    }
    // 差一半以內才算「快」；已經寫得差不多的（未寫進文章的少）不列。
    // 夠寫一篇的排前面（未寫進的越多越前），其次是越接近門檻的
    return Array.from(merged.values())
      .filter((r) => r.uncovered >= Math.ceil(min / 2))
      .sort((a, b) => {
        const ra = a.uncovered >= min, rb = b.uncovered >= min;
        if (ra !== rb) return ra ? -1 : 1;
        return b.uncovered - a.uncovered;
      })
      .slice(0, 7);
  }, [knowledgeMap]);

  useCoachHint("hint.ripening", ripening.length > 0);

  const headline = draftsLoading
    ? "看看今天長出什麼"
    : todayCount > 0
      ? `今天長出 ${todayCount} 篇`
      : weekCount > 0
        ? `這週長出 ${weekCount} 篇`
        : daysSinceLast !== null
          ? `最近 ${daysSinceLast} 天沒有長出新文章`
          : "還沒長出文章";

  const hasFresh = weekCount > 0;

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

      <div className="flex flex-col gap-6">
        <AutoGenCard status={autoStatus} minNotes={minNotes} fetchedAt={autoStatusAt} yieldPrimary={captureFilled} />

        <div className="grid gap-6 items-start nav:grid-cols-[minmax(0,1fr)_300px]">
          <div className="flex flex-col gap-6 min-w-0">
            <BambooGrove topics={ripening} minNotes={minNotes} nowGenerating={autoStatus?.now_generating ?? []} />

            <section aria-label="種下一則筆記" className="flex flex-col gap-3">
              <SetupBanner />
              <div data-coach="home.capture">
                <Capture
                  onToast={(msg, ok = true) => toast(msg, { tone: ok ? "ok" : "error" })}
                  onFilledChange={setCaptureFilled}
                />
              </div>
            </section>

            <section className="flex flex-col gap-3" aria-labelledby="harvest-recent-title">
              <div className="flex items-baseline gap-3 flex-wrap">
                <h2 id="harvest-recent-title" className="section-title">{hasFresh || draftsLoading ? "剛長出來" : "最近收成"}</h2>
                {!draftsLoading && !hasFresh && daysSinceLast !== null && (
                  <span className="text-sm" style={{ color: "var(--ap-text-2)" }}>
                    最後一篇是 {daysSinceLast} 天前
                  </span>
                )}
              </div>
              {draftsLoading ? (
                <div className="harvest-cards">
                  {[0, 1, 2, 3].map((i) => (
                    <div key={i} className="paper shimmer h-[148px]" />
                  ))}
                </div>
              ) : recent.length === 0 ? (
                <div className="paper p-8 text-center" style={{ borderStyle: "dashed" }}>
                  <Icon name="harvest" size={24} style={{ color: "var(--ap-text-2)" }} />
                  <div className="mt-3 text-lead font-semibold">還在土裡</div>
                  <div className="mt-1 text-base leading-relaxed" style={{ color: "var(--ap-text-2)" }}>
                    丟幾則同一個主題的筆記進來，主題夠熟，文章就會自己冒出來。
                  </div>
                </div>
              ) : (
                <div className="harvest-cards">
                  {recent.map((d) => <DraftCard key={d.id} d={d} domain={domainName(d.id)} />)}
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
                  {ripening.slice(0, 5).map((c, i, arr) => {
                    const ripe = c.uncovered >= minNotes;
                    return (
                      <Link
                        key={c.key}
                        href={subtopicHref(c.domainIdx, c.name)}
                        className="row flex flex-col gap-1.5 px-4 py-3"
                        style={{
                          borderBottom: i < arr.length - 1 ? "1px solid var(--ap-sep-soft)" : "none",
                          color: "var(--ap-text)",
                          textDecoration: "none",
                        }}
                      >
                        <span className="text-lead font-medium truncate">{c.name}</span>
                        <span className="flex items-center gap-2 min-w-0">
                          <span className="text-sm truncate flex-1 min-w-0" style={{ color: "var(--ap-text-2)" }}>
                            {c.domain}
                          </span>
                          <Pips filled={c.uncovered} total={minNotes} />
                          <span
                            className="text-sm shrink-0 text-right"
                            style={{
                              width: 44,
                              color: ripe ? "var(--ap-accent-text)" : "var(--ap-text-2)",
                              fontWeight: ripe ? 600 : 400,
                            }}
                          >
                            {ripe ? "夠寫了" : `再 ${minNotes - c.uncovered} 則`}
                          </span>
                        </span>
                      </Link>
                    );
                  })}
                </div>
                <span className="text-sm" style={{ color: "var(--ap-text-2)" }}>
                  格子數的是還沒寫進文章的筆記，滿 {minNotes} 格就會長出一篇。
                </span>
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
    </div>
  );
}
