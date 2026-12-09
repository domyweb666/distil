"use client";

import { Suspense, useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type KnowledgeMap, type MapDomain, type Note } from "@/lib/api";
import { Icon } from "@/components/ui/Icon";
import { Pips } from "@/components/growth/Pips";
import { SubtopicDrawer } from "@/components/growth/SubtopicDrawer";
import { NoteDetailModal } from "@/components/notes/NoteDetailModal";
import { STAGE_LABEL, stageOf } from "@/lib/growth";
import { parseUTC } from "@/lib/time";
import { toast } from "@/lib/toast";

/** 同一領域裡同名的子題（不同叢集撞名）合併成一個；parts＝合併了幾個叢集 */
type MergedSub = {
  key: string;
  domainIdx: number;
  domainName: string;
  name: string;
  total: number;
  covered: number;
  uncovered: number;
  eligible: boolean;
  parts: number;
};

const subKey = (domainIdx: number, name: string) => `${domainIdx}\u0000${name}`;

function mergeSubs(domain: MapDomain): MergedSub[] {
  const byName = new Map<string, MergedSub>();
  for (const s of domain.subs) {
    const cur = byName.get(s.name);
    if (cur) {
      cur.total += s.total;
      cur.covered += s.covered;
      cur.uncovered = cur.total - cur.covered;
      cur.eligible = cur.eligible || s.eligible;
      cur.parts += 1;
    } else {
      byName.set(s.name, {
        key: subKey(domain.idx, s.name),
        domainIdx: domain.idx,
        domainName: domain.name,
        name: s.name,
        total: s.total,
        covered: s.covered,
        uncovered: s.total - s.covered,
        eligible: s.eligible,
        parts: 1,
      });
    }
  }
  return Array.from(byName.values());
}

const fmt = (n: number) => n.toLocaleString();

// ─── 快長好了 ────────────────────────────────────────────────────────────

function RipeRow({ sub, min, selected, onOpen }: {
  sub: MergedSub; min: number; selected: boolean; onOpen: (s: MergedSub) => void;
}) {
  const ripe = sub.uncovered >= min;
  const stage = stageOf(sub.uncovered, min);
  return (
    <button
      type="button"
      className="row map-row map-ripe-row"
      aria-current={selected ? "true" : undefined}
      data-subkey={sub.key}
      onClick={() => onOpen(sub)}
    >
      <span className="map-ripe-main">
        <span className="map-ripe-name">{sub.name}</span>
        <span className="map-ripe-domain">{sub.domainName}</span>
      </span>
      <span className="map-ripe-side">
        <Pips filled={sub.uncovered} total={min} />
        <span className={ripe ? "chip chip-accent" : "chip"}>{STAGE_LABEL[stage]}</span>
        <span className={ripe ? "map-ripe-hint is-ripe" : "map-ripe-hint"}>
          {ripe ? "夠寫一篇了" : `再 ${min - sub.uncovered} 則`}
        </span>
      </span>
    </button>
  );
}

function RipeningList({ data, selectedKey, onOpen, onShowAll }: {
  data: KnowledgeMap; selectedKey: string | null;
  onOpen: (s: MergedSub) => void; onShowAll: () => void;
}) {
  const min = data.min_notes;
  const half = Math.ceil(min / 2);
  const rows = useMemo(() => ripeningOf(data), [data]);

  if (rows.length === 0) {
    return (
      <div className="paper map-empty">
        <Icon name="sprout" size={22} style={{ color: "var(--ap-text-2)" }} />
        <p className="map-empty-title">現在沒有快長好的子題</p>
        <p className="map-empty-sub">
          一個子題累積到 {half} 則還沒寫進文章的筆記，就會出現在這裡；滿 {min} 則就夠寫一篇。
        </p>
        <div className="flex gap-2 justify-center flex-wrap">
          <Link href="/notes?focus=capture" className="btn btn-soft">去種一則</Link>
          <button type="button" className="btn btn-ghost" onClick={onShowAll}>看全部子題</button>
        </div>
      </div>
    );
  }

  return (
    <>
      <p className="map-hint">
        格子數的是還沒寫進文章的筆記，滿 {min} 格就夠寫一篇。點一列看裡面有哪些筆記。
      </p>
      <div className="paper map-ripe-list">
        {rows.map((s) => (
          <RipeRow key={s.key} sub={s} min={min} selected={s.key === selectedKey} onOpen={onOpen} />
        ))}
      </div>
    </>
  );
}

