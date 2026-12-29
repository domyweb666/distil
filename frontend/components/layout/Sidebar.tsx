"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useModKey, type ModKey } from "@/lib/kbd";
import { useSupportUnread } from "@/lib/support/store";
import { Icon, type IconName } from "@/components/ui/Icon";

/**
 * 筍記導覽：照筍的生長順序排——收成（長出來的文章）、種下（丟筆記）、長出（主題）、問問（AI 對話）。
 * 側欄在頂部工具列下面；可以收成 56 的圖示欄（工具列左上那顆），視窗窄於 1008 時一律是圖示欄。
 * 快捷鍵寫在項目右邊的小膠囊裡（Ctrl+1–4）。
 */
export const NAV_ALL = [
  { id: "harvest", href: "/harvest", icon: "auto_stories", label: "收成", key: "1" },
  { id: "notes",   href: "/notes",   icon: "sprout",       label: "種下", key: "2" },
  { id: "map",     href: "/map",     icon: "hub",          label: "長出", key: "3" },
  { id: "chat",    href: "/chat",    icon: "chat",         label: "問問", key: "4" },
] satisfies { id: string; href: string; icon: IconName; label: string; key: string }[];

/** 側欄外的頁面歸到它在「筆記的一生」裡屬於的那一站，進去後側欄還是有一項亮著 */
const OWNED_BY: Record<string, string[]> = {
  "/harvest": ["/harvest", "/drafts", "/books", "/write"],
  "/notes": ["/notes", "/import"],
  "/map": ["/map", "/discoveries"],
  "/chat": ["/chat"],
  "/settings": ["/settings", "/writing-styles", "/guide", "/support"],
};

export function isActive(pathname: string, href: string): boolean {
  if (href === "/harvest" && pathname === "/") return true;
  return (OWNED_BY[href] ?? [href]).some((p) => pathname === p || pathname.startsWith(p + "/"));
}

function NavItem({
  href, icon, label, active, shortcut, mod, coach, unread = 0,
}: { href: string; icon: IconName; label: string; active: boolean; shortcut?: string; mod: ModKey; coach: string; unread?: number }) {
  const title = shortcut ? `${label}　${mod}+${shortcut}` : unread ? `${label}，${unread} 則新回覆` : label;
  return (
    <Link
      href={href}
      aria-label={title}
      title={title}
      aria-current={active ? "page" : undefined}
      className="nav-item"
      data-coach={coach}
    >
      <Icon name={icon} size={16} />
      <span className="nav-label">{label}</span>
      {unread > 0 && <span className="nav-badge" aria-hidden="true">{unread > 99 ? "99+" : unread}</span>}
      {shortcut && <span className="kbd">{mod}+{shortcut}</span>}
    </Link>
  );
}

export function Sidebar({ collapsed }: { collapsed: boolean }) {
  const pathname = usePathname();
  const mod = useModKey();
  const unread = useSupportUnread();

  return (
    <aside aria-label="主要導覽" className={`app-sidebar${collapsed ? " is-rail" : ""}`}>
      {NAV_ALL.map(({ id, href, icon, label, key }) => (
        <NavItem key={href} coach={`nav.${id}`} href={href} icon={icon} label={label} shortcut={key} active={isActive(pathname, href)} mod={mod} />
      ))}
      <div className="flex-1" />
      <NavItem coach="nav.settings" href="/settings" icon="settings" label="設定" active={isActive(pathname, "/settings")} mod={mod} unread={unread} />
    </aside>
  );
}
