"use client";

import { useEffect, useRef, useState, useCallback } from "react";
import { useModKey } from "@/lib/kbd";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { Icon, type IconName } from "@/components/ui/Icon";
import { Dialog } from "@/components/ui/Dialog";

// 真的最近搜尋（localStorage），取代原本寫死的假資料
const RECENT_KEY = "distil-recent-searches";

function loadRecent(): string[] {
  try {
    const raw = JSON.parse(localStorage.getItem(RECENT_KEY) ?? "[]");
    return Array.isArray(raw) ? raw.filter((s) => typeof s === "string").slice(0, 5) : [];
  } catch {
    return [];
  }
}

function saveRecent(q: string) {
  try {
    const list = [q, ...loadRecent().filter((s) => s !== q)].slice(0, 5);
    localStorage.setItem(RECENT_KEY, JSON.stringify(list));
  } catch { /* storage 不可用就算了 */ }
}

const QUICK_ACTIONS: { label: string; icon: IconName; href: string; accent?: boolean }[] = [
  { label: "瀏覽所有筆記", icon: "inventory_2", href: "/notes" },
  { label: "用 AI 搜尋我的筆記", icon: "auto_awesome", href: "/chat", accent: true },
  { label: "查看知識缺漏", icon: "target", href: "/discoveries?tab=gap" },
];

