"use client";

import type { ToastNotification } from "@/lib/hooks/useNotifications";

const TOAST_ICON: Record<string, string> = {
  article_ready: "bolt",
  new_connection: "hub",
  processing_complete: "check_circle",
  error: "error",
};

const TOAST_STYLE: Record<string, { bg: string; border: string; color: string; iconColor: string }> = {
  article_ready: {
    bg: "oklch(0.97 0.03 80)",
    border: "oklch(0.85 0.09 80)",
    color: "oklch(0.35 0.10 65)",
    iconColor: "oklch(0.55 0.18 65)",
  },
  new_connection: {
    bg: "var(--accent-soft)",
    border: "var(--line-2)",
    color: "var(--ink)",
    iconColor: "var(--accent)",
  },
  processing_complete: {
    bg: "oklch(0.96 0.03 150)",
    border: "oklch(0.85 0.08 150)",
    color: "oklch(0.32 0.10 150)",
    iconColor: "oklch(0.55 0.15 150)",
  },
  error: {
    bg: "rgba(181,68,58,0.07)",
    border: "rgba(181,68,58,0.20)",
    color: "#96362e",
    iconColor: "#b5443a",
  },
};

interface Props {
  toasts: ToastNotification[];
  onDismiss: (id: string) => void;
}

export function ToastStack({ toasts, onDismiss }: Props) {
  if (toasts.length === 0) return null;
  return (
    <div
      className="fixed top-4 right-4 flex flex-col gap-2"
      style={{ zIndex: 60, width: 320, pointerEvents: "none" }}
    >
      {toasts.map((t) => {
        const s = TOAST_STYLE[t.type] ?? TOAST_STYLE.processing_complete;
        const icon = TOAST_ICON[t.type] ?? "check_circle";
        return (
          <div
            key={t.id}
            className="paper flex items-start gap-2.5 px-3.5 py-3 text-[13px]"
            style={{
              background: s.bg,
              borderColor: s.border,
              color: s.color,
              boxShadow: "0 12px 32px -10px rgba(0,0,0,.18)",
              pointerEvents: "auto",
            }}
          >
            <span
              className="material-symbols-outlined msf shrink-0"
              style={{ fontSize: 16, color: s.iconColor, marginTop: 1 }}
            >
              {icon}
            </span>
            <span className="flex-1 leading-snug">
              {t.message}
              {t.count && t.count > 1 ? ` ×${t.count}` : ""}
            </span>
            <button
              onClick={() => onDismiss(t.id)}
              className="shrink-0 opacity-50 hover:opacity-100"
              aria-label="關閉通知"
            >
              <span className="material-symbols-outlined" style={{ fontSize: 14 }}>close</span>
            </button>
          </div>
        );
      })}
    </div>
  );
}
