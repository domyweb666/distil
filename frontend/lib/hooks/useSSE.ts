"use client";

import { useEffect, useRef, useCallback } from "react";

// 桌面版建置時 NEXT_PUBLIC_API_URL=""＝同源相對路徑，故用 ?? 不用 ||
const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";

type SSEEvent = Record<string, unknown> & { type: string };

export function useSSE(onEvent: (event: SSEEvent) => void) {
  const esRef = useRef<EventSource | null>(null);
  const onEventRef = useRef(onEvent);
  onEventRef.current = onEvent;
  const retryRef = useRef(0);
  const cancelledRef = useRef(false);
  const retryTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const connect = useCallback(() => {
    if (typeof window === "undefined") return;
    if (typeof EventSource === "undefined") return;
    if (cancelledRef.current) return;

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
            // 廣播成全域 window 事件，讓任何頁面/元件都收得到（單一 SSE 連線扇出）。
            // ainote:sse 帶完整 payload（toast/banner 用）；ainote:status_changed 相容既有監聽。
            window.dispatchEvent(new CustomEvent("ainote:sse", { detail: data }));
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
        if (cancelledRef.current) return;
        // 指數退避：1s 起跳、上限 30s，成功連上後歸零；固定 5s 在後端重啟時會連線風暴
        const delay = Math.min(30_000, 1000 * 2 ** retryRef.current);
        retryRef.current += 1;
        retryTimerRef.current = setTimeout(connect, delay);
      };
    } catch {
      /* swallow */
    }
  }, []);

  useEffect(() => {
    cancelledRef.current = false;
    connect();
    return () => {
      // 退避計時器沒清除的話，unmount 後 connect 照跑會孵出沒人能關的殭屍 EventSource
      // （後端重啟＋離開首頁就會踩，2026-07-11）
      cancelledRef.current = true;
      if (retryTimerRef.current) clearTimeout(retryTimerRef.current);
      esRef.current?.close();
    };
  }, [connect]);
}
