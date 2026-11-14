"use client";

import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, type MapDomain, type MapSubtopic } from "@/lib/api";
import { Icon } from "@/components/ui/Icon";

/** 同名子題（不同叢集撞名）合併後的一列；parts＝合併了幾個叢集 */
type MergedSub = MapSubtopic & { parts: number };

/** 一列子題：名稱＋已入文/總數＋比例條（綠＝已寫進文章，條長＝領域內相對大小） */
function SubRow({ sub, domainMax, minNotes }: { sub: MergedSub; domainMax: number; minNotes: number }) {
  const width = Math.max(1.5, (sub.total / domainMax) * 100);
  const fillPct = sub.total ? (sub.covered / sub.total) * 100 : 0;
  const mergedNote = sub.parts > 1 ? `（${sub.parts} 個同名子題合併顯示）` : "";
  const tip = sub.eligible
    ? `${sub.name}：${sub.covered}/${sub.total} 則已寫進文章${mergedNote}`
    : `${sub.name}：${sub.total} 則，未達 ${minNotes} 則門檻，不生成文章${mergedNote}`;
  return (
    <div
      title={tip}
      className="grid items-center gap-2 py-[3px] rounded-md"
      style={{
        gridTemplateColumns: "minmax(0,1fr) 62px 38%",
        opacity: sub.eligible ? 1 : 0.45,
      }}
    >
      <span className="text-sm overflow-hidden text-ellipsis whitespace-nowrap">{sub.name}</span>
      <span className="text-right text-xs" style={{ fontVariantNumeric: "tabular-nums" }}>
        {sub.covered}
        <span style={{ color: "var(--ap-text-3)" }}>/{sub.total}</span>
      </span>
      <span className="block h-2 rounded-full overflow-hidden justify-self-start meter"
        role="progressbar" aria-valuemin={0} aria-valuemax={sub.total} aria-valuenow={sub.covered}
        aria-label={`${sub.name}：${sub.total} 則裡 ${sub.covered} 則已寫進文章`}
        style={{ width: `${width}%`, minWidth: 3, background: "var(--ap-fill)" }}>
        <span className="block h-full rounded-full meter-fill"
          style={{ width: `${fillPct}%`, background: "var(--ap-accent)" }} />
      </span>
    </div>
  );
}

function DomainCard({ domain, minNotes, draftCount }: { domain: MapDomain; minNotes: number; draftCount?: number }) {
  // 同名子題（不同叢集撞名）合併成一列，畫面上才不會出現三個「教育如何誤解寫作本質」看起來像 bug
  const byName = new Map<string, MergedSub>();
  for (const s of domain.subs) {
    const cur = byName.get(s.name);
    if (cur) {
      cur.total += s.total;
      cur.covered += s.covered;
      cur.eligible = cur.eligible || s.eligible;
      cur.parts += 1;
    } else {
      byName.set(s.name, { ...s, parts: 1 });
    }
  }
  const merged = Array.from(byName.values());
  // 未達門檻的長尾收起來：每張卡下半排一串「6 則、4 則、3 則⋯」是噪音
  const bigSubs = merged.filter((s) => s.eligible).sort((a, b) => b.total - a.total);
  const smallSubs = merged.filter((s) => !s.eligible).sort((a, b) => b.total - a.total);
  const smallTotal = smallSubs.reduce((n, s) => n + s.total, 0);
  const domainMax = Math.max(...merged.map((s) => s.total), 1);
  const pct = domain.total ? Math.round((domain.covered / domain.total) * 100) : 0;
  return (
    <section className="paper rounded-2xl px-4 py-3.5 flex flex-col">
      <header className="flex items-baseline justify-between gap-2 mb-2">
        <h2 className="text-base font-medium m-0" style={{ color: "var(--ap-text)" }}>{domain.name}</h2>
        <span className="text-xs whitespace-nowrap" style={{ color: "var(--ap-text-3)", fontVariantNumeric: "tabular-nums" }}>
          {domain.total} 則・{merged.length} 子題・{pct}% 已入文
        </span>
      </header>
      <div className="flex-1">
        {bigSubs.map((s) => (
          <SubRow key={s.idx} sub={s} domainMax={domainMax} minNotes={minNotes} />
        ))}
        {smallSubs.length > 0 && (
          <details className="mt-1">
            <summary
              className="text-xs cursor-pointer select-none py-1 list-none flex items-center gap-1"
              style={{ color: "var(--ap-text-3)" }}
            >
              <Icon name="unfold_more" style={{ fontSize: 13 }} />
              另有 {smallSubs.length} 個小子題（共 {smallTotal} 則）未達 {minNotes} 則門檻
            </summary>
            {smallSubs.map((s) => (
              <SubRow key={s.idx} sub={s} domainMax={domainMax} minNotes={minNotes} />
            ))}
          </details>
        )}
      </div>
      {(draftCount ?? 0) > 0 && (
        <a
          href={`/drafts?domain=${domain.idx}`}
          className="mt-2.5 pt-2.5 flex items-center gap-1.5 text-sm font-medium transition-colors hover-lift"
          style={{ color: "var(--ap-accent-text)", textDecoration: "none", borderTop: "1px solid var(--ap-sep-soft)" }}
        >
          <Icon name="article" filled style={{ fontSize: 14 }} />
          看這個領域的 {draftCount} 篇文章
          <Icon name="arrow_forward" className="ml-auto" filled style={{ fontSize: 13, opacity: 0.6 }} />
        </a>
      )}
    </section>
  );
}