function Kbd({ children }: { children: React.ReactNode }) {
  return (
    <span
      className="tabular-nums text-xs px-1.5 py-0.5 rounded"
      style={{ background: "var(--ap-fill)", color: "var(--ap-text-2)" }}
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
  const mod = useModKey();
  const [q, setQ] = useState("");
  const [recent, setRecent] = useState<string[]>([]);
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const router = useRouter();
  // ↑↓ 移動的是哪一筆結果（審查 #31）；Enter 開這一筆
  const [activeIdx, setActiveIdx] = useState(0);

  // 打字停 200 ms 才查（審查 #31）：以前每個字元打一次 /search
  const [debouncedQ, setDebouncedQ] = useState("");
  useEffect(() => {
    const t = window.setTimeout(() => setDebouncedQ(q), 200);
    return () => window.clearTimeout(t);
  }, [q]);

  const { data: notesData } = useQuery({
    queryKey: ["search-notes", debouncedQ],
    queryFn: () => api.search.query(debouncedQ),
    enabled: open && debouncedQ.trim().length >= 2,
    staleTime: 15_000,
    placeholderData: (prev) => prev,
  });

  const { data: draftsData } = useQuery({
    queryKey: ["search-drafts"],
    queryFn: () => api.drafts.listAll("article"),
    enabled: open && debouncedQ.trim().length >= 2,
    staleTime: 60_000,
  });

  useEffect(() => {
    if (open) {
      setTimeout(() => inputRef.current?.focus(), 50);
      setQ("");
      setRecent(loadRecent());
    }
  }, [open]);

  const close = useCallback(() => {
    onClose();
    setQ("");
  }, [onClose]);


  const go = useCallback(
    (href: string) => {
      close();
      router.push(href);
    },
    [close, router]
  );

  // 點開搜尋結果才記錄（快速動作不算一次搜尋）
  const goResult = useCallback(
    (href: string) => {
      const term = q.trim();
      if (term) saveRecent(term);
      go(href);
    },
    [q, go]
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
  // 結果依畫面順序排成一條，↑↓ 在這條上走
  const hrefs = [
    ...notes.map((n) => `/notes?id=${n.id}`),
    ...drafts.map((d) => `/drafts#${d.id}`),
  ];
  const active = Math.min(activeIdx, Math.max(0, hrefs.length - 1));

  const onInputKey = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.nativeEvent.isComposing || hrefs.length === 0) return;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      const next = (active + (e.key === "ArrowDown" ? 1 : -1) + hrefs.length) % hrefs.length;
      setActiveIdx(next);
      listRef.current?.querySelector(`#gs-opt-${next}`)?.scrollIntoView({ block: "nearest" });
    } else if (e.key === "Enter") {
      e.preventDefault();
      goResult(hrefs[active]);
    }
  };

  return (
    <Dialog
      onClose={close}
      label="搜尋"
      placement="top"
      initialFocusRef={inputRef}
      scrimStyle={{ paddingTop: "12vh" }}
      className="paper flex flex-col overflow-hidden"
      style={{ width: "min(640px, 100%)", maxHeight: "70vh", boxShadow: "0 40px 100px -20px rgba(0,0,0,.4)" }}
    >
        {/* Input */}
        <div className="flex items-center gap-3 px-5 py-3.5 hairline-b">
          <Icon name="search" style={{ fontSize: 20, color: "var(--ap-text-2)" }} />
          <input
            ref={inputRef}
            value={q}
            onChange={(e) => { setQ(e.target.value); setActiveIdx(0); }}
            onKeyDown={onInputKey}
            role="combobox"
            aria-expanded={total > 0}
            aria-controls="gs-results"
            aria-activedescendant={total > 0 ? `gs-opt-${active}` : undefined}
            aria-label="搜尋筆記或文章"
            placeholder="輸入名稱，快速開啟筆記或文章⋯"
            className="flex-1 bg-transparent text-base"
          />
          <Kbd>ESC</Kbd>
        </div>

        <div className="flex-1 overflow-y-auto" ref={listRef} id="gs-results" role={query ? "listbox" : undefined}>
          {/* Empty state / quick actions */}
          {!query && (
            <div className="p-5">
              {recent.length > 0 && (
                <>
                  <div
                    className="tabular-nums text-xs uppercase tracking-[0.18em] mb-3"
                    style={{ color: "var(--ap-text-2)" }}
                  >
                    最近搜尋
                  </div>
                  <div className="space-y-1">
                    {recent.map((s) => (
                      <button
                        key={s}
                        onClick={() => setQ(s)}
                        className="w-full text-left px-3 py-2 rounded-lg ui-hover flex items-center gap-2.5"
                      >
                        <Icon name="history" style={{ fontSize: 15, color: "var(--ap-text-3)" }} />
                        <span className="text-sm">{s}</span>
                      </button>
                    ))}
                  </div>
                </>
              )}
              <div
                className={"tabular-nums text-xs uppercase tracking-[0.18em] mb-3" + (recent.length > 0 ? " mt-5" : "")}
                style={{ color: "var(--ap-text-2)" }}
              >
                快速動作
              </div>
              <div className="space-y-1">
                {QUICK_ACTIONS.map(({ label, icon, href, accent }) => (
                  <button
                    key={href}
                    onClick={() => go(href)}
                    className="w-full text-left px-3 py-2 rounded-lg ui-hover flex items-center gap-2.5 text-sm"
                  >
                    <Icon name={icon} className={"" + (accent ? "" : "")} filled
                      style={{ fontSize: 15, color: accent ? "var(--ap-accent-text)" : "var(--ap-text-2)" }} />
                    {label}
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* No results */}
          {query && total === 0 && (
            <div className="p-10 text-center">
              <div className="text-sm mb-2" style={{ color: "var(--ap-text-2)" }}>
                沒有找到「{q}」的結果
              </div>
              <button onClick={() => go("/chat")} className="btn btn-ink mt-2 mx-auto">
                <Icon name="auto_awesome" filled style={{ fontSize: 15 }} />
                請 AI 幫我找
              </button>
            </div>
          )}

          {/* Notes results */}
          {notes.length > 0 && (
            <div className="p-3">
              <div
                className="tabular-nums text-xs uppercase tracking-[0.18em] px-2 mb-1.5"
                style={{ color: "var(--ap-text-2)" }}
              >
                筆記 · {notes.length}
              </div>
              {notes.map((n, i) => (
                <button
                  key={n.id}
                  id={`gs-opt-${i}`}
                  role="option"
                  aria-selected={i === active}
                  tabIndex={-1}
                  onClick={() => goResult(`/notes?id=${n.id}`)}
                  onMouseMove={() => setActiveIdx(i)}
                  className="w-full text-left px-3 py-2.5 rounded-lg block"
                  style={{ background: i === active ? "var(--ap-fill)" : undefined }}
                >
                  <div className="flex items-center gap-2 mb-0.5">
                    <span className="font-medium text-base truncate">{n.title ?? "(無標題)"}</span>
                  </div>
                  <div className="text-sm truncate" style={{ color: "var(--ap-text-2)" }}>{n.summary ?? ""}</div>
                </button>
              ))}
            </div>
          )}

          {/* Draft results */}
          {drafts.length > 0 && (
            <div className="p-3 hairline-t">
              <div
                className="tabular-nums text-xs uppercase tracking-[0.18em] px-2 mb-1.5"
                style={{ color: "var(--ap-text-2)" }}
              >
                文章 · {drafts.length}
              </div>
              {drafts.map((d, j) => {
                const i = notes.length + j;
                return (
                <button
                  key={d.id}
                  id={`gs-opt-${i}`}
                  role="option"
                  aria-selected={i === active}
                  tabIndex={-1}
                  onClick={() => goResult(`/drafts#${d.id}`)}
                  onMouseMove={() => setActiveIdx(i)}
                  className="w-full text-left px-3 py-2.5 rounded-lg block"
                  style={{ background: i === active ? "var(--ap-fill)" : undefined }}
                >
                  <div className="flex items-center gap-2 mb-0.5">
                    <Icon name="auto_stories" style={{ fontSize: 14, color: "var(--ap-text-3)" }} />
                    <span className="font-medium text-base truncate">{d.title ?? "(無標題)"}</span>
                    <span className="chip ml-auto shrink-0">{d.status}</span>
                  </div>
                </button>
                );
              })}
            </div>
          )}
        </div>

        {/* Footer hints */}
        <div
          className="px-4 py-2.5 hairline-t flex items-center gap-3 tabular-nums text-xs"
          style={{ color: "var(--ap-text-3)" }}
        >
          <span className="flex items-center gap-1"><Kbd>↑↓</Kbd> 選擇</span>
          <span className="flex items-center gap-1"><Kbd>Enter</Kbd> 開啟</span>
          <span className="flex items-center gap-1"><Kbd>ESC</Kbd> 關閉</span>
          <div className="flex-1" />
          <span>{mod}+K 喚出搜尋</span>
        </div>
    </Dialog>
  );
}
