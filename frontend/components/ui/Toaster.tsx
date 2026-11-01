"use client";

import { useEffect, useRef } from "react";
import { Icon, type IconName } from "@/components/ui/Icon";
import { dismissToast, useToasts, type ToastItem } from "@/lib/toast";

const TONE_ICON: Record<ToastItem["tone"], IconName> = {
  ok: "check_circle",
  info: "info",
  error: "error",
};
const TONE_COLOR: Record<ToastItem["tone"], string> = {
  ok: "var(--accent-mid)",
  info: "var(--paper)",
  error: "var(--danger-on-ink)",
};

type Timer = { handle: number; deadline: number; remaining: number };

/**
 * 全站唯一的 toast 畫面（審查 #60、#65）：掛在 AppShell。底中、最多疊 3（store 管）、
 * 滑過暫停計時、進場 167 ms 離場 83 ms（globals.css 的 toast-in／toast-out；動畫關閉時歸零）、
 * role=status + aria-live=polite 讓 Narrator 念得到。
 */
export function Toaster() {
  const toasts = useToasts();
  const timers = useRef<Map<string, Timer>>(new Map());
  const paused = useRef(false);

  // 每一則各自倒數；store 裡消失的把計時器清掉
  useEffect(() => {
    const map = timers.current;
    for (const t of toasts) {
      if (t.leaving || map.has(t.id)) continue;
      const remaining = t.duration;
      map.set(t.id, {
        remaining,
        deadline: Date.now() + remaining,
        handle: paused.current ? 0 : window.setTimeout(() => dismissToast(t.id), remaining),
      });
    }
    for (const id of Array.from(map.keys())) {
      if (!toasts.some((t) => t.id === id)) {
        window.clearTimeout(map.get(id)!.handle);
        map.delete(id);
      }
    }
  }, [toasts]);

  const pause = () => {
    paused.current = true;
    timers.current.forEach((tm, id) => {
      window.clearTimeout(tm.handle);
      timers.current.set(id, { ...tm, handle: 0, remaining: Math.max(500, tm.deadline - Date.now()) });
    });
  };
  const resume = () => {
    paused.current = false;
    timers.current.forEach((tm, id) => {
      timers.current.set(id, {
        ...tm,
        deadline: Date.now() + tm.remaining,
        handle: window.setTimeout(() => dismissToast(id), tm.remaining),
      });
    });
  };

  if (toasts.length === 0) return null;
  return (
    <div
      role="status"
      aria-live="polite"
      className="fixed bottom-6 left-1/2 -translate-x-1/2 flex flex-col items-center gap-2 px-4 w-full max-w-md pointer-events-none"
      style={{ zIndex: "var(--z-toast)" }}
      onMouseEnter={pause}
      onMouseLeave={resume}
    >
      {toasts.map((t) => (
        <div
          key={t.id}
          className={`toast flex items-center gap-2.5 pl-4 pr-2 py-2 rounded-xl text-[13px] pointer-events-auto ${t.leaving ? "toast-out" : "toast-in"}`}
          style={{
            background: "var(--ink)",
            color: "var(--paper)",
            boxShadow: "0 12px 32px -10px rgba(0,0,0,.4)",
            maxWidth: "100%",
          }}
        >
          <Icon name={TONE_ICON[t.tone]} size={15} filled style={{ color: TONE_COLOR[t.tone], flexShrink: 0 }} />
          <span className="leading-snug" style={{ minWidth: 0 }}>{t.message}</span>
          {t.action && (
            <button
              type="button"
              onClick={() => { t.action!.run(); dismissToast(t.id); }}
              className="text-[13px] font-bold px-3 h-8 rounded-lg shrink-0 ui-hover"
              style={{ backgroundColor: "var(--on-ink-hover)", color: "var(--paper)" }}
            >
              {t.action.label}
            </button>
          )}
          <button
            type="button"
            onClick={() => dismissToast(t.id)}
            className="ui-hit ui-hover shrink-0 opacity-60 hover:opacity-100"
            style={{ color: "var(--paper)", marginLeft: 0 }}
            aria-label="關閉"
          >
            <Icon name="close" style={{ fontSize: 14 }} />
          </button>
        </div>
      ))}
    </div>
  );
}
