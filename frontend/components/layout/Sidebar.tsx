"use client";

import Link from "next/link";
import { useModKey, type ModKey } from "@/lib/kbd";
import Image from "next/image";
import { usePathname } from "next/navigation";
import { Icon, type IconName } from "@/components/ui/Icon";
import { SystemStatusLight } from "./SystemStatusLight";

/**
 * 筍記導覽：照筍的生長順序排——收成（長出來的文章）、種下（丟筆記）、長出（主題）、問問（AI 對話）。
 * 1008 epx 以上顯示字；以下收成 56 epx 圖示欄，最窄 480 還塞得下。快捷鍵寫在慢路旁邊（Ctrl+1–4）。
 */
export const NAV_ALL = [
  { id: "harvest", href: "/harvest", icon: "auto_stories", label: "收成", key: "1" },
  { id: "notes",   href: "/notes",   icon: "sprout",       label: "種下", key: "2" },
  { id: "map",     href: "/map",     icon: "hub",          label: "長出", key: "3" },
  { id: "chat",    href: "/chat",    icon: "chat",         label: "問問", key: "4" },
] satisfies { id: string; href: string; icon: IconName; label: string; key: string }[];

function isActive(pathname: string, href: string): boolean {
  if (href === "/") return pathname === "/";
  if (href === "/harvest") return pathname === "/" || pathname.startsWith("/harvest") || pathname.startsWith("/drafts");
  return pathname.startsWith(href);
}

function NavRow({
  href, icon, label, active, shortcut, onClick, mod,
}: { href: string; icon: IconName; label: string; active: boolean; shortcut?: string; onClick?: () => void; mod: ModKey }) {
  const title = shortcut ? `${label}　${mod}+${shortcut}` : label;
  return (
    <Link
      href={href}
      aria-label={title}
      title={title}
      aria-current={active ? "page" : undefined}
      onClick={onClick}
      className="flex items-center gap-3 h-10 rounded-xl justify-center nav:justify-start px-0 nav:px-3 nav-row"
      style={{
        backgroundColor: active ? "var(--accent-soft)" : "transparent",
        color: active ? "var(--accent-ink)" : "var(--ink-2)",
        textDecoration: "none",
        fontWeight: active ? 700 : 500,
      }}
    >
      <Icon name={icon} size={20} />
      <span className="hidden nav:inline text-[14px]">{label}</span>
      {shortcut && (
        <span className="hidden nav:inline ml-auto text-[11px] font-medium" style={{ color: "var(--ink-4)" }}>
          {mod}+{shortcut}
        </span>
      )}
    </Link>
  );
}

export function Sidebar({ onSearch }: { onSearch: () => void }) {
  const pathname = usePathname();
  const mod = useModKey();

  return (
    <aside
      aria-label="主要導覽"
      className="fixed left-0 top-0 h-full w-[56px] nav:w-[220px] flex flex-col py-4 nav:py-6 px-2 nav:px-3 gap-1 z-[var(--z-sidebar)]"
      style={{
        background: "var(--sidebar)",
        backdropFilter: "blur(18px)",
        WebkitBackdropFilter: "blur(18px)",
        borderRight: "1px solid var(--line-2)",
      }}
    >
      {/* Brand */}
      <Link
        href="/harvest"
        aria-label="筍記 首頁"
        className="flex items-center gap-2.5 h-10 mb-3 justify-center nav:justify-start nav:px-2"
        style={{ textDecoration: "none" }}
      >
        <span className="w-8 h-8 rounded-lg overflow-hidden flex items-center justify-center shrink-0">
          <Image src="/sunji-mark.png" alt="" width={32} height={32} className="object-contain" />
        </span>
        <span className="hidden nav:inline" style={{ fontSize: 17, fontWeight: 700, color: "var(--ink)" }}>筍記</span>
      </Link>

      {/* 搜尋：窄時只剩圖示，寬時是一顆帶快捷鍵的按鈕 */}
      <button
        type="button"
        onClick={onSearch}
        aria-label={`搜尋　${mod}+K`}
        title={`搜尋　${mod}+K`}
        className="nav-row flex items-center gap-3 h-10 rounded-xl mb-2 justify-center nav:justify-start px-0 nav:px-3"
        style={{ backgroundColor: "var(--paper)", color: "var(--ink-3)", border: "1px solid var(--line-2)" }}
      >
        <Icon name="search" size={18} />
        <span className="hidden nav:inline text-[13px] flex-1 text-left">搜尋</span>
        <span className="hidden nav:inline text-[11px]" style={{ color: "var(--ink-4)" }}>{mod}+K</span>
      </button>

      {NAV_ALL.map(({ href, icon, label, key }) => (
        <NavRow key={href} href={href} icon={icon} label={label} shortcut={key} active={isActive(pathname, href)} mod={mod} />
      ))}

      <div className="flex-1" />

      <div className="flex flex-col gap-1 pt-2" style={{ borderTop: "1px solid var(--line)" }}>
        <div className="flex items-center gap-2 justify-center nav:justify-start nav:px-1">
          <SystemStatusLight />
          <span className="hidden nav:inline text-[12px]" style={{ color: "var(--ink-4)" }}>系統狀態</span>
        </div>
        <NavRow href="/settings" icon="settings" label="設定" active={pathname.startsWith("/settings")} mod={mod} />
      </div>
    </aside>
  );
}
