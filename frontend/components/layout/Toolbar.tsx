"use client";

import Link from "next/link";
import Image from "next/image";
import { useModKey } from "@/lib/kbd";
import { Icon } from "@/components/ui/Icon";
import { SystemStatusLight } from "./SystemStatusLight";

/**
 * 頂部工具列（設計系統「版面」）：高 52、按鈕高 32、圖示 16。
 * 左邊側欄開關與 Logo，中間搜尋框（最寬 520），右邊系統狀態，最右一顆主要按鈕「新筆記」。
 */
export function Toolbar({
  collapsed, onToggleSidebar, onSearch, onCapture,
}: {
  collapsed: boolean;
  onToggleSidebar: () => void;
  onSearch: () => void;
  onCapture: () => void;
}) {
  const mod = useModKey();
  const sidebarTip = collapsed ? "展開側欄，顯示每一頁的名字" : "把側欄收成一排圖示";
  return (
    <header aria-label="工具列" className="app-toolbar">
      <div className="flex items-center gap-1 shrink-0">
        <button
          type="button"
          onClick={onToggleSidebar}
          className="btn-icon hidden nav:inline-flex"
          aria-label={sidebarTip}
          title={sidebarTip}
        >
          <Icon name="left_panel_close" size={16} />
        </button>
        <Link href="/harvest" aria-label="筍記 首頁" className="app-brand">
          <Image src="/sunji-mark.png" alt="" width={22} height={22} />
          <span className="hidden mid:inline">筍記</span>
        </Link>
      </div>

      <div className="flex-1 flex justify-center min-w-0">
        <button
          type="button"
          onClick={onSearch}
          className="search-field"
          aria-label={`搜尋筆記與文章　${mod}+K`}
          title="用關鍵字或一句話找筆記與文章"
        >
          <Icon name="search" size={16} />
          <span className="placeholder flex-1 truncate">搜尋筆記與文章</span>
          <span className="kbd mr-1">{mod}+K</span>
        </button>
      </div>

      <div className="flex items-center gap-1 shrink-0">
        <SystemStatusLight />
        {/* 淡綠：實心綠只留給每頁唯一的主動作，頂列這顆每頁都在，不搶頁面的主角 */}
        <button
          type="button"
          onClick={onCapture}
          className="btn btn-accent-soft"
          title={`寫一則新筆記　${mod}+N`}
        >
          <Icon name="add" size={16} />
          <span className="hidden mid:inline">新筆記</span>
        </button>
      </div>
    </header>
  );
}
