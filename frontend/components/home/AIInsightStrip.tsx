"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { Icon } from "@/components/ui/Icon";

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
          className="tabular-nums text-xs uppercase tracking-[0.2em]"
          style={{ color: "var(--ap-text-2)" }}
        >
          02
        </span>
        <h2 className="font-medium" style={{ fontSize: "var(--fs-title)" }}>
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
                <Icon name="target" style={{ fontSize: 13 }} />
                缺漏
              </span>
            </div>
            <h3 className="" style={{ fontSize: "var(--fs-heading)", fontWeight: 500 }}>
              {gap.title ?? "知識缺漏已發現"}
            </h3>
            <p
              className="text-sm mt-2 leading-relaxed"
              style={{ color: "var(--ap-text-body)" }}
            >
              AI 在你的筆記中偵測到待補充的知識領域。
            </p>
            <span
              className="mt-4 inline-block text-sm tabular-nums underline underline-offset-2"
              style={{ color: "var(--ap-text)" }}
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
              <Icon name="target" style={{ fontSize: 13 }} />
              缺漏
            </span>
            <p className="text-sm" style={{ color: "var(--ap-text-2)" }}>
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
                <Icon name="compare_arrows" style={{ fontSize: 13 }} />
                矛盾
              </span>
            </div>
            <h3 className="" style={{ fontSize: "var(--fs-heading)", fontWeight: 500 }}>
              {contra.title ?? "筆記矛盾已偵測"}
            </h3>
            <p
              className="text-sm mt-2 leading-relaxed"
              style={{ color: "var(--ap-text-body)" }}
            >
              AI 偵測到兩篇筆記對同一主題有相反的觀點。
            </p>
            <span
              className="mt-4 inline-block text-sm tabular-nums underline underline-offset-2"
              style={{ color: "var(--ap-text)" }}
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
              <Icon name="compare_arrows" style={{ fontSize: 13 }} />
              矛盾
            </span>
            <p className="text-sm" style={{ color: "var(--ap-text-2)" }}>
              尚無矛盾偵測結果，繼續累積筆記吧。
            </p>
          </div>
        )}
      </div>
    </section>
  );
}
