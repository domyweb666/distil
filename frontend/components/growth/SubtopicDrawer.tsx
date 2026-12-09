"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { useEscape } from "@/lib/escapeStack";
import { formatAgo } from "@/lib/time";
import { Icon } from "@/components/ui/Icon";
import { Pips } from "@/components/growth/Pips";
import { STAGE_LABEL, stageOf } from "@/lib/growth";

/** 筆記清單先放這麼多則，其餘按「看全部」再展開（大子題一百多則） */
const NOTE_PREVIEW = 20;

/**
 * 長出頁右側的子題抽屜：這個子題裡的筆記（綠點＝還沒寫進文章）、長出的文章、種一則。
 * 不是模態：抽屜開著時左邊清單照樣能點，點別列就換內容。
 * 焦點：每次換子題都移進抽屜標題；關掉時還給打開它的那一列。
 */
export function SubtopicDrawer({
  domainIdx,
  name,
  domainName,
  onClose,
  onOpenNote,
}: {
  domainIdx: number;
  name: string;
  /** 地圖已經知道的領域名，資料回來前先拿來顯示 */
  domainName?: string;
  onClose: () => void;
  onOpenNote: (id: string) => void;
}) {
  const panelRef = useRef<HTMLElement>(null);
  const titleRef = useRef<HTMLHeadingElement>(null);
  const openerRef = useRef<HTMLElement | null>(null);
  const [showAll, setShowAll] = useState(false);

  const { data, isLoading, isError, refetch, isFetching } = useQuery({
    queryKey: ["leiden-subtopic", domainIdx, name],
    queryFn: () => api.leiden.subtopic(domainIdx, name),
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  });

  useEscape(true, onClose);

  // 換子題：記住是誰打開的（抽屜外的元素），焦點移進抽屜
  useEffect(() => {
    setShowAll(false);
    const active = document.activeElement as HTMLElement | null;
    if (active && active !== document.body && !panelRef.current?.contains(active)) {
      openerRef.current = active;
    }
    titleRef.current?.focus({ preventScroll: true });
  }, [domainIdx, name]);

  // 關掉（卸載）時焦點還回去
  useEffect(() => {
    return () => {
      const opener = openerRef.current;
      if (opener && document.contains(opener)) opener.focus({ preventScroll: true });
    };
  }, []);

  const shownDomain = data?.domain.name ?? domainName ?? "";
  const shownName = data?.found ? data.name : name;
  const min = data?.min_notes ?? 8;
  const notes = data?.notes ?? [];
  const visibleNotes = showAll ? notes : notes.slice(0, NOTE_PREVIEW);

  return (
    <aside
      ref={panelRef}
      className="map-drawer"
      role="dialog"
      aria-modal="false"
      aria-labelledby="map-drawer-title"
    >
      <div className="map-drawer-head">
        <div className="map-drawer-eyebrow-row">
          <span className="map-drawer-eyebrow">
            {shownDomain && <>{shownDomain}<span aria-hidden="true"> › </span></>}
            子題
          </span>
          <button type="button" className="btn-icon btn-icon-sm" onClick={onClose} aria-label="關閉子題抽屜">
            <Icon name="close" size={14} />
          </button>
        </div>
        <h2 id="map-drawer-title" ref={titleRef} tabIndex={-1} className="map-drawer-title">
          {shownName}
        </h2>

        {isLoading ? (
          <div className="map-drawer-skel shimmer" style={{ height: 52 }} />
        ) : data?.found ? (
          <div className="map-drawer-progress">
            <Pips filled={data.uncovered} total={min} size="lg" />
            <p className="map-drawer-progress-text">
              <b>{data.uncovered}</b> 則還沒寫進文章
              {data.uncovered >= min
                ? "，夠寫一篇了"
                : `，再 ${min - data.uncovered} 則就夠寫一篇`}
              <span className={data.uncovered >= min ? "chip chip-accent" : "chip"}>
                {STAGE_LABEL[stageOf(data.uncovered, min)]}
              </span>
            </p>
          </div>
        ) : null}
      </div>

      <div className="map-drawer-body">
        {isLoading ? (
          <div className="flex flex-col gap-2 px-2">
            {Array.from({ length: 6 }).map((_, i) => (
              <div key={i} className="map-drawer-skel shimmer" style={{ height: 32 }} />
            ))}
          </div>
        ) : isError ? (
          <div className="map-drawer-empty">
            <Icon name="warning" size={20} />
            <p>讀不到這個子題的內容。</p>
            <button type="button" className="btn btn-soft btn-sm" onClick={() => refetch()} disabled={isFetching}>
              {isFetching ? "正在重讀" : "再試一次"}
            </button>
          </div>
        ) : data && !data.found ? (
          <div className="map-drawer-empty">
            <Icon name="search_off" size={20} />
            <p>地圖重建過，這個子題已經不在了。</p>
            <p className="map-drawer-empty-sub">筆記都還在，只是被分進別的子題。回左邊清單挑一個看看。</p>
          </div>
        ) : data ? (
          <>
            <section className="map-drawer-section" aria-labelledby="map-drawer-drafts">
              <h3 id="map-drawer-drafts" className="map-drawer-h3">
                長出的文章・{data.drafts.length}
              </h3>
              {data.drafts.length === 0 ? (
                <p className="map-drawer-none">還沒長出文章。</p>
              ) : (
                data.drafts.map((d) =>
                  d.status === "archived" ? (
                    // 舊版：已被新文章取代、文章頁不再列出，所以不給連結；留著是因為它的筆記仍算已寫進文章
                    <div key={d.id} className="map-nrow is-covered">
                      <Icon name="article" size={14} style={{ color: "var(--ap-text-3)" }} />
                      <span className="map-nrow-title">{d.title || "沒有標題的文章"}</span>
                      <span className="map-nrow-meta">舊版，已被新文章取代</span>
                    </div>
                  ) : (
                    <Link key={d.id} href={`/drafts#${d.id}`} className="map-nrow row">
                      <Icon name="article" size={14} style={{ color: "var(--ap-text-2)" }} />
                      <span className="map-nrow-title is-strong">{d.title || "沒有標題的文章"}</span>
                      <span className="map-nrow-meta">{formatAgo(d.created_at)}</span>
                    </Link>
                  )
                )
              )}
            </section>

            <section className="map-drawer-section" aria-labelledby="map-drawer-notes">
              <h3 id="map-drawer-notes" className="map-drawer-h3">
                裡面的筆記・{data.total}
                {data.uncovered > 0 && <span className="map-drawer-h3-hint">綠點是還沒寫進文章的</span>}
              </h3>
              {visibleNotes.map((n) => {
                const label = n.title?.trim() || n.excerpt.slice(0, 60) || "沒有標題的筆記";
                return (
                  <button
                    key={n.id}
                    type="button"
                    className={`map-nrow row${n.covered ? " is-covered" : ""}`}
                    onClick={() => onOpenNote(n.id)}
                    title={n.excerpt || undefined}
                  >
                    <span className={n.covered ? "map-dot-space" : "map-dot"} aria-hidden="true" />
                    <span className="map-nrow-title">{label}</span>
                    {!n.covered && <span className="sr-only">（還沒寫進文章）</span>}
                    <span className="map-nrow-meta">{formatAgo(n.created_at)}</span>
                  </button>
                );
              })}
              {!showAll && notes.length > NOTE_PREVIEW && (
                <button type="button" className="btn btn-ghost btn-sm map-drawer-more" onClick={() => setShowAll(true)}>
                  看全部 {notes.length} 則
                </button>
              )}
            </section>
          </>
        ) : null}
      </div>

      <div className="map-drawer-foot">
        <span className="map-nrow-meta" style={{ marginRight: "auto" }}>Esc 關閉</span>
        {data?.found && (
          <Link href="/notes?focus=capture" className="btn btn-ink">
            <Icon name="add" size={16} />
            替這個子題種一則
          </Link>
        )}
      </div>
    </aside>
  );
}
