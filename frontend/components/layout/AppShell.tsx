"use client";

import { useState } from "react";
import { usePathname } from "next/navigation";
import { Sidebar } from "./Sidebar";
import { SearchPill } from "./SearchPill";
import { ChatDrawer } from "./ChatDrawer";
import { GlobalSearch } from "@/components/ui/GlobalSearch";

export function AppShell({ children }: { children: React.ReactNode }) {
  const [searchOpen, setSearchOpen] = useState(false);
  const [chatOpen, setChatOpen] = useState(false);
  const pathname = usePathname();

  // Don't show chat FAB on chat page
  const showFab = pathname !== "/chat";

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
      <main
        className="ml-[200px] pt-[80px] min-h-screen w-[calc(100%-200px)] relative"
      >
        {children}
      </main>

      {/* Global search overlay */}
      <GlobalSearch open={searchOpen} onClose={() => setSearchOpen(false)} />

      {/* Chat FAB */}
      {showFab && !chatOpen && (
        <button
          type="button"
          onClick={() => setChatOpen(true)}
          title="AI 對話"
          aria-label="打開 AI 助理"
          className="fixed right-5 bottom-5 w-12 h-12 rounded-full flex items-center justify-center hover-lift"
          style={{
            background: "var(--ink)",
            color: "var(--paper)",
            boxShadow: "0 10px 28px -8px rgba(0,0,0,.35)",
            zIndex: 30,
          }}
        >
          <span className="material-symbols-outlined msf" style={{ fontSize: 22 }}>chat</span>
        </button>
      )}

      {/* Chat drawer */}
      <ChatDrawer open={chatOpen} onClose={() => setChatOpen(false)} />
    </>
  );
}
