"use client";

import { useState } from "react";
import { Sidebar } from "./Sidebar";
import { SearchPill } from "./SearchPill";
import { GlobalSearch } from "@/components/ui/GlobalSearch";

export function AppShell({ children }: { children: React.ReactNode }) {
  const [searchOpen, setSearchOpen] = useState(false);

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
