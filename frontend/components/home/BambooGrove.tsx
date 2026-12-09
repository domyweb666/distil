"use client";

import Link from "next/link";
import { stageOf, STAGE_LABEL, subtopicHref } from "@/lib/growth";

/** 竹林裡的一根：長出頁地圖的一個子題（同領域同名的子題已合併） */
export type GroveTopic = {
  key: string;
  name: string;
  domain: string;
  domainIdx: number;
  /** 還沒寫進文章的筆記數（跟生成條件同一把尺） */
  uncovered: number;
};

/** now_generating 的名字可能帶「（1/2）」切塊尾巴，比對前拿掉 */
function bareName(label: string): string {
  return label.replace(/（\d+\/\d+）$/, "");
}

/**
 * 收成頁的竹林：每個快長好的子題一根竹筍，一節是一則還沒寫進文章的筆記，
 * 長滿門檻那麼多節就會收成一篇。正在寫的那根輕輕呼吸。
 */
export function BambooGrove({
  topics, minNotes, nowGenerating,
}: { topics: GroveTopic[]; minNotes: number; nowGenerating: string[] }) {
  if (topics.length === 0) return null;
  const writing = new Set(nowGenerating.map(bareName));

  return (
    <section className="paper grove" aria-labelledby="grove-title">
      <div className="grove-head">
        <h2 id="grove-title" className="section-title">竹林</h2>
        <span className="text-sm" style={{ color: "var(--ap-text-2)" }}>
          一節是一則還沒寫進文章的筆記，長滿 {minNotes} 節就收成一篇
        </span>
        <Link href="/map" className="btn-link text-sm ml-auto">到長出看全部</Link>
      </div>

      <div className="grove-row" style={{ gridTemplateColumns: `repeat(${topics.length}, minmax(0, 1fr))` }}>
        {topics.map((t) => {
          const stage = stageOf(t.uncovered, minNotes);
          const ripe = stage === "ripe";
          const filled = Math.min(t.uncovered, minNotes);
          const isWriting = writing.has(t.name);
          const chip = ripe ? STAGE_LABEL.ripe : `${STAGE_LABEL[stage]}・再 ${minNotes - t.uncovered} 則`;
          return (
            <Link
              key={t.key}
              href={subtopicHref(t.domainIdx, t.name)}
              className={`grove-stalk${ripe ? " is-ripe" : ""}${isWriting ? " is-writing" : ""}`}
              aria-label={`${t.name}，${t.domain}。${chip}，${t.uncovered} 則還沒寫進文章${isWriting ? "，正在寫成文章" : ""}`}
            >
              <span className="grove-status" aria-hidden="true">{isWriting ? "正在寫" : ""}</span>
              <span className="grove-shoot" aria-hidden="true">
                {Array.from({ length: minNotes }, (_, i) => (
                  <i key={i} className={i < filled ? (i === filled - 1 ? "on tip" : "on") : undefined} />
                ))}
              </span>
              <span className="grove-soil" aria-hidden="true" />
              <span className="grove-label" aria-hidden="true">
                <span className={ripe ? "chip chip-accent" : "chip"}>{chip}</span>
                <span className="grove-name">{t.name}</span>
                <span className="grove-domain">{t.domain}</span>
              </span>
            </Link>
          );
        })}
      </div>
    </section>
  );
}
