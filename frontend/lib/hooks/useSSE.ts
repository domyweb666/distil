"use client";

import { useEffect, useRef, useCallback } from "react";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";

type SSEEvent = Record<string, unknown> & { type: string };

export function useSSE(onEvent: (event: SSEEvent) => void) {
  const esRef = useRef<EventSource | null>(null);
  const onEventRef = useRef(onEvent);
  onEventRef.current = onEvent;

  const connect = useCallback(() => {
    if (typeof window === "undefined") return;
    if (typeof EventSource === "undefined") return;

    try {
      if (esRef.current) esRef.current.close();

      const es = new EventSource(`${API_BASE}/api/v1/notifications/stream`);
      esRef.current = es;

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
        setTimeout(connect, 5000);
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
