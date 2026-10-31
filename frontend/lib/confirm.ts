"use client";

import { useSyncExternalStore } from "react";

/**
 * app 自己的確認框（審查 #30）：取代 window.confirm。WebView2 的原生對話框是系統樣式、
 * 標題帶 localhost、擋住整個視窗。用法：`if (await ask({ title: "…", confirmLabel: "開始" })) …`
 * 畫面由 AppShell 掛的 <ConfirmHost /> 負責。
 *
 * 刪除不走這裡：刪除一律延後刪＋復原（lib/deferredDelete.ts）。這裡只問「要花時間或蓋掉東西」的事。
 */
export interface AskOptions {
  title: string;
  body?: string;
  confirmLabel?: string;
  cancelLabel?: string;
  /** 會蓋掉東西的：確定鈕用警示色 */
  danger?: boolean;
}

interface Pending extends AskOptions {
  resolve: (ok: boolean) => void;
}

let current: Pending | null = null;
const listeners = new Set<() => void>();

function emit() {
  listeners.forEach((l) => l());
}

export function ask(opts: AskOptions): Promise<boolean> {
  // 同時只開一個；舊的那個當作取消
  current?.resolve(false);
  return new Promise((resolve) => {
    current = { ...opts, resolve };
    emit();
  });
}

export function settleAsk(ok: boolean) {
  const p = current;
  current = null;
  emit();
  p?.resolve(ok);
}

function subscribe(l: () => void) {
  listeners.add(l);
  return () => { listeners.delete(l); };
}

export function useAsk(): Pending | null {
  return useSyncExternalStore(subscribe, () => current, () => null);
}
