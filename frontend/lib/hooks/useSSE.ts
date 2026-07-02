"use client";

import { useEffect, useRef, useCallback } from "react";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";

type SSEEvent = Record<string, unknown> & { type: string };

export function useSSE(onEvent: (event: SSEEvent) => void) {
  const esRef = useRef<EventSource | null>(null);
  const onEventRef = useRef(onEvent);
  onEventRef.current = onEvent;
  const retryRef = useRef(0);

  const connect = useCallback(() => {
    if (typeof window === "undefined") return;
    if (typeof EventSource === "undefined") return;

    try {
      if (esRef.current) esRef.current.close();

      const es = new EventSource(`${API_BASE}/api/v1/notifications/stream`);
      esRef.current = es;

      es.onopen = () => {
        retryRef.current = 0;
      };

      es.onmessage = (e) => {
        try {
          const data = JSON.parse(e.data) as SSEEvent;
          if (data.type !== "connected") {
            onEventRef.current(data);
            if (data.type === "note_status_changed" || data.type === "processing_complete") {
              window.dispatchEvent(new CustomEvent("ainote:status_changed", { detail: data }));
            }
          }
        } catch {
          /* ignore parse errors */
        }
      };

      es.onerror = () => {
        es.close();
        // 指數退避：1s 起跳、上限 30s，成功連上後歸零；固定 5s 在後端重啟時會連線風暴
        const delay = Math.min(30_000, 1000 * 2 ** retryRef.current);
        retryRef.current += 1;
        setTimeout(connect, delay);
      };
    } catch {
      /* swallow */
    }
  }, []);

  useEffect(() => {
    connect();
    return () => {
      esRef.current?.close();
    };
  }, [connect]);
}