function ripeningOf(data: KnowledgeMap): MergedSub[] {
  const min = data.min_notes;
  const half = Math.ceil(min / 2);
  const rows: MergedSub[] = [];
  for (const d of data.domains) {
    for (const s of mergeSubs(d)) if (s.uncovered >= half) rows.push(s);
  }
  // 夠寫一篇的排前面，其次照還沒寫進文章的筆記數
  return rows.sort((a, b) => {
    const ra = a.uncovered >= min, rb = b.uncovered >= min;
    if (ra !== rb) return ra ? -1 : 1;
    return b.uncovered - a.uncovered || a.name.localeCompare(b.name, "zh-Hant");
  });
}

// ─── 全部 ────────────────────────────────────────────────────────────────

/** 一列子題：長條當整列背景（灰＝已寫進文章、淡綠＝還沒寫的），名字壓在上面、不截斷 */
function BarRow({ sub, domainMax, min, selected, onOpen }: {
  sub: MergedSub; domainMax: number; min: number; selected: boolean; onOpen: (s: MergedSub) => void;
}) {
  const ripe = sub.uncovered >= min;
  const width = Math.max(2, (sub.total / domainMax) * 100);
  const merged = sub.parts > 1 ? `，由 ${sub.parts} 個同名子題合併` : "";
  const label = `${sub.name}：${sub.total} 則，${sub.covered} 則已寫進文章，${sub.uncovered} 則還沒寫${merged}`;
  return (
    <button
      type="button"
      className="row map-row map-bar-row"
      aria-current={selected ? "true" : undefined}
      aria-label={label}
      title={label}
      data-subkey={sub.key}
      onClick={() => onOpen(sub)}
    >
      <span className="map-bar" style={{ width: `${width}%` }} aria-hidden="true">
        {sub.covered > 0 && <span className="map-bar-covered" style={{ flexGrow: sub.covered }} />}
        {sub.uncovered > 0 && <span className="map-bar-new" style={{ flexGrow: sub.uncovered }} />}
      </span>
      <span className={ripe ? "map-bar-name is-ripe" : "map-bar-name"}>{sub.name}</span>
      <span className={ripe ? "map-bar-count is-ripe" : "map-bar-count"} aria-hidden="true">
        {sub.uncovered > 0 && <span className="map-dot" />}
        {ripe ? "夠寫一篇了" : `${sub.total} 則`}
      </span>
    </button>
  );
}

/** 未達門檻的小子題：只有名字和 8 格 */
function SmallRow({ sub, min, selected, onOpen }: {
  sub: MergedSub; min: number; selected: boolean; onOpen: (s: MergedSub) => void;
}) {
  return (
    <button
      type="button"
      className="row map-row map-small-row"
      aria-current={selected ? "true" : undefined}
      data-subkey={sub.key}
      onClick={() => onOpen(sub)}
    >
      <span className="map-small-name">{sub.name}</span>
      <Pips filled={sub.uncovered} total={min}
        label={`${sub.total} 則，${sub.uncovered} 則還沒寫進文章`} />
    </button>
  );
}

function DomainCard({ domain, min, draftCount, selectedKey, onOpen }: {
  domain: MapDomain; min: number; draftCount?: number;
  selectedKey: string | null; onOpen: (s: MergedSub) => void;
}) {
  const merged = useMemo(() => mergeSubs(domain), [domain]);
  // 未達門檻的長尾收起來：每張卡下半排一串「6 則、4 則、3 則⋯」是噪音
  const bigSubs = merged.filter((s) => s.eligible).sort((a, b) => b.total - a.total);
  const smallSubs = merged.filter((s) => !s.eligible).sort((a, b) => b.total - a.total);
  const smallTotal = smallSubs.reduce((n, s) => n + s.total, 0);
  const domainMax = Math.max(...merged.map((s) => s.total), 1);
  const pct = domain.total ? Math.round((domain.covered / domain.total) * 100) : 0;
  const smallHasSelected = smallSubs.some((s) => s.key === selectedKey);
  // 收合狀態自己管：選到裡面的子題就打開，但選取離開時不收起來（使用者自己展開的要留著，
  // 抽屜關掉時焦點才還得回裡面那一列）。手動開合由 onToggle 同步回來。
  const [smallOpen, setSmallOpen] = useState(smallHasSelected);
  useEffect(() => {
    if (smallHasSelected) setSmallOpen(true);
  }, [smallHasSelected]);

  return (
    <section className="paper map-domain">
      <header className="map-domain-head">
        <h2 className="map-domain-name">{domain.name}</h2>
        <span className="map-domain-meta">{merged.length} 個子題・{pct}% 已寫進文章</span>
        {(draftCount ?? 0) > 0 && (
          <Link href={`/drafts?domain=${domain.idx}`} className="map-domain-link">
            {draftCount} 篇文章
          </Link>
        )}
      </header>
      <div className="map-domain-rows">
        {bigSubs.map((s) => (
          <BarRow key={s.key} sub={s} domainMax={domainMax} min={min}
            selected={s.key === selectedKey} onOpen={onOpen} />
        ))}
        {bigSubs.length === 0 && (
          <p className="map-hint" style={{ padding: "4px 10px" }}>這個領域的子題都還沒滿 {min} 則。</p>
        )}
      </div>
      {smallSubs.length > 0 && (
        <details className="map-small" open={smallOpen}
          onToggle={(e) => setSmallOpen(e.currentTarget.open)}>
          <summary className="map-small-summary">
            <Icon name="unfold_more" size={13} />
            還沒滿 {min} 則的小子題・{smallSubs.length} 個（共 {fmt(smallTotal)} 則）
          </summary>
          <div className="map-domain-rows">
            {smallSubs.map((s) => (
              <SmallRow key={s.key} sub={s} min={min} selected={s.key === selectedKey} onOpen={onOpen} />
            ))}
          </div>
        </details>
      )}
    </section>
  );
}

