"use client";

import { useEffect, useState } from "react";

/**
 * 快捷鍵字樣依平台輸出（審查 #38）：Windows 寫「Ctrl+Enter」，Mac 才寫「⌘+Enter」。
 * 全站一律「修飾鍵+鍵名」用 + 連，不用空格、不用 ↵ 這種看不懂的符號。
 *
 * 用 hook 不用純函式：靜態輸出時 server 端沒有 navigator，先畫 Ctrl，掛上去再換，
 * 避免 Mac 上 hydration 文字對不上。
 */
export type ModKey = "Ctrl" | "⌘";

function detectMod(): ModKey {
  if (typeof navigator === "undefined") return "Ctrl";
  const ua = navigator.userAgent || "";
  const plat = (navigator as Navigator & { userAgentData?: { platform?: string } }).userAgentData?.platform || navigator.platform || "";
  return /Mac|iPhone|iPad/.test(plat) || /Macintosh/.test(ua) ? "⌘" : "Ctrl";
}

export function useModKey(): ModKey {
  const [mod, setMod] = useState<ModKey>("Ctrl");
  useEffect(() => { setMod(detectMod()); }, []);
  return mod;
}

/** "Mod+Enter" → "Ctrl+Enter"／"⌘+Enter"；其他字照原樣。 */
export function kbd(combo: string, mod: ModKey): string {
  return combo.replace(/\bMod\b/g, mod);
}
