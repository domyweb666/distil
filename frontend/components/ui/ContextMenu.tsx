"use client";

import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { useEscape } from "@/lib/escapeStack";

const EDGE = 8;

/**
 * app 自己畫的右鍵選單（審查 #41）：以游標為錨，靠右靠下時往左往上翻，永遠夾在視窗裡；
 * Escape 走全站堆疊關掉。點外面關由呼叫端的 onClick 處理（跟以前一樣）。
 */
export function ContextMenu({
  x,
  y,
  onClose,
  minWidth = 160,
  children,
}: {
  x: number;
  y: number;
  onClose: () => void;
  minWidth?: number;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState({ top: y, left: x });

  useEscape(true, onClose);

  // 畫出來量過尺寸才知道會不會超出去；layout effect 在上畫面前改，不會閃一下
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const { width, height } = el.getBoundingClientRect();
    const left = x + width > window.innerWidth - EDGE ? Math.max(EDGE, x - width) : x;
    const top = y + height > window.innerHeight - EDGE ? Math.max(EDGE, y - height) : y;
    setPos({ top, left });
  }, [x, y]);

  return (
    <div
      ref={ref}
      role="menu"
      className="fixed rounded-xl shadow-2xl py-1.5"
      style={{ ...pos, zIndex: "var(--z-menu)", background: "var(--paper)", border: "1px solid var(--line)", minWidth }}
      onClick={(e) => e.stopPropagation()}
    >
      {children}
    </div>
  );
}
