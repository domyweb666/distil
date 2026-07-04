"use client";

import { useEffect, useRef, useState, useCallback } from "react";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";

const RECENT_SEARCHES = ["向量檢索", "prompt caching", "SSE 重連"];

const QUICK_ACTIONS: { label: string; icon: string; href: string; accent?: boolean }[] = [
  { label: "瀏覽所有筆記", icon: "inventory_2", href: "/notes" },
  { label: "用 AI 搜尋我的筆記", icon: "auto_awesome", href: "/chat", accent: true },
  { label: "查看知識缺漏", icon: "target", href: "/discoveries?tab=gap" },
];

function Kbd({ children }: { children: React.ReactNode }) {
  return (
    <span
      className="font-mono text-[10px] px-1.5 py-0.5 rounded"
      style={{ background: "var(--canvas-dim)", color: "var(--ink-3)" }}
    >
      {children}
    </span>
  );
}

interface GlobalSearchProps {
  open: boolean;
  onClose: () => void;
}

export function GlobalSearch({ open, onClose }: GlobalSearchProps) {
  const [q, setQ] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);
  const router = useRouter();

  // Fetch for live results when there's a query
  const { data: notesData } = useQuery({
    queryKey: ["search-notes", q],
    queryFn: () => api.search.query(q),
    enabled: open && q.trim().length >= 2,
    staleTime: 15_000,
  });

  const { data: draftsData } = useQuery({
    queryKey: ["search-drafts", q],
    queryFn: () => api.drafts.listAll("article"),
    enabled: open && q.trim().length >= 2,
    staleTime: 60_000,
  });

  useEffect(() => {
    if (open) {
      setTimeout(() => inputRef.current?.focus(), 50);
      setQ("");
    }
  }, [open]);

  const close = useCallback(() => {
    onClose();
    setQ("");
  }, [onClose]);

  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (e.key === "Escape") close();
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [close]);

  const go = useCallback(
    (href: string) => {
      close();
      router.push(href);
    },
    [close, router]
  );

  if (!open) return null;

  const query = q.trim().toLowerCase();
  const notes = !query
    ? []
    : (notesData ?? [])
        .filter((n) =>
          ((n.title ?? "") + " " + (n.summary ?? "") + " " + (n.tag_names ?? []).join(" "))
            .toLowerCase()
            .includes(query)
        )
        .slice(0, 6);
  const drafts = !query
    ? []
    : (draftsData ?? [])
        .filter((d) =>
          ((d.title ?? "") + " " + (d.status ?? "")).toLowerCase().includes(query)
        )
        .slice(0, 4);
  const total = notes.length + drafts.length;

  return (
    <div
      onClick={close}
      className="fixed inset-0 flex items-start justify-center px-4"
      style={{ background: "rgba(0,0,0,0.32)", zIndex: 60, paddingTop: "12vh" }}
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="paper flex flex-col overflow-hidden"
        style={{ width: "min(640px, 100%)", maxHeight: "70vh", boxShadow: "0 40px 100px -20px rgba(0,0,0,.4)" }}
      >
        {/* Input */}
        <div className="flex items-center gap-3 px-5 py-3.5 hairline-b">
          <span className="material-symbols-outlined" style={{ fontSize: 20, color: "var(--ink-3)" }}>search</span>
          <input
            ref={inputRef}
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="搜尋筆記、草稿⋯"
            className="flex-1 bg-transparent outline-none text-[15px]"
          />
          <Kbd>ESC</Kbd>
        </div>

        <div className="flex-1 overflow-y-auto">
          {/* Empty state / quick actions */}
          {!query && (
            <div className="p-5">
              <div
                className="font-mono text-[10px] uppercase tracking-[0.18em] mb-3"
                style={{ color: "var(--ink-3)" }}
              >
                最近搜尋
              </div>
              <div className="space-y-1">
                {RECENT_SEARCHES.map((s) => (
                  <button
                    key={s}
                    onClick={() => setQ(s)}
                    className="w-full text-left px-3 py-2 rounded-lg hover:bg-black/5 flex items-center gap-2.5"
                  >
                    <span className="material-symbols-outlined" style={{ fontSize: 15, color: "var(--ink-4)" }}>history</span>
                    <span className="text-[13.5px]">{s}</span>
                  </button>
                ))}
              </div>
              <div
                className="font-mono text-[10px] uppercase tracking-[0.18em] mt-5 mb-3"
                style={{ color: "var(--ink-3)" }}
              >
                快速動作
              </div>
              <div className="space-y-1">
                {QUICK_ACTIONS.map(({ label, icon, href, accent }) => (
                  <button
                    key={href}
                    onClick={() => go(href)}
                    className="w-full text-left px-3 py-2 rounded-lg hover:bg-black/5 flex items-center gap-2.5 text-[13.5px]"
                  >
                    <span
                      className={"material-symbols-outlined" + (accent ? " msf" : "")}
                      style={{ fontSize: 15, color: accent ? "var(--accent)" : "var(--ink-3)" }}
                    >
                      {icon}
                    </span>
                    {label}
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* No results */}
          {query && total === 0 && (
            <div className="p-10 text-center">
              <div className="text-[13px] mb-2" style={{ color: "var(--ink-3)" }}>
                沒有找到「{q}」的結果
              </div>
              <button onClick={() => go("/chat")} className="btn btn-ink mt-2 mx-auto">
                <span className="material-symbols-outlined msf" style={{ fontSize: 15 }}>auto_awesome</span>
                請 AI 幫我找
              </button>
            </div>
          )}

          {/* Notes results */}
          {notes.length > 0 && (
            <div className="p-3">
              <div
                className="font-mono text-[10px] uppercase tracking-[0.18em] px-2 mb-1.5"
                style={{ color: "var(--ink-3)" }}
              >
                筆記 · {notes.length}
              </div>
              {notes.map((n) => (
                <button
                  key={n.id}
                  onClick={() => go(`/notes?id=${n.id}`)}
                  className="w-full text-left px-3 py-2.5 rounded-lg hover:bg-black/5 block"
                >
                  <div className="flex items-center gap-2 mb-0.5">
                    <span className="font-serif font-medium text-[14px] truncate">{n.title ?? "(無標題)"}</span>
                  </div>
                  <div className="text-[12px] truncate" style={{ color: "var(--ink-3)" }}>{n.summary ?? ""}</div>
                </button>
              ))}
            </div>
          )}

          {/* Draft results */}
          {drafts.length > 0 && (
            <div className="p-3 hairline-t">
              <div
                className="font-mono text-[10px] uppercase tracking-[0.18em] px-2 mb-1.5"
                style={{ color: "var(--ink-3)" }}
              >
                草稿 · {drafts.length}
              </div>
              {drafts.map((d) => (
                <button
                  key={d.id}
                  onClick={() => go(`/drafts?id=${d.id}`)}
                  className="w-full text-left px-3 py-2.5 rounded-lg hover:bg-black/5 block"
                >
                  <div className="flex items-center gap-2 mb-0.5">
                    <span className="material-symbols-outlined" style={{ fontSize: 14, color: "var(--ink-4)" }}>auto_stories</span>
                    <span className="font-serif font-medium text-[14px] truncate">{d.title ?? "(無標題)"}</span>
                    <span className="chip ml-auto shrink-0">{d.status}</span>
                  </div>
                </button>
              ))}
            </div>
          )}
        </div>

        {/* Footer hints */}
        <div
          className="px-4 py-2.5 hairline-t flex items-center gap-3 font-mono text-[10px]"
          style={{ color: "var(--ink-4)" }}
        >
          <span className="flex items-center gap-1"><Kbd>↵</Kbd> 開啟</span>
          <span className="flex items-center gap-1"><Kbd>↑↓</Kbd> 選擇</span>
          <div className="flex-1" />
          <span>⌘ K 喚出搜尋</span>
        </div>
      </div>
    </div>
  );
}
