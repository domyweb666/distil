"use client";

import { useEffect } from "react";
import { Icon } from "@/components/ui/Icon";

interface SearchPillProps {
  onOpen: () => void;
}

export function SearchPill({ onOpen }: SearchPillProps) {
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        onOpen();
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [onOpen]);

  return (
    <button
      type="button"
      onClick={onOpen}
      className="w-full max-w-[720px] flex items-center gap-3 px-4 py-2.5 rounded-full transition-colors"
      style={{ background: "var(--canvas-dim)", color: "var(--ink-4)" }}
    >
      <Icon name="search" style={{ fontSize: 18 }} />
      <span className="text-[13.5px] flex-1 text-left" style={{ color: "var(--ink-3)" }}>
        快速開啟筆記、草稿⋯
      </span>
      <span
        className="font-mono text-[10px] px-1.5 py-0.5 rounded shrink-0"
        style={{ background: "var(--paper)", color: "var(--ink-3)", border: "1px solid var(--line-2)" }}
      >
        ⌘ K
      </span>
    </button>
  );
}
