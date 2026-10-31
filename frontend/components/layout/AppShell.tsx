"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Sidebar, NAV_ALL } from "./Sidebar";
import { GlobalSearch } from "@/components/ui/GlobalSearch";
import { useSSE } from "@/lib/hooks/useSSE";
import { useNotifications } from "@/lib/hooks/useNotifications";
import { ToastStack } from "@/components/ui/ToastStack";
import { ArticleReadyBanner } from "@/components/home/ArticleReadyBanner";

/** 全 app 快捷鍵（寫在側欄的慢路旁邊）：Ctrl+K 搜尋、Ctrl+1–4 切頁、Ctrl+N 種下一則。 */
export function AppShell({ children }: { children: React.ReactNode }) {
  const [searchOpen, setSearchOpen] = useState(false);
  const router = useRouter();

  // 全 app 唯一的 SSE 連線：掛在 shell（所有頁面都在其下），事件經由 window 廣播扇出。
  useSSE(useCallback(() => {}, []));
  // 全域通知：SSE toast + 「文章長出來了」橫幅，原本只掛在筆記頁，停在別頁會漏看
  const { toasts, articleReadyDraft, dismissArticleReady, dismissToast } = useNotifications();

  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (!(e.metaKey || e.ctrlKey) || e.altKey) return;
      const k = e.key.toLowerCase();
      if (k === "k") { e.preventDefault(); setSearchOpen(true); return; }
      if (k === "n") {
        e.preventDefault();
        router.push("/harvest");
        // 收成頁掛了監聽：把游標放進「丟一則筆記」
        window.setTimeout(() => window.dispatchEvent(new CustomEvent("sunji:capture")), 60);
        return;
      }
      const nav = NAV_ALL.find((n) => n.key === k);
      if (nav) { e.preventDefault(); router.push(nav.href); }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [router]);

  return (
    <>
      <Sidebar onSearch={() => setSearchOpen(true)} />

      <main className="ml-[56px] nav:ml-[220px] min-h-screen w-[calc(100%-56px)] nav:w-[calc(100%-220px)] relative">
        {children}
      </main>

      <GlobalSearch open={searchOpen} onClose={() => setSearchOpen(false)} />
      <ToastStack toasts={toasts} onDismiss={dismissToast} />
      {articleReadyDraft && <ArticleReadyBanner draft={articleReadyDraft} onDismiss={dismissArticleReady} />}
    </>
  );
}
