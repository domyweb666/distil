"use client";

import { useSyncExternalStore } from "react";

/**
 * 全站唯一的 toast 入口（審查 #60）。以前六套各自掛在頁面裡（位置、時長、樣式都不同），
 * 現在任何地方 `toast("種下了", { tone: "ok" })` 就好，畫面由 AppShell 掛的 <Toaster /> 負責：
 * 底中、最多疊 3、滑過暫停、aria-live。
 *
 * 時長：無動作 3 秒、有動作（復原）6 秒、要讀的自己傳 8000（參數表附錄 G，待盲測調）。
 */
export type ToastTone = "ok" | "info" | "error";

export interface ToastAction {
  label: string;
  run: () => void;
}

export interface ToastOptions {
  tone?: ToastTone;
  action?: ToastAction;
  /** 毫秒；不傳就照「有沒有動作」決定 */
  duration?: number;
  /** 同 key 的只留一則（例如 Ctrl+S 連按、SSE 同型別連發），新的取代舊的 */
  key?: string;
}

export interface ToastItem {
  id: string;
  message: string;
  tone: ToastTone;
  action?: ToastAction;
  duration: number;
  key?: string;
  leaving?: boolean;
}

const MAX_STACK = 3;
const LEAVE_MS = 83;

let items: ToastItem[] = [];
const listeners = new Set<() => void>();

function emit() {
  listeners.forEach((l) => l());
}

function set(next: ToastItem[]) {
  items = next;
  emit();
}

export function toast(message: string, opts: ToastOptions = {}): string {
  const id = Math.random().toString(36).slice(2);
  const item: ToastItem = {
    id,
    message,
    tone: opts.tone ?? "info",
    action: opts.action,
    duration: opts.duration ?? (opts.action ? 6000 : 3000),
    key: opts.key,
  };
  let next = opts.key ? items.filter((t) => t.key !== opts.key) : items;
  next = [...next, item].slice(-MAX_STACK);
  set(next);
  return id;
}

/** 關掉一則：先標 leaving 讓離場動畫跑 83 ms，再真的移除 */
export function dismissToast(id: string) {
  if (!items.some((t) => t.id === id && !t.leaving)) return;
  set(items.map((t) => (t.id === id ? { ...t, leaving: true } : t)));
  setTimeout(() => {
    if (items.some((t) => t.id === id)) set(items.filter((t) => t.id !== id));
  }, LEAVE_MS);
}

function subscribe(l: () => void) {
  listeners.add(l);
  return () => { listeners.delete(l); };
}
const getSnapshot = () => items;
const EMPTY: ToastItem[] = [];
const getServerSnapshot = () => EMPTY;

export function useToasts(): ToastItem[] {
  return useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot);
}
