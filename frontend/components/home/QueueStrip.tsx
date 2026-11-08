"use client";

import { useEffect } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";

export function QueueStrip() {
  const qc = useQueryClient();

  // 改聽 AppShell 的全域 SSE window 事件，不再自開 EventSource（過去健康連線沒 close、
  // 每進出首頁洩漏一條，2026-07-11）。狀態一變就即時失效 stats 與清單。
  useEffect(() => {
    const onChange = () => {
      qc.invalidateQueries({ queryKey: ["notes-stats"] });
      qc.invalidateQueries({ queryKey: ["notes"] });
    };
    window.addEventListener("ainote:status_changed", onChange);
    return () => window.removeEventListener("ainote:status_changed", onChange);
  }, [qc]);

  const { data: stats } = useQuery({
    queryKey: ["notes-stats"],
    queryFn: api.notes.stats,
    refetchInterval: 30_000, // reduced: SSE handles real-time updates
  });

  const processing = stats?.processing ?? 0;
  const pending = stats?.pending ?? 0;
  const relink = stats?.relink_pending ?? 0;
  const active = processing + pending;

  if (active === 0 && relink === 0) return null;

  const estMin = stats?.estimated_seconds
    ? Math.ceil(stats.estimated_seconds / 60)
    : null;

  return (
    <div
      className="paper"
      style={{ padding: "16px 22px" }}
    >
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <span
            className="live-dot shrink-0"
            style={{
              display: "inline-block",
              width: 6,
              height: 6,
              borderRadius: 999,
              background: "var(--accent)",
            }}
            aria-hidden
          />
          <span
            className="font-mono text-xs uppercase tracking-[0.14em]"
            style={{ color: "var(--ink-3)" }}
          >
            ai · 處理中
          </span>
          <span className="font-mono text-xs" style={{ color: "var(--ink-4)" }}>
            {active + relink} 件{estMin && active > 0 ? ` · 約 ${estMin} 分` : ""}
          </span>
        </div>
        <div className="text-sm font-mono" style={{ color: "var(--ink-3)" }}>
          {processing > 0 && `${processing} 則分析中`}
          {processing > 0 && pending > 0 && " · "}
          {pending > 0 && `${pending} 則排隊`}
          {active > 0 && relink > 0 && " · "}
          {relink > 0 && `${relink} 則連結重新驗證中`}
        </div>
      </div>
    </div>
  );
}
