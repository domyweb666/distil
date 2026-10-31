"use client";

import { useEffect, useRef } from "react";

/**
 * 一個 Escape 堆疊（審查 #47）：最後打開的那層先關，關一層就停。
 * 以前搜尋、筆記面板、專注模式、更多選單、改寫工具條各自在 window 上聽 Escape，
 * 同時開著時一個 Escape 關好幾層。現在每一層用 useEscape(開著, 關閉) 登記，
 * 全站只有一個 keydown 監聽（capture 階段，先於頁面自己的監聽），只叫堆疊頂那層。
 */
const stack: Array<() => void> = [];
let bound = false;

function bind() {
  if (bound || typeof window === "undefined") return;
  bound = true;
  window.addEventListener(
    "keydown",
    (e) => {
      if (e.key !== "Escape" || e.defaultPrevented) return;
      const top = stack[stack.length - 1];
      if (!top) return;
      e.preventDefault();
      e.stopPropagation();
      top();
    },
    true,
  );
}

export function useEscape(active: boolean, onEscape: () => void) {
  const cb = useRef(onEscape);
  cb.current = onEscape;
  useEffect(() => {
    if (!active) return;
    bind();
    const fn = () => cb.current();
    stack.push(fn);
    return () => {
      const i = stack.lastIndexOf(fn);
      if (i >= 0) stack.splice(i, 1);
    };
  }, [active]);
}
