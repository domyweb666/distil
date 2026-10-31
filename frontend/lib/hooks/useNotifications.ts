"use client";

import { useState, useCallback, useEffect } from "react";
import { toast } from "@/lib/toast";

export type ArticleReadyDraft = { draft_id: string; title: string };

/**
 * SSE 事件 → 全站 toast（lib/toast）＋「文章長出來了」橫幅。
 * 使用者沒發起的背景工作（每篇筆記分析完成、發現新連結）不再彈 toast，交給側欄狀態燈（審查 #58）。
 */
export function useNotifications() {
  const [articleReadyDraft, setArticleReadyDraft] = useState<ArticleReadyDraft | null>(null);

  const handleEvent = useCallback((event: Record<string, unknown> & { type: string }) => {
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
        ? `風格改寫完成（有風險：${(event.warnings as string[]).join("；")}）：「${event.title || "文章"}」`
        : `風格改寫完成：「${event.title || "文章"}」`,
      style_polish_failed: (event.message as string) || "風格改寫失敗",
      style_train_done: `風格訓練完成：「${event.style_name || "風格"}」抓到 ${Math.round(Number(event.readiness) || 0)}%`,
      style_train_failed: (event.message as string) || "風格訓練失敗",
      book_outline_done: `書籍目錄編好了：《${event.title || "新書"}》`,
      book_outline_failed: (event.message as string) || "書籍目錄生成失敗",
      book_chapter_done: `章節寫好了：「${event.title || "章節"}」`,
      book_chapter_failed: (event.message as string) || "章節生成失敗",
      book_write_all_done: `整本書生成完畢：完成 ${event.done ?? "?"} 章${Number(event.failed) ? `，${event.failed} 章失敗` : ""}`,
      book_write_all_failed: (event.message as string) || "全書生成中斷",
      error: "處理時發生錯誤",
    };

    // 白名單：SSE 也送 note_status_changed 這種每篇筆記每個步驟都發的進度事件，
    // 過去 fallback 成 `event.type` 直接把型別名當文案彈出來——匯入時每秒好幾則、
    // 關掉一則立刻補一則，看起來就是關不掉（2026-08-16）。沒有對應文案就不彈。
    const message = messages[event.type];
    if (!message) return;
    const failed = event.type === "error" || event.type.endsWith("_failed");
    // 要讀的（完成了什麼）給 8 秒；失敗 6 秒；同型別連發只留一則
    toast(message, { tone: failed ? "error" : "ok", duration: failed ? 6000 : 8000, key: `sse:${event.type}` });
  }, []);

  // 不再自開 SSE（會與 AppShell 的全域連線重複）；改聽全域 window 事件。
  useEffect(() => {
    const onSse = (e: Event) => handleEvent((e as CustomEvent).detail);
    window.addEventListener("ainote:sse", onSse);
    return () => window.removeEventListener("ainote:sse", onSse);
  }, [handleEvent]);

  const dismissArticleReady = useCallback(() => setArticleReadyDraft(null), []);

  return { articleReadyDraft, dismissArticleReady };
}
