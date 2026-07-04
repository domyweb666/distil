"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";

export function AIInsightStrip() {
  const { data: gaps } = useQuery({
    queryKey: ["drafts", "gap"],
    queryFn: () => api.drafts.listAll("gap"),
    staleTime: 60_000,
  });
  const { data: contras } = useQuery({
    queryKey: ["drafts", "contradiction"],
    queryFn: () => api.drafts.listAll("contradiction"),
    staleTime: 60_000,
  });

  const gap = gaps?.[0];
  const contra = contras?.[0];

  if (!gap && !contra) return null;

  return (
    <section className="mb-20">
      <div className="rule-h mb-8">
        <span
          className="font-mono text-[11px] uppercase tracking-[0.2em]"
          style={{ color: "var(--ink-3)" }}
        >
          02
        </span>
        <h2 className="font-serif font-medium" style={{ fontSize: 22 }}>
          AI 為你找到的
        </h2>
        <div className="line" />
      </div>

      <div className="grid gap-5" style={{ gridTemplateColumns: "1fr 1fr" }}>
        {/* Gap card */}
        {gap ? (
          <Link
            href="/discoveries?tab=gap"
            className="paper hover-lift pad-density block"
            style={{ padding: "24px 26px", textDecoration: "none" }}
          >
            <div className="flex items-center gap-2 mb-3">
              <span className="chip chip-gap">
                <span className="material-symbols-outlined" style={{ fontSize: 13 }}>
                  target
                </span>
                缺漏
              </span>
            </div>
            <h3 className="font-serif" style={{ fontSize: 18, fontWeight: 500 }}>
              {gap.title ?? "知識缺漏已發現"}
            </h3>
            <p
              className="text-[13.5px] mt-2 leading-relaxed"
              style={{ color: "var(--ink-2)" }}
            >
              AI 在你的筆記中偵測到待補充的知識領域。
            </p>
            <span
              className="mt-4 inline-block text-[12px] font-mono underline underline-offset-2"
              style={{ color: "var(--ink)" }}
            >
              展開建議 →
            </span>
          </Link>
        ) : (
          <div
            className="paper pad-density flex flex-col items-center justify-center text-center"
            style={{ padding: "24px 26px", minHeight: 160 }}
          >
            <span className="chip chip-gap mb-3">
              <span className="material-symbols-outlined" style={{ fontSize: 13 }}>target</span>
              缺漏
            </span>
            <p className="text-[13px]" style={{ color: "var(--ink-3)" }}>
              尚無知識缺漏分析，繼續新增筆記吧。
            </p>
          </div>
        )}

        {/* Contradiction card */}
        {contra ? (
          <Link
            href="/discoveries?tab=contradiction"
            className="paper hover-lift pad-density block"
            style={{ padding: "24px 26px", textDecoration: "none" }}
          >
            <div className="flex items-center gap-2 mb-3">
              <span className="chip chip-warn">
                <span className="material-symbols-outlined" style={{ fontSize: 13 }}>
                  compare_arrows
                </span>
                矛盾
              </span>
            </div>
            <h3 className="font-serif" style={{ fontSize: 18, fontWeight: 500 }}>
              {contra.title ?? "筆記矛盾已偵測"}
            </h3>
            <p
              className="text-[13.5px] mt-2 leading-relaxed"
              style={{ color: "var(--ink-2)" }}
            >
              AI 偵測到兩篇筆記對同一主題有相反的觀點。
            </p>
            <span
              className="mt-4 inline-block text-[12px] font-mono underline underline-offset-2"
              style={{ color: "var(--ink)" }}
            >
              比較差異 →
            </span>
          </Link>
        ) : (
          <div
            className="paper pad-density flex flex-col items-center justify-center text-center"
            style={{ padding: "24px 26px", minHeight: 160 }}
          >
            <span className="chip chip-warn mb-3">
              <span className="material-symbols-outlined" style={{ fontSize: 13 }}>compare_arrows</span>
              矛盾
            </span>
            <p className="text-[13px]" style={{ color: "var(--ink-3)" }}>
              尚無矛盾偵測結果，繼續累積筆記吧。
            </p>
          </div>
        )}
      </div>
    </section>
  );
}