// ─── 頁面 ────────────────────────────────────────────────────────────────

function MapSkeleton({ view }: { view: "ripe" | "all" }) {
  if (view === "ripe") {
    return (
      <div className="paper map-ripe-list" aria-busy="true" aria-label="讀取中">
        {Array.from({ length: 6 }).map((_, i) => (
          <div key={i} className="map-skel-row">
            <span className="shimmer map-skel" style={{ width: `${40 + ((i * 17) % 30)}%`, height: 14 }} />
            <span className="shimmer map-skel" style={{ width: 120, height: 10 }} />
          </div>
        ))}
      </div>
    );
  }
  return (
    <div className="map-grid" aria-busy="true" aria-label="讀取中">
      {Array.from({ length: 4 }).map((_, i) => (
        <div key={i} className="paper map-domain">
          <span className="shimmer map-skel" style={{ width: "45%", height: 16, marginBottom: 12 }} />
          {Array.from({ length: 6 }).map((_, j) => (
            <span key={j} className="shimmer map-skel"
              style={{ width: `${90 - j * 12}%`, height: 24, marginBottom: 6 }} />
          ))}
        </div>
      ))}
    </div>
  );
}

function MapPageInner() {
  const router = useRouter();
  const params = useSearchParams();
  const view: "ripe" | "all" = params.get("view") === "all" ? "all" : "ripe";
  const dParam = params.get("d");
  const sParam = params.get("s");
  const selDomain = dParam !== null && dParam !== "" && Number.isFinite(Number(dParam)) ? Number(dParam) : null;
  const selName = selDomain !== null && sParam ? sParam : null;
  const selectedKey = selDomain !== null && selName ? subKey(selDomain, selName) : null;

  const [openNote, setOpenNote] = useState<Note | null>(null);
  const qc = useQueryClient();

  /** 筆記改過或刪掉後，抽屜和地圖的數字要重抓（筆記詳情只會刷新筆記自己的快取） */
  const refreshMap = useCallback(() => {
    qc.invalidateQueries({ queryKey: ["leiden-subtopic"] });
    qc.invalidateQueries({ queryKey: ["leiden-map"] });
  }, [qc]);

  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ["leiden-map"],
    queryFn: () => api.leiden.map(),
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  });

  // 每個領域有幾篇文章（卡片右上入口用）；失敗只是不顯示入口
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

  const counts = useMemo(() => {
    if (!data) return null;
    const subs = data.domains.reduce((n, d) => n + mergeSubs(d).length, 0);
    return { subs, ripening: ripeningOf(data).length };
  }, [data]);

  /** 改網址參數（view、d、s），不捲動、不留歷史 */
  const setParams = useCallback((patch: Record<string, string | null>) => {
    const q = new URLSearchParams(params.toString());
    for (const [k, v] of Object.entries(patch)) {
      if (v === null) q.delete(k);
      else q.set(k, v);
    }
    const qs = q.toString();
    router.replace(qs ? `/map?${qs}` : "/map", { scroll: false });
  }, [params, router]);

  const openSub = useCallback((s: MergedSub) => {
    setParams({ d: String(s.domainIdx), s: s.name });
  }, [setParams]);
  const closeDrawer = useCallback(() => setParams({ d: null, s: null }), [setParams]);
  const setView = (v: "ripe" | "all") => setParams({ view: v === "all" ? "all" : null });

  // 開筆記前抓全文（照 /notes 的慣例：清單只有摘錄）
  const openNoteById = useCallback((id: string) => {
    api.notes.get(id).then(setOpenNote).catch(() => {
      // 多半是剛被刪掉、清單還是舊的：提示一聲並重抓
      toast("打不開這則筆記，可能已經刪掉了。清單重新整理過了。", { tone: "info" });
      refreshMap();
    });
  }, [refreshMap]);

  // 關掉筆記時重抓一次；刪除要等 6 秒復原期過了才真的刪，所以稍後再抓一次
  const closeNote = useCallback(() => {
    setOpenNote(null);
    refreshMap();
    window.setTimeout(refreshMap, 7000);
  }, [refreshMap]);

  const drawerDomainName = selDomain !== null
    ? data?.domains.find((d) => d.idx === selDomain)?.name
    : undefined;
  const drawerOpen = selDomain !== null && !!selName;

  return (
    <div className="map-page" data-drawer={drawerOpen ? "open" : undefined}>
      <div className="page">
        <div className="map-head">
          <h1 className="page-title">長出</h1>
          {data ? (
            <p className="map-summary">
              <b>{fmt(data.notes_total)}</b> 則筆記長成 <b>{fmt(data.domains.length)}</b> 個領域、
              <b>{fmt(counts?.subs ?? 0)}</b> 個子題，其中 <b>{fmt(data.covered_total)}</b> 則已經寫進文章。
            </p>
          ) : isLoading ? (
            <span className="shimmer map-skel" style={{ width: 360, maxWidth: "100%", height: 16 }} />
          ) : null}
        </div>

        <div className="map-toolbar">
          <div className="seg" role="group" aria-label="要看哪些子題">
            <button type="button" className="seg-item" aria-pressed={view === "ripe"} onClick={() => setView("ripe")}>
              快長好了{counts ? <span className="map-seg-count">{counts.ripening}</span> : null}
            </button>
            <button type="button" className="seg-item" aria-pressed={view === "all"} onClick={() => setView("all")}>
              全部{counts ? <span className="map-seg-count">{fmt(counts.subs)}</span> : null}
            </button>
          </div>
          {view === "all" && (
            <span className="map-legend" aria-label="圖例">
              <span><i className="map-swatch is-covered" />已寫進文章</span>
              <span><i className="map-swatch is-new" />還沒寫的新素材</span>
              <span className="map-legend-note">長度是子題在領域裡的相對大小</span>
            </span>
          )}
        </div>

        {data && data.unassigned_ready > 0 && (
          <p className="map-notice">
            另有 {fmt(data.unassigned_ready)} 則筆記還沒排進地圖。下次整理地圖時會自動放進去，領域可能跟著重排。
          </p>
        )}

        {isError && !data ? (
          <div className="paper map-empty">
            <Icon name="warning" size={22} style={{ color: "var(--ap-text-2)" }} />
            <p className="map-empty-title">地圖讀不出來</p>
            <p className="map-empty-sub">可能是後端還沒開好，等幾秒再試一次。</p>
            <button type="button" className="btn btn-soft" onClick={() => refetch()}>再試一次</button>
          </div>
        ) : !data ? (
          <MapSkeleton view={view} />
        ) : data.domains.length === 0 ? (
          <div className="paper map-empty">
            <Icon name="sprout" size={22} style={{ color: "var(--ap-text-2)" }} />
            <p className="map-empty-title">地圖還是空的</p>
            <p className="map-empty-sub">筆記多起來以後，系統會把它們分成領域和子題，畫在這裡。</p>
            <Link href="/notes?focus=capture" className="btn btn-soft">去種一則</Link>
          </div>
        ) : view === "ripe" ? (
          <RipeningList data={data} selectedKey={selectedKey} onOpen={openSub} onShowAll={() => setView("all")} />
        ) : (
          <div className="map-grid">
            {data.domains.map((d) => (
              <DomainCard key={d.idx} domain={d} min={data.min_notes} draftCount={draftCounts.get(d.idx)}
                selectedKey={selectedKey} onOpen={openSub} />
            ))}
          </div>
        )}

        {data && data.domains.length > 0 && (
          <p className="map-foot">
            地圖更新於 {parseUTC(data.generated_at).toLocaleString()}。系統照筆記內容自動分組，每則筆記只會放在一個子題裡。
          </p>
        )}
      </div>

      {drawerOpen && (
        <SubtopicDrawer
          domainIdx={selDomain!}
          name={selName!}
          domainName={drawerDomainName}
          onClose={closeDrawer}
          onOpenNote={openNoteById}
        />
      )}

      {openNote && (
        <NoteDetailModal
          note={openNote}
          onClose={closeNote}
          onOpenRelated={openNoteById}
        />
      )}
    </div>
  );
}

export default function MapPage() {
  return (
    <Suspense fallback={null}>
      <MapPageInner />
    </Suspense>
  );
}
