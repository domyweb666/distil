"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { API_PUBLIC_BASE } from "@/lib/api";
import { useEscape } from "@/lib/escapeStack";

/** Sidebar 系統狀態燈：綠=正常消化中、黃=有東西暫停了（可一鍵恢復）、紅=後端沒回應。 */

type StatusReason = { code: string; message: string; recoverable: boolean };
type SystemStatus = {
  level: "ok" | "warn";
  reasons: StatusReason[];
  queue: { pending: number; processing: number; linking_pending: number; ready: number; error: number };
};

type LightLevel = "ok" | "warn" | "down" | "loading";

const POLL_MS = 15_000;

const DOT_COLOR: Record<LightLevel, string> = {
  ok: "var(--ok)",
  warn: "var(--caution)",
  down: "var(--danger)",
  loading: "var(--ink-3)",
};

const LEVEL_LABEL: Record<LightLevel, string> = {
  ok: "系統正常",
  warn: "部分處理暫停中",
  down: "後端沒有回應",
  loading: "檢查中⋯",
};

export function SystemStatusLight() {
  const [level, setLevel] = useState<LightLevel>("loading");
  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [open, setOpen] = useState(false);
  const [resuming, setResuming] = useState(false);
  const panelRef = useRef<HTMLDivElement | null>(null);

  const refresh = useCallback(async () => {
    try {
      const ctrl = new AbortController();
      const tid = setTimeout(() => ctrl.abort(), 8_000);
      const res = await fetch(`${API_PUBLIC_BASE}/api/v1/system/status`, { signal: ctrl.signal });
      clearTimeout(tid);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data: SystemStatus = await res.json();
      setStatus(data);
      setLevel(data.level);
    } catch {
      setStatus(null);
      setLevel("down");
    }
  }, []);

  useEffect(() => {
    refresh();
    const t = setInterval(refresh, POLL_MS);
    return () => clearInterval(t);
  }, [refresh]);

  useEscape(open, () => setOpen(false));

  // 點外面關閉
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (panelRef.current && !panelRef.current.contains(e.target as Node)) setOpen(false);
    };
    window.addEventListener("mousedown", onDown);
    return () => window.removeEventListener("mousedown", onDown);
  }, [open]);

  const resume = async () => {
    setResuming(true);
    try {
      const res = await fetch(`${API_PUBLIC_BASE}/api/v1/system/resume`, { method: "POST" });
      if (res.ok) {
        const data = await res.json();
        if (data.status) {
          setStatus(data.status);
          setLevel(data.status.level);
        }
      }
    } catch {
      /* 恢復失敗就維持現狀，下一輪輪詢會更新 */
    } finally {
      setResuming(false);
    }
  };

  const hasRecoverable = status?.reasons.some((r) => r.recoverable) ?? false;
  const q = status?.queue;

  return (
    <div className="relative" ref={panelRef}>
      <button
        title={LEVEL_LABEL[level]}
        aria-label={`系統狀態：${LEVEL_LABEL[level]}`}
        onClick={() => { setOpen((v) => !v); refresh(); }}
        className="w-11 h-11 rounded-xl flex items-center justify-center transition-colors"
        style={{ background: open ? "var(--canvas-dim)" : "transparent" }}
      >
        <span
          className={level === "warn" || level === "down" ? "animate-pulse" : ""}
          style={{
            width: 10,
            height: 10,
            borderRadius: "50%",
            background: DOT_COLOR[level],
            boxShadow: `0 0 0 3px color-mix(in srgb, ${DOT_COLOR[level]} 20%, transparent)`,
          }}
        />
      </button>

      {open && (
        <div
          // 錨在側欄右緣外 8 px（側欄 56／220 兩種寬），以前固定 left 56，帶字側欄時壓在字上（審查 #36）
          className="fixed left-[64px] nav:left-[228px] bottom-4 w-[300px] rounded-2xl p-4 paper"
          style={{ zIndex: "var(--z-dropdown)", border: "1px solid var(--line-2)", background: "var(--paper)", boxShadow: "0 8px 32px rgba(0,0,0,0.12)" }}
        >
          <div className="flex items-center gap-2 mb-3">
            <span style={{ width: 8, height: 8, borderRadius: "50%", background: DOT_COLOR[level] }} />
            <span className="text-[13px] font-medium" style={{ color: "var(--ink)" }}>
              {LEVEL_LABEL[level]}
            </span>
          </div>

          {level === "down" && (
            <p className="text-[12px] leading-relaxed" style={{ color: "var(--ink-2)" }}>
              連不上後端 API。請確認 start-ai-note.bat 有跑起來；筆記資料都在資料庫裡，不會因此不見。
            </p>
          )}

          {level === "warn" && status && (
            <>
              <ul className="mb-3 space-y-2">
                {status.reasons.map((r) => (
                  <li key={r.code} className="text-[12px] leading-relaxed" style={{ color: "var(--ink-2)" }}>
                    {r.message}
                  </li>
                ))}
              </ul>
              {hasRecoverable && (
                <button
                  onClick={resume}
                  disabled={resuming}
                  className="w-full rounded-xl py-2 text-[13px] font-medium transition-opacity disabled:opacity-50"
                  style={{ background: "var(--ink)", color: "var(--paper)" }}
                >
                  {resuming ? "恢復中⋯" : "恢復處理"}
                </button>
              )}
            </>
          )}

          {level === "ok" && q && (
            <p className="text-[12px] leading-relaxed" style={{ color: "var(--ink-2)" }}>
              {q.pending + q.processing + q.linking_pending > 0
                ? `佇列消化中：待分析 ${q.pending}、分析中 ${q.processing}、待連結 ${q.linking_pending}`
                : `佇列已清空，${q.ready} 篇筆記完成`}
              {q.error > 0 ? `；${q.error} 篇失敗（筆記頁可批量重試）` : ""}
            </p>
          )}
        </div>
      )}
    </div>
  );
}
