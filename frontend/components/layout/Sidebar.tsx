"use client";

import Link from "next/link";
import Image from "next/image";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";

/** Map design route-ids to Next.js path prefixes */
const NAV_ALL = [
  { id: "home",          href: "/",               icon: "edit_note",      label: "首頁",    filled: true,  basic: true  },
  { id: "notes",         href: "/notes",           icon: "inventory_2",    label: "筆記",    filled: false, basic: true  },
  { id: "drafts",        href: "/drafts",          icon: "auto_stories",   label: "草稿",    filled: false, basic: true  },
  { id: "writing-styles",href: "/writing-styles",  icon: "brush",          label: "寫作風格", filled: false, basic: true  },
  { id: "clusters",      href: "/clusters",        icon: "category",       label: "叢集",    filled: false, basic: false },
  { id: "domains",       href: "/domains",         icon: "scatter_plot",   label: "領域圖",  filled: false, basic: false },
  { id: "graph",         href: "/graph",           icon: "hub",            label: "圖譜",    filled: false, basic: false },
  { id: "gaps",          href: "/gaps",            icon: "search_insights", label: "缺漏",   filled: false, basic: false },
  { id: "contradictions",href: "/contradictions",  icon: "difference",     label: "矛盾",    filled: false, basic: false },
  { id: "insight",       href: "/insights",        icon: "lightbulb",      label: "抽象連結", filled: false, basic: false },
  { id: "chat",          href: "/chat",            icon: "chat",           label: "AI 對話", filled: true,  basic: true  },
  { id: "import",        href: "/import",          icon: "download",       label: "匯入",    filled: false, basic: true  },
];

type SidebarMode = "basic" | "advanced";

function isActive(pathname: string, href: string): boolean {
  if (href === "/") return pathname === "/";
  return pathname.startsWith(href);
}

export function Sidebar() {
  const pathname = usePathname();
  const [mode, setMode] = useState<SidebarMode>("basic");

  useEffect(() => {
    const read = () => {
      const m = localStorage.getItem("sidebarMode");
      setMode(m === "advanced" ? "advanced" : "basic");
    };
    read();
    const onStorage = (e: StorageEvent) => {
      if (e.key === "sidebarMode") read();
    };
    window.addEventListener("storage", onStorage);
    window.addEventListener("sidebar-mode-change", read);
    return () => {
      window.removeEventListener("storage", onStorage);
      window.removeEventListener("sidebar-mode-change", read);
    };
  }, []);

  const navItems = mode === "advanced" ? NAV_ALL : NAV_ALL.filter((n) => n.basic);

  return (
    <aside
      aria-label="主要導覽"
      className="fixed left-0 top-0 h-full w-[72px] flex flex-col items-center py-8 gap-2 z-50"
      style={{ background: "transparent" }}
    >
      {/* Brand */}
      <Link
        href="/"
        title="Distil"
        aria-label="Distil 首頁"
        className="w-10 h-10 rounded-xl flex items-center justify-center mb-4"
        style={{ background: "var(--paper)", border: "1px solid var(--line)" }}
      >
        <Image src="/distil-mark.svg" alt="" width={28} height={20} className="object-contain" />
      </Link>

      {/* Nav items */}
      {navItems.map(({ href, icon, label, filled }) => {
        const active = isActive(pathname, href);
        return (
          <Link
            key={href}
            href={href}
            title={label}
            aria-label={label}
            aria-current={active ? "page" : undefined}
            className="w-11 h-11 rounded-xl flex items-center justify-center transition-colors"
            style={{
              background: active ? "var(--ink)" : "transparent",
              color: active ? "var(--paper)" : "var(--ink-3)",
            }}
          >
            <span
              className={"material-symbols-outlined " + (active && filled ? "msf" : active ? "msf" : "")}
              style={{ fontSize: 22 }}
            >
              {icon}
            </span>
          </Link>
        );
      })}

      <div className="flex-1" />

      {/* Settings */}
      {(() => {
        const active = pathname.startsWith("/settings");
        return (
          <Link
            href="/settings"
            title="設定"
            aria-label="設定"
            aria-current={active ? "page" : undefined}
            className="w-11 h-11 rounded-xl flex items-center justify-center transition-colors"
            style={{
              background: active ? "var(--ink)" : "transparent",
              color: active ? "var(--paper)" : "var(--ink-3)",
            }}
          >
            <span className="material-symbols-outlined" style={{ fontSize: 22 }}>settings</span>
          </Link>
        );
      })()}

      {/* User avatar */}
      <div
        className="w-9 h-9 rounded-full flex items-center justify-center font-mono text-[11px] font-medium"
        style={{ background: "var(--canvas-dim)", color: "var(--ink)" }}
      >
        JL
      </div>
    </aside>
  );
}
