"use client";

import { useCallback, useState } from "react";
import { Sidebar } from "./Sidebar";
import { SearchPill } from "./SearchPill";
import { GlobalSearch } from "@/components/ui/GlobalSearch";
import { useSSE } from "@/lib/hooks/useSSE";

export function AppShell({ children }: { children: React.ReactNode }) {
  const [searchOpen, setSearchOpen] = useState(false);

  // 全 app 唯一的 SSE 連線：掛在 shell（所有頁面都在其下），事件經由 window 廣播扇出。
  // 過去只掛在首頁 → 停在 /notes 等頁時完全收不到狀態更新、清單在批量分析期間凍結
  // （2026-07-11）。noop handler：實際分發靠 useSSE 內部 dispatch 的 window 事件。
  useSSE(useCallback(() => {}, []));

  return (
    <>
      <Sidebar />

      {/* Persistent top search pill */}
      <div
        className="fixed top-0 left-[200px] right-0 flex justify-center px-6 pt-4 pb-2 pointer-events-none"
        style={{ zIndex: 35 }}
      >
        <div className="w-full max-w-[720px] pointer-events-auto">
          <SearchPill onOpen={() => setSearchOpen(true)} />
        </div>
      </div>

      {/* Main content — offset for sidebar + search pill */}
      <main className="ml-[200px] pt-[80px] min-h-screen w-[calc(100%-200px)] relative">
        {children}
      </main>

      {/* Global search overlay */}
      <GlobalSearch open={searchOpen} onClose={() => setSearchOpen(false)} />
    </>
  );
}
