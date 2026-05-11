"use client";

import { useState, useCallback } from "react";
import { useSSE } from "./useSSE";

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

  useSSE(handleEvent);

  const dismissArticleReady = useCallback(() => setArticleReadyDraft(null), []);
  const dismissToast = useCallback((id: string) => setToasts((prev) => prev.filter((t) => t.id !== id)), []);

  return { toasts, articleReadyDraft, dismissArticleReady, dismissToast };
}
