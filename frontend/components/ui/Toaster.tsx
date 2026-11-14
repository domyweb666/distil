"use client";

import { useEffect, useRef } from "react";
import { Icon, type IconName } from "@/components/ui/Icon";
import { dismissToast, useToasts, type ToastItem } from "@/lib/toast";

const TONE_ICON: Record<ToastItem["tone"], IconName> = {
  ok: "check_circle",
  info: "info",
  error: "error",
};
/** 底色說狀態：一般是深灰，錯誤是赭紅，成功是綠（設計系統 Toast） */
const TONE_CLASS: Record<ToastItem["tone"], string> = {
  ok: "is-success",
  info: "",
  error: "is-error",
};

type Timer = { handle: number; deadline: number; remaining: number };

/**
 * 全站唯一的 toast 畫面（審查 #60、#65）：掛在 AppShell。底中、最多疊 3（store 管）、
 * 滑過暫停計時、從下方滑入（globals.css 的 toast-in／toast-out；動畫關閉時歸零）、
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
          className={`toast ${TONE_CLASS[t.tone]} pointer-events-auto ${t.leaving ? "toast-out" : "toast-in"}`}
        >
          <Icon name={TONE_ICON[t.tone]} size={16} style={{ flexShrink: 0 }} />
          <span className="leading-snug" style={{ minWidth: 0 }}>{t.message}</span>
          {t.action && (
            <button
              type="button"
              onClick={() => { t.action!.run(); dismissToast(t.id); }}
              className="toast-action"
            >
              {t.action.label}
            </button>
          )}
          <button
            type="button"
            onClick={() => dismissToast(t.id)}
            className="ui-hit-sm shrink-0 opacity-70 hover:opacity-100"
            style={{ margin: 0 }}
            aria-label="關閉"
          >
            <Icon name="close" style={{ fontSize: 14 }} />
          </button>
        </div>
      ))}
    </div>
  );
}
