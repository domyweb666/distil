"use client";

import { useEffect } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, API_PUBLIC_BASE } from "@/lib/api";

export function QueueStrip() {
  const qc = useQueryClient();

  // SSE: invalidate stats immediately when any note changes status
  useEffect(() => {
    let cancelled = false;
    let retryTimer: ReturnType<typeof setTimeout> | null = null;
    let attempt = 0;

    function connect() {
      if (cancelled) return;
      const es = new EventSource(`${API_PUBLIC_BASE}/api/v1/notifications/stream`);

      es.onopen = () => { attempt = 0; };

      es.onmessage = (e) => {
        try {
          const msg = JSON.parse(e.data) as { type: string };
          if (msg.type === "note_status_changed") {
            qc.invalidateQueries({ queryKey: ["notes-stats"] });
            qc.invalidateQueries({ queryKey: ["notes"] });
          }
        } catch { /* ignore */ }
      };

      es.onerror = () => {
        es.close();
        if (cancelled) return;
        const delay = Math.min(1_000 * Math.pow(2, attempt), 30_000);
        attempt++;
        retryTimer = setTimeout(connect, delay);
      };
    }

    connect();
    return () => {
      cancelled = true;
      if (retryTimer) clearTimeout(retryTimer);
    };
  }, [qc]);

  const { data: stats } = useQuery({
    queryKey: ["notes-stats"],
    queryFn: api.notes.stats,
    refetchInterval: 30_000, // reduced: SSE handles real-time updates
  });

  const processing = stats?.processing ?? 0;
  const pending = stats?.pending ?? 0;
  const active = processing + pending;

  if (active === 0) return null;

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
            className="font-mono text-[11px] uppercase tracking-[0.14em]"
            style={{ color: "var(--ink-3)" }}
          >
            ai · 處理中
          </span>
          <span className="font-mono text-[11px]" style={{ color: "var(--ink-4)" }}>
            {active} 件{estMin ? ` · 約 ${estMin} 分` : ""}
          </span>
        </div>
        <div className="text-[12px] font-mono" style={{ color: "var(--ink-3)" }}>
          {processing > 0 && `${processing} 則分析中`}
          {processing > 0 && pending > 0 && " · "}
          {pending > 0 && `${pending} 則排隊`}
        </div>
      </div>
    </div>
  );
}
