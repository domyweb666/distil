"use client";

import { useEffect, useRef, type CSSProperties, type ReactNode, type RefObject } from "react";
import { useEscape } from "@/lib/escapeStack";

/**
 * 全站唯一的對話框外殼（一致性審查 C6）。以前六處各寫一套遮罩，透明度兩種、z 自己挑、
 * 只有筆記面板有 role=dialog 跟焦點鎖定。現在遮罩、z 階梯、Escape 堆疊、焦點進出、
 * Tab 循環、背景不捲動都在這裡，各處只管面板裡面放什麼。
 *
 * 呼叫端照舊用 {open && <Dialog …>} 決定要不要畫；掛上就是開著。
 */
const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"]), [contenteditable="true"]';

const PLACEMENT = {
  center: "items-center justify-center p-4",
  right: "justify-end",
  top: "items-start justify-center px-4",
} as const;

export function Dialog({
  onClose,
  label,
  placement = "center",
  dismissible = true,
  initialFocusRef,
  className,
  style,
  scrimStyle,
  children,
}: {
  onClose: () => void;
  /** 給螢幕報讀用的對話框名稱 */
  label: string;
  placement?: keyof typeof PLACEMENT;
  /** false：點遮罩、按 Escape 都不關（例如 AI 正在改寫，關掉會丟結果） */
  dismissible?: boolean;
  /** 開啟時焦點要落在哪；沒給就是面板裡第一個可操作項 */
  initialFocusRef?: RefObject<HTMLElement>;
  className?: string;
  style?: CSSProperties;
  scrimStyle?: CSSProperties;
  children: ReactNode;
}) {
  const panelRef = useRef<HTMLDivElement>(null);

  // 不能關的時候也要佔住堆疊頂，免得 Escape 穿過去把底下那層關掉
  useEscape(true, () => { if (dismissible) onClose(); });

  // 進得去、出得來、回得去（W2-8；審查 #46）：記住是誰打開的，關閉時焦點還回去
  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null;
    const target = initialFocusRef?.current ?? panelRef.current?.querySelector<HTMLElement>(FOCUSABLE);
    (target ?? panelRef.current)?.focus();
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = prevOverflow;
      if (opener && document.contains(opener)) opener.focus();
    };
    // 只在掛上時跑一次
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Tab 在面板裡循環，不會跑到底下的頁面
  const trapTab = (e: React.KeyboardEvent) => {
    if (e.key !== "Tab" || !panelRef.current) return;
    const nodes = Array.from(panelRef.current.querySelectorAll<HTMLElement>(FOCUSABLE))
      .filter((el) => el.offsetParent !== null);
    if (nodes.length === 0) { e.preventDefault(); return; }
    const first = nodes[0];
    const last = nodes[nodes.length - 1];
    const active = document.activeElement;
    if (e.shiftKey && (active === first || active === panelRef.current)) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && active === last) { e.preventDefault(); first.focus(); }
  };

  return (
    <div
      onClick={dismissible ? onClose : undefined}
      className={`fixed inset-0 flex ${PLACEMENT[placement]}`}
      style={{ background: "var(--sj-scrim)", zIndex: "var(--z-modal)", ...scrimStyle }}
    >
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-label={label}
        tabIndex={-1}
        onKeyDown={trapTab}
        onClick={(e) => e.stopPropagation()}
        className={className}
        // 所有對話框都用陰影最高一階（自帶細框）；個別面板可以用 style 蓋掉
        style={{ outline: "none", boxShadow: "var(--ap-shadow-modal)", ...style }}
      >
        {children}
      </div>
    </div>
  );
}
