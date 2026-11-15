"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { API_PUBLIC_BASE } from "@/lib/api";
import { useEscape } from "@/lib/escapeStack";
import { Mascot } from "@/components/mascot/Mascot";

/** 工具列右邊的系統狀態燈：綠=正常消化中、黃=有東西暫停了（可一鍵恢復）、紅=後端沒回應。 */

type StatusReason = { code: string; message: string; recoverable: boolean };
type SystemStatus = {
  level: "ok" | "warn";
  reasons: StatusReason[];
  queue: { pending: number; processing: number; linking_pending: number; ready: number; error: number };
};

type LightLevel = "ok" | "warn" | "down" | "loading";

const POLL_MS = 15_000;

const DOT_COLOR: Record<LightLevel, string> = {
  ok: "var(--ap-success)",
  warn: "var(--ap-warning)",
  down: "var(--ap-danger)",
  loading: "var(--ap-text-2)",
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
        aria-expanded={open}
        className="btn-icon"
      >
        <span
          className={level === "warn" || level === "down" ? "animate-pulse" : ""}
          style={{
            width: 8,
            height: 8,
            borderRadius: "50%",
            background: DOT_COLOR[level],
            boxShadow: `0 0 0 3px color-mix(in srgb, ${DOT_COLOR[level]} 20%, transparent)`,
          }}
        />
      </button>

      {open && (
        <div
          // 錨在燈的正下方、靠右對齊
          className="popover pop-in absolute right-0 top-[40px] w-[300px] p-4"
          style={{ zIndex: "var(--z-dropdown)", transformOrigin: "top right" }}
        >
          {/* 暫停＝打瞌睡、斷線＝抓頭；正常時不出場，面板維持精簡 */}
          {(level === "warn" || level === "down") && (
            <Mascot action={level === "warn" ? "sleep" : "oops"} size={110} className="mx-auto mb-2" />
          )}
          <div className="flex items-center gap-2 mb-3">
            <span style={{ width: 8, height: 8, borderRadius: "50%", background: DOT_COLOR[level] }} />
            <span className="text-sm font-medium" style={{ color: "var(--ap-text)" }}>
              {LEVEL_LABEL[level]}
            </span>
          </div>

          {level === "down" && (
            <p className="text-sm leading-relaxed" style={{ color: "var(--ap-text-body)" }}>
              連不上後端 API。請確認 start-ai-note.bat 有跑起來；筆記資料都在資料庫裡，不會因此不見。
            </p>
          )}

          {level === "warn" && status && (
            <>
              <ul className="mb-3 space-y-2">
                {status.reasons.map((r) => (
                  <li key={r.code} className="text-sm leading-relaxed" style={{ color: "var(--ap-text-body)" }}>
                    {r.message}
                  </li>
                ))}
              </ul>
              {hasRecoverable && (
                <button
                  onClick={resume}
                  disabled={resuming}
                  className="btn btn-ink w-full justify-center" >
                  {resuming ? "恢復中⋯" : "恢復處理"}
                </button>
              )}
            </>
          )}

          {level === "ok" && q && (
            <p className="text-sm leading-relaxed" style={{ color: "var(--ap-text-body)" }}>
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
