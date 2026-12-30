"use client";

import { useCallback, useEffect, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import { Sidebar, NAV_ALL } from "./Sidebar";
import { Toolbar } from "./Toolbar";
import { GlobalSearch } from "@/components/ui/GlobalSearch";
import { useSSE } from "@/lib/hooks/useSSE";
import { useNotifications } from "@/lib/hooks/useNotifications";
import { Toaster } from "@/components/ui/Toaster";
import { ConfirmHost } from "@/components/ui/ConfirmHost";
import { SyncPrompt } from "@/components/ui/SyncPrompt";
import { CoachProvider } from "@/components/coach/CoachProvider";
import { toast } from "@/lib/toast";
import { ArticleReadyBanner } from "@/components/home/ArticleReadyBanner";
import { api } from "@/lib/api";
import { applyTheme, isTheme, readCachedTheme, THEME_EVENT, type Theme } from "@/lib/theme";
import { isDesktopShell, rememberPath } from "@/lib/shell";
import { checkUnread } from "@/lib/support/store";

/** 右鍵落在這些地方就放行 WebView2 預設選單（剪下、複製、貼上要用）。 */
const EDITABLE_SELECTOR = 'input, textarea, [contenteditable="true"], [contenteditable=""], [data-native-context-menu]';

const SIDEBAR_KEY = "sunji-sidebar-collapsed";

/** 目前的路徑，去掉結尾斜線（桌面版靜態匯出開了 trailingSlash，網址會是 /notes/）。 */
function currentPath(): string {
  return window.location.pathname.replace(/\/$/, "") || "/";
}

/**
 * 全 app 快捷鍵（寫在側欄的慢路旁邊）：Ctrl+K 搜尋、Ctrl+1–4 切頁、Ctrl+N 種下一則。
 * 殼層行為（.uiux-win/04-互動/技術選型決定.md 多米勾「補」的）也掛這裡：
 * 色調跟系統、記住上次頁面、攔瀏覽器預設鍵（Ctrl+S／P／F、F5）、攔 WebView2 預設右鍵。
 */
export function AppShell({ children }: { children: React.ReactNode }) {
  const [searchOpen, setSearchOpen] = useState(false);
  // 側欄收成圖示欄：記在這台電腦上。首繪先當展開的，掛上後再讀，避免 hydration 對不上
  const [collapsed, setCollapsed] = useState(false);
  useEffect(() => {
    try { setCollapsed(localStorage.getItem(SIDEBAR_KEY) === "1"); } catch { /* 讀不到就維持展開 */ }
  }, []);
  const toggleSidebar = useCallback(() => {
    setCollapsed((v) => {
      try { localStorage.setItem(SIDEBAR_KEY, v ? "0" : "1"); } catch { /* 記不住就下次再收一次 */ }
      return !v;
    });
  }, []);
  const router = useRouter();
  const pathname = usePathname();

  // 全 app 唯一的 SSE 連線：掛在 shell（所有頁面都在其下），事件經由 window 廣播扇出。
  useSSE(useCallback(() => {}, []));
  // 全域通知：SSE toast + 「文章長出來了」橫幅，原本只掛在筆記頁，停在別頁會漏看
  const { articleReadyDraft, dismissArticleReady } = useNotifications();

  // ── 色調：後端 ui_theme 是事實來源，localStorage 只是首繪前的快取 ──
  useEffect(() => {
    let theme: Theme = readCachedTheme();
    let cancelled = false;
    api.settings.get()
      .then((s) => {
        if (cancelled || !isTheme(s.ui_theme)) return;
        theme = s.ui_theme;
        applyTheme(theme);
      })
      .catch(() => { /* 後端還沒醒：先用快取，下次進頁再對 */ });

    // 設定頁改了色調會廣播；「跟系統」時還要聽系統深淺色切換
    const onTheme = (e: Event) => { theme = (e as CustomEvent<Theme>).detail; };
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const onSystem = () => { if (theme === "system") applyTheme("system"); };
    window.addEventListener(THEME_EVENT, onTheme);
    mq.addEventListener("change", onSystem);
    return () => {
      cancelled = true;
      window.removeEventListener(THEME_EVENT, onTheme);
      mq.removeEventListener("change", onSystem);
    };
  }, []);

  // ── 支援對話：啟動、視窗回到前景時看有沒有新回覆（有節流；沒傳過訊息的人後端不會連網）──
  useEffect(() => {
    const check = () => {
      if (!document.hidden) void checkUnread(() => router.push("/support"));
    };
    check();
    window.addEventListener("focus", check);
    document.addEventListener("visibilitychange", check);
    return () => {
      window.removeEventListener("focus", check);
      document.removeEventListener("visibilitychange", check);
    };
  }, [router]);

  // ── 記住停在哪一頁：重開時 app/page.tsx 讀回去 ──
  //    不用 useSearchParams（root layout 下會逼靜態匯出包 Suspense），直接讀 location
  //    只做一次的參數不記：/chat?q= 重開會再問一次 AI（重複對話、白花額度），?focus= 會再搶一次焦點
  useEffect(() => {
    if (!pathname) return;
    const params = new URLSearchParams(window.location.search);
    params.delete("focus");
    if (currentPath() === "/chat") params.delete("q");
    const qs = params.toString();
    rememberPath(window.location.pathname + (qs ? `?${qs}` : ""));
  }, [pathname]);

  // 新筆記（Ctrl+N、工具列最右那顆）：這頁有捕捉框（種下、收成）就發 sunji:capture，
  // 捕捉框聽到會聚焦＋撐開（已經有游標時只呼叫 focus() 不會觸發 onFocus，框撐不開）；
  // 別頁跳到種下頁，帶 ?focus=capture 讓種下頁掛好後自己叫捕捉框（不用計時器賽跑）
  const capture = useCallback(() => {
    const p = currentPath();
    if (p === "/notes" || p === "/harvest" || p === "/") {
      document.querySelector<HTMLElement>("[data-capture-input]")?.focus();
      window.dispatchEvent(new CustomEvent("sunji:capture"));
    } else {
      router.push("/notes?focus=capture");
    }
  }, [router]);

  // 同一頁換網址參數不會重新掛載頁面（例如已經在問問，又從 Ctrl+K 選「用 AI 找」）。
  // 等網址真的換好再把頁面整個重掛，頁面才讀得到新參數。最多等一秒，等不到也照重掛
  const [pageEpoch, setPageEpoch] = useState(0);
  const remountTo = useCallback((href: string) => {
    const target = new URL(href, window.location.origin);
    const want = target.searchParams.toString();
    const wantPath = target.pathname.replace(/\/$/, "") || "/";
    router.push(href);
    let frames = 0;
    const tick = () => {
      const here = new URLSearchParams(window.location.search).toString();
      if ((currentPath() === wantPath && here === want) || ++frames > 60) {
        setPageEpoch((n) => n + 1);
        return;
      }
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  }, [router]);

  // ── 鍵盤 ──
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      // F5／Ctrl+R 在 WebView2 會整個 app 重新載入，筆記打到一半就沒了
      if (e.key === "F5") { e.preventDefault(); return; }
      if (!(e.metaKey || e.ctrlKey) || e.altKey) return;
      const k = e.key.toLowerCase();
      if (k === "r") { e.preventDefault(); return; }
      // Ctrl+S：瀏覽器會跳「另存網頁」。app 本來就自動存，這裡把排隊中的存檔立刻送出，
      // 然後告訴使用者「已儲存」——使用者按這個鍵要的只是安心
      if (k === "s") {
        e.preventDefault();
        window.dispatchEvent(new CustomEvent("sunji:save"));
        toast("已儲存", { tone: "ok", key: "saved", duration: 2500 });
        return;
      }
      // Ctrl+P：列印整個 app 畫面沒有意義（文章匯出在文章工具列）
      if (k === "p") { e.preventDefault(); return; }
      // Ctrl+F／Ctrl+K：開 app 自己的搜尋，不要瀏覽器的「在頁面中尋找」
      if (k === "f" || k === "k") { e.preventDefault(); setSearchOpen(true); return; }
      if (k === "n") { e.preventDefault(); capture(); return; }
      const nav = NAV_ALL.find((n) => n.key === k);
      if (nav) { e.preventDefault(); router.push(nav.href); }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [router, capture]);

  // ── 右鍵：桌面版攔掉 WebView2 預設選單（上一頁、重新載入、檢查），
  //    可編輯區、選了字的地方、app 自己畫的選單（已 preventDefault）放行 ──
  useEffect(() => {
    if (!isDesktopShell()) return;
    const handler = (e: MouseEvent) => {
      if (e.defaultPrevented) return;
      const target = e.target as HTMLElement | null;
      if (target?.closest(EDITABLE_SELECTOR)) return;
      if ((window.getSelection()?.toString() ?? "").length > 0) return;
      e.preventDefault();
    };
    document.addEventListener("contextmenu", handler);
    return () => document.removeEventListener("contextmenu", handler);
  }, []);

  return (
    <CoachProvider>
      <Toolbar
        collapsed={collapsed}
        onToggleSidebar={toggleSidebar}
        onSearch={() => setSearchOpen(true)}
        onCapture={capture}
      />
      <Sidebar collapsed={collapsed} />

      <main key={pageEpoch} className={`app-main${collapsed ? " is-rail" : ""}`}>
        {children}
      </main>

      <GlobalSearch open={searchOpen} onClose={() => setSearchOpen(false)} onRemountTo={remountTo} />
      <Toaster />
      <SyncPrompt />
      <ConfirmHost />
      {articleReadyDraft && <ArticleReadyBanner draft={articleReadyDraft} onDismiss={dismissArticleReady} />}
    </CoachProvider>
  );
}
