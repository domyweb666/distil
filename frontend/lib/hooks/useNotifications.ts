"use client";

import { useState, useCallback, useEffect } from "react";

export type ToastNotification = {
  id: string;
  type: string;
  message: string;
  payload: Record<string, unknown>;
  count?: number;
};

export type ArticleReadyDraft = { draft_id: string; title: string };

/** 每篇筆記各發一次的高頻事件：同型別只留一則並累加次數，不要疊成一整排。 */
const COALESCED_TYPES = new Set(["processing_complete", "new_connection"]);

/** SSE-backed toast + banner state. */
export function useNotifications() {
  const [toasts, setToasts] = useState<ToastNotification[]>([]);
  const [articleReadyDraft, setArticleReadyDraft] = useState<ArticleReadyDraft | null>(null);

  const handleEvent = useCallback((event: Record<string, unknown> & { type: string }) => {
    const id = Math.random().toString(36).slice(2);

    if (event.type === "article_ready") {
      setArticleReadyDraft({
        draft_id: event.draft_id as string,
        title: (event.title as string) || "新文章",
      });
    }

    const messages: Record<string, string> = {
      // article_ready 只走底部橫幅（ArticleReadyBanner），不再同時彈 toast：一件事兩個通知（審查 #27）
      topic_draft_failed: (event.message as string) || "主題寫作生成失敗",
      style_polish_done: Array.isArray(event.warnings) && event.warnings.length
        ? `風格潤飾完成（有風險：${(event.warnings as string[]).join("；")}）：「${event.title || "草稿"}」`
        : `風格潤飾完成：「${event.title || "草稿"}」`,
      style_polish_failed: (event.message as string) || "風格潤飾失敗",
      style_train_done: `風格訓練完成：「${event.style_name || "風格"}」抓到 ${Math.round(Number(event.readiness) || 0)}%`,
      style_train_failed: (event.message as string) || "風格訓練失敗",
      book_outline_done: `書籍目錄編好了：《${event.title || "新書"}》`,
      book_outline_failed: (event.message as string) || "書籍目錄生成失敗",
      book_chapter_done: `章節寫好了：「${event.title || "章節"}」`,
      book_chapter_failed: (event.message as string) || "章節生成失敗",
      book_write_all_done: `整本書生成完畢：完成 ${event.done ?? "?"} 章${Number(event.failed) ? `，${event.failed} 章失敗` : ""}`,
      book_write_all_failed: (event.message as string) || "全書生成中斷",
      new_connection: "發現新的筆記連結",
      processing_complete: "筆記分析完成",
      error: "處理時發生錯誤",
    };

    // 白名單：SSE 也送 note_status_changed 這種每篇筆記每個步驟都發的進度事件，
    // 過去 fallback 成 `event.type` 直接把型別名當文案彈出來——匯入時每秒好幾則、
    // 關掉一則立刻補一則，看起來就是關不掉（2026-08-16）。沒有對應文案就不彈。
    const message = messages[event.type];
    if (!message) return;

    setToasts((prev) => {
      if (COALESCED_TYPES.has(event.type)) {
        const existing = prev.find((t) => t.type === event.type);
        if (existing) {
          // 沿用同一個 id，讓既有的 5 秒計時器繼續負責關閉，不會越累加越關不掉
          return prev.map((t) =>
            t.id === existing.id
              ? { ...t, message, payload: event, count: (t.count ?? 1) + 1 }
              : t,
          );
        }
      }
      return [...prev.slice(-4), { id, type: event.type, message, payload: event }];
    });

    setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 5000);
  }, []);

  // 不再自開 SSE（會與 AppShell 的全域連線重複）；改聽全域 window 事件。
  useEffect(() => {
    const onSse = (e: Event) => handleEvent((e as CustomEvent).detail);
    window.addEventListener("ainote:sse", onSse);
    return () => window.removeEventListener("ainote:sse", onSse);
  }, [handleEvent]);

  const dismissArticleReady = useCallback(() => setArticleReadyDraft(null), []);
  const dismissToast = useCallback((id: string) => setToasts((prev) => prev.filter((t) => t.id !== id)), []);

  /** app 自己要說一句話（例如 Ctrl+S 的「已儲存」）：同型別只留一則，2.5 秒自己收 */
  const notify = useCallback((message: string) => {
    const id = Math.random().toString(36).slice(2);
    setToasts((prev) => [...prev.filter((t) => t.type !== "local").slice(-4), { id, type: "local", message, payload: {} }]);
    setTimeout(() => setToasts((prev) => prev.filter((t) => t.id !== id)), 2500);
  }, []);

  return { toasts, articleReadyDraft, dismissArticleReady, dismissToast, notify };
}
