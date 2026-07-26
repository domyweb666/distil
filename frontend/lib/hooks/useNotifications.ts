"use client";

import { useState, useCallback, useEffect } from "react";

export type ToastNotification = {
  id: string;
  type: string;
  message: string;
  payload: Record<string, unknown>;
};

export type ArticleReadyDraft = { draft_id: string; title: string };

/** SSE-backed toast + banner state. */
export function useNotifications() {
  const [toasts, setToasts] = useState<ToastNotification[]>([]);
  const [articleReadyDraft, setArticleReadyDraft] = useState<ArticleReadyDraft | null>(null);

  const handleEvent = useCallback((event: Record<string, unknown> & { type: string }) => {
    const id = Math.random().toString(36).slice(2);

    if (event.type === "article_ready") {
      setArticleReadyDraft({
        draft_id: event.draft_id as string,
        title: (event.title as string) || "新草稿已就緒",
      });
    }

    const messages: Record<string, string> = {
      article_ready: `草稿已就緒：「${event.title || "新草稿"}」`,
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

    setToasts((prev) => [
      ...prev.slice(-4),
      { id, type: event.type, message: messages[event.type] || event.type, payload: event },
    ]);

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

  return { toasts, articleReadyDraft, dismissArticleReady, dismissToast };
}