function Stat({ value, label }: { value: string; label: string }) {
  return (
    <div className="paper rounded-xl px-4 py-2.5" style={{ minWidth: 118 }}>
      <div className="font-semibold" style={{ fontSize: "var(--fs-title)", fontVariantNumeric: "tabular-nums" }}>{value}</div>
      <div className="text-sm" style={{ color: "var(--ap-text-2)" }}>{label}</div>
    </div>
  );
}

export default function MapPage() {
  const { data, isLoading } = useQuery({
    queryKey: ["leiden-map"],
    queryFn: () => api.leiden.map(),
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  });

  // 每個領域有幾篇草稿（卡片底部入口用）；失敗只是不顯示入口，不影響地圖
  const { data: draftDomains } = useQuery({
    queryKey: ["leiden-draft-domains"],
    queryFn: () => api.leiden.draftDomains(),
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  });
  const draftCounts = useMemo(() => {
    const m = new Map<number, number>();
    for (const d of draftDomains?.domains ?? []) m.set(d.idx, d.drafts);
    return m;
  }, [draftDomains]);

  return (
    <div className="min-h-screen overflow-y-auto" style={{ background: "var(--ap-bg)" }}>
      <div className="max-w-[1180px] mx-auto px-7 pt-9 pb-16">
        <h1 className="page-title mb-1">長出</h1>
        <p className="text-sm mb-5" style={{ color: "var(--ap-text-2)" }}>
          每張卡是一個領域，每列是一個子題；綠色是已寫進文章的筆記比例，條長是子題在領域內的相對大小
        </p>

        {isLoading || !data ? (
          <div className="grid gap-3.5" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(340px, 1fr))" }}>
            {Array.from({ length: 6 }).map((_, i) => (
              <div key={i} className="shimmer rounded-2xl" style={{ height: 180 }} />
            ))}
          </div>
        ) : (
          <>
            <div className="flex gap-3 flex-wrap mb-4">
              <Stat value={data.notes_total.toLocaleString()} label="地圖內筆記" />
              <Stat value={String(data.domains.length)} label="領域" />
              <Stat value={String(data.domains.reduce((n, d) => n + d.subs.length, 0))} label="子題" />
              <Stat
                value={data.covered_total.toLocaleString()}
                label={`已寫進文章（${data.notes_total ? Math.round((data.covered_total / data.notes_total) * 100) : 0}%）`}
              />
            </div>

            {data.unassigned_ready > 0 && (
              <p className="text-sm mb-4 rounded-lg px-3 py-2"
                style={{ background: "var(--ap-fill)", color: "var(--ap-text-body)" }}>
                另有 {data.unassigned_ready.toLocaleString()} 則筆記還沒進地圖，啟動與每週維護會自動收編（收編後領域會重新洗牌）
              </p>
            )}

            <div className="flex gap-4 flex-wrap items-center mb-5 text-sm" style={{ color: "var(--ap-text-2)" }}>
              <span><span className="inline-block w-3.5 h-2 rounded-full mr-1.5 align-[1px]" style={{ background: "var(--ap-accent)" }} />已寫進文章</span>
              <span><span className="inline-block w-3.5 h-2 rounded-full mr-1.5 align-[1px]" style={{ background: "var(--ap-fill)", outline: "1px solid var(--ap-sep-soft)" }} />還沒入文</span>
              <span><span className="inline-block w-3.5 h-2 rounded-full mr-1.5 align-[1px] opacity-45" style={{ background: "var(--ap-fill)", outline: "1px solid var(--ap-sep-soft)" }} />未達 {data.min_notes} 則門檻（不生成）</span>
            </div>

            <div className="grid gap-3.5" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(340px, 1fr))" }}>
              {data.domains.map((d) => (
                <DomainCard key={d.idx} domain={d} minNotes={data.min_notes} draftCount={draftCounts.get(d.idx)} />
              ))}
            </div>

            <p className="text-sm mt-6" style={{ color: "var(--ap-text-3)" }}>
              快照時間 {new Date(data.generated_at).toLocaleString()}・地圖由 Leiden 分群產生，每則筆記只屬於一個子題
            </p>
          </>
        )}
      </div>
    </div>
  );
}
