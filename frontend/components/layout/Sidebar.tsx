"use client";

import Link from "next/link";
import Image from "next/image";
import { usePathname } from "next/navigation";
import { SystemStatusLight } from "./SystemStatusLight";

/** Map design route-ids to Next.js path prefixes */
const NAV_ALL = [
  { id: "home",   href: "/",        icon: "edit_note",    label: "首頁"    },
  { id: "notes",  href: "/notes",   icon: "inventory_2",  label: "筆記"    },
  { id: "drafts", href: "/drafts",  icon: "auto_stories", label: "草稿"    },
  { id: "chat",   href: "/chat",    icon: "chat",         label: "AI 對話" },
];

function isActive(pathname: string, href: string): boolean {
  if (href === "/") return pathname === "/";
  return pathname.startsWith(href);
}

/** 導覽列（icon + 文字）。active 時整列填墨色底。 */
function NavRow({
  href, icon, label, active,
}: { href: string; icon: string; label: string; active: boolean }) {
  return (
    <Link
      href={href}
      aria-label={label}
      aria-current={active ? "page" : undefined}
      className="flex items-center gap-3 h-10 px-3 rounded-xl transition-colors"
      style={{
        background: active ? "var(--ink)" : "transparent",
        color: active ? "var(--paper)" : "var(--ink-2)",
        textDecoration: "none",
      }}
    >
      <span className={"material-symbols-outlined shrink-0" + (active ? " msf" : "")} style={{ fontSize: 20 }}>
        {icon}
      </span>
      <span className="text-[13.5px] font-medium">{label}</span>
    </Link>
  );
}

export function Sidebar() {
  const pathname = usePathname();

  return (
    <aside
      aria-label="主要導覽"
      className="fixed left-0 top-0 h-full w-[200px] flex flex-col py-6 px-3 gap-1 z-50"
      style={{ background: "transparent" }}
    >
      {/* Brand */}
      <Link
        href="/"
        aria-label="Distil 首頁"
        className="flex items-center gap-2.5 px-2 h-10 mb-4"
        style={{ textDecoration: "none" }}
      >
        <span
          className="w-9 h-9 rounded-xl flex items-center justify-center shrink-0"
          style={{ background: "var(--paper)", border: "1px solid var(--line)" }}
        >
          <Image src="/distil-mark.svg" alt="" width={24} height={17} className="object-contain" />
        </span>
        <span className="font-serif" style={{ fontSize: 18, color: "var(--ink)", letterSpacing: "-0.01em" }}>Distil</span>
      </Link>

      {/* Nav items */}
      {NAV_ALL.map(({ href, icon, label }) => (
        <NavRow key={href} href={href} icon={icon} label={label} active={isActive(pathname, href)} />
      ))}

      <div className="flex-1" />

      {/* Footer: 狀態燈 + 設定 + 使用者 */}
      <div className="flex flex-col gap-1 pt-2" style={{ borderTop: "1px solid var(--line)" }}>
        <div className="flex items-center gap-2 px-1">
          <SystemStatusLight />
          <span className="text-[12px]" style={{ color: "var(--ink-4)" }}>系統狀態</span>
        </div>

        <NavRow href="/settings" icon="settings" label="設定" active={pathname.startsWith("/settings")} />

        <div className="flex items-center gap-3 h-10 px-3">
          <span
            className="w-8 h-8 rounded-full flex items-center justify-center font-mono text-[11px] font-medium shrink-0"
            style={{ background: "var(--canvas-dim)", color: "var(--ink)" }}
          >
            JL
          </span>
        </div>
      </div>
    </aside>
  );
}
