"use client";

import { useEffect, useRef, useState, useCallback } from "react";
import { useModKey } from "@/lib/kbd";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { Icon, type IconName } from "@/components/ui/Icon";
import { Dialog } from "@/components/ui/Dialog";
import { useCoach } from "@/components/coach/CoachProvider";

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

type QuickAction = { label: string; icon: IconName; href?: string; tour?: boolean; accent?: boolean };

// 空的時候列出來的快速動作：側欄沒有的頁面也從這裡找得到（12/09 改版 #5）
const QUICK_ACTIONS: QuickAction[] = [
  { label: "用 AI 找我的筆記", icon: "auto_awesome", href: "/chat", accent: true },
  { label: "出個題目寫一篇", icon: "edit_square", href: "/write" },
  { label: "編成一本書", icon: "menu_book", href: "/books" },
  { label: "寫作風格", icon: "brush", href: "/writing-styles" },
  { label: "瀏覽所有筆記", icon: "inventory_2", href: "/notes" },
  { label: "匯入筆記", icon: "download", href: "/import" },
  { label: "查看知識缺漏", icon: "target", href: "/discoveries?tab=gap" },
  { label: "重看導覽", icon: "school", tour: true },
];

// 文章狀態：後端給英文代碼，畫面上翻成中文
const DRAFT_STATUS_LABEL: Record<string, string> = {
  pending: "排隊中",
  generating: "寫作中",
  generated: "剛長好",
  user_editing: "改過",
  published: "已發布",
  archived: "已封存",
  ready: "寫好了",
  error: "沒寫成",
  draft: "草稿",
};
const draftStatusLabel = (s?: string | null) => (s ? DRAFT_STATUS_LABEL[s] ?? s : "");

function Kbd({ children }: { children: React.ReactNode }) {
  return (
    <span className="kbd">
      {children}
    </span>
  );
}

interface GlobalSearchProps {
  open: boolean;
  onClose: () => void;
  /** 換到 href 並把頁面整個重掛（同一頁只換參數時，頁面才讀得到新參數）。AppShell 給 */
  onRemountTo?: (href: string) => void;
}

export function GlobalSearch({ open, onClose, onRemountTo }: GlobalSearchProps) {
  const mod = useModKey();
  const [q, setQ] = useState("");
  const [recent, setRecent] = useState<string[]>([]);
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const router = useRouter();
  const { startTour } = useCoach();
  // ↑↓ 移動的是哪一筆結果（審查 #31）；Enter 開這一筆
  const [activeIdx, setActiveIdx] = useState(0);

  // 打字停 200 ms 才查（審查 #31）：以前每個字元打一次 /search
  const [debouncedQ, setDebouncedQ] = useState("");
  useEffect(() => {
    const t = window.setTimeout(() => setDebouncedQ(q), 200);
    return () => window.clearTimeout(t);
  }, [q]);

  const { data: notesData, isFetching: notesFetching } = useQuery({
    queryKey: ["search-notes", debouncedQ],
    queryFn: () => api.search.query(debouncedQ),
    enabled: open && debouncedQ.trim().length >= 2,
    staleTime: 15_000,
    placeholderData: (prev) => prev,
  });

  const { data: draftsData, isFetching: draftsFetching } = useQuery({
    queryKey: ["search-drafts"],
    queryFn: () => api.drafts.listAll("article"),
    enabled: open && debouncedQ.trim().length >= 2,
    staleTime: 60_000,
  });

  // 結果還在路上（打字後的 200 ms＋查詢）時按 Enter：先記著，結果到了再開目前那一列。
  // 不然那段時間清單只剩「用 AI 找」，想開筆記卻跑去問問、還花了 AI 額度
  const settling = q.trim() !== debouncedQ.trim() || notesFetching || draftsFetching;
  const [enterQueued, setEnterQueued] = useState(false);
  const runsRef = useRef<(() => void)[]>([]);
  const activeRef = useRef(0);
  useEffect(() => {
    if (!enterQueued || settling) return;
    setEnterQueued(false);
    runsRef.current[activeRef.current]?.();
  }, [enterQueued, settling]);

  useEffect(() => {
    if (open) {
      setTimeout(() => inputRef.current?.focus(), 50);
      setQ("");
      setActiveIdx(0);
      setEnterQueued(false);
      setRecent(loadRecent());
    }
  }, [open]);

  const close = useCallback(() => {
    onClose();
    setQ("");
    setEnterQueued(false);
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

  // 交給問問：已經在問問頁時只換參數不會重掛，問題不會送出，要請 AppShell 整頁重掛
  const goAsk = useCallback(
    (href: string) => {
      const here = window.location.pathname.replace(/\/$/, "");
      if (here !== "/chat" || !onRemountTo) { goResult(href); return; }
      const term = q.trim();
      if (term) saveRecent(term);
      close();
      onRemountTo(href);
    },
    [q, goResult, close, onRemountTo]
  );

  // 快速動作：跳頁，或「重看導覽」直接開始引導
  const runQuick = (a: QuickAction) => {
    if (a.tour) { close(); startTour(); return; }
    if (a.href) go(a.href);
  };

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
          ((d.title ?? "") + " " + draftStatusLabel(d.status)).toLowerCase().includes(query)
        )
        .slice(0, 4);
  const total = notes.length + drafts.length;
  // 交給問問去找：帶 ?q= 進去，問題已經填好
  const aiHref = `/chat?q=${encodeURIComponent(q.trim())}`;
  // 最近搜尋：選了就把字填回搜尋框
  const pickRecent = (s: string) => { setQ(s); setActiveIdx(0); inputRef.current?.focus(); };
  // 畫面上能用 ↑↓ 走到的每一列排成一條；Enter 執行目前那一列。
  // 空的時候從第一個快速動作開始，最近搜尋排在快速動作後面：畫面上它在快速動作上方，
  // 所以從第一個快速動作按 ↑ 正好走到最後一筆最近搜尋，繞一圈的順序跟畫面一致
  const runs: (() => void)[] = !query
    ? [
        ...QUICK_ACTIONS.map((a) => () => runQuick(a)),
        ...recent.map((s) => () => pickRecent(s)),
      ]
    : [
        ...notes.map((n) => () => goResult(`/notes?id=${n.id}`)),
        ...drafts.map((d) => () => goResult(`/drafts#${d.id}`)),
        () => goAsk(aiHref),
      ];
  const aiIdx = notes.length + drafts.length;
  const active = Math.min(activeIdx, Math.max(0, runs.length - 1));
  runsRef.current = runs;
  activeRef.current = active;

  const onInputKey = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.nativeEvent.isComposing || runs.length === 0) return;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      const next = (active + (e.key === "ArrowDown" ? 1 : -1) + runs.length) % runs.length;
      setActiveIdx(next);
      listRef.current?.querySelector(`#gs-opt-${next}`)?.scrollIntoView({ block: "nearest" });
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (query && settling) setEnterQueued(true);
      else runs[active]();
    }
  };

  const optStyle = (i: number): React.CSSProperties | undefined =>
    i === active ? { background: "var(--ap-fill)" } : undefined;

  return (
    <Dialog
      onClose={close}
      label="搜尋"
      placement="top"
      initialFocusRef={inputRef}
      scrimStyle={{ paddingTop: "12vh" }}
      className="dialog pop-in overflow-hidden"
      style={{ width: "min(640px, 100%)", maxHeight: "70vh" }}
    >
        {/* Input */}
        <div className="flex items-center gap-3 px-4 h-12 shrink-0 hairline-b">
          <Icon name="search" size={16} style={{ color: "var(--ap-text-2)" }} />
          <input
            ref={inputRef}
            value={q}
            onChange={(e) => { setQ(e.target.value); setActiveIdx(0); setEnterQueued(false); }}
            onKeyDown={onInputKey}
            role="combobox"
            aria-expanded={runs.length > 0}
            aria-controls="gs-results"
            aria-activedescendant={runs.length > 0 ? `gs-opt-${active}` : undefined}
            aria-label="搜尋筆記或文章，或選一個動作"
            placeholder="找筆記、文章，或選一個動作⋯"
            className="flex-1 bg-transparent text-lg"
          />
          <Kbd>Esc</Kbd>
        </div>

        <div className="flex-1 overflow-y-auto" ref={listRef} id="gs-results" role="listbox">
          {/* 空的時候：最近搜尋＋快速動作 */}
          {!query && (
            <div className="p-3">
              {recent.length > 0 && (
                <>
                  <div className="gs-group-label">最近搜尋</div>
                  <div className="mb-2">
                    {recent.map((s, k) => {
                      const i = QUICK_ACTIONS.length + k;
                      return (
                      <button
                        key={s}
                        id={`gs-opt-${i}`}
                        role="option"
                        aria-selected={i === active}
                        tabIndex={-1}
                        onClick={() => pickRecent(s)}
                        onMouseMove={() => setActiveIdx(i)}
                        className="w-full text-left px-3 py-2 rounded-lg flex items-center gap-2.5"
                        style={optStyle(i)}
                      >
                        <Icon name="history" size={15} style={{ color: "var(--ap-text-3)" }} />
                        <span className="text-sm">{s}</span>
                      </button>
                      );
                    })}
                  </div>
                </>
              )}
              <div className="gs-group-label">快速動作</div>
              {QUICK_ACTIONS.map((a, i) => (
                <button
                  key={a.label}
                  id={`gs-opt-${i}`}
                  role="option"
                  aria-selected={i === active}
                  tabIndex={-1}
                  onClick={() => runQuick(a)}
                  onMouseMove={() => setActiveIdx(i)}
                  className="w-full text-left px-3 py-2 rounded-lg flex items-center gap-2.5 text-sm"
                  style={optStyle(i)}
                >
                  <Icon name={a.icon} size={15}
                    style={{ color: a.accent ? "var(--ap-accent-text)" : "var(--ap-text-2)" }} />
                  {a.label}
                </button>
              ))}
            </div>
          )}

          {/* 找不到 */}
          {query && total === 0 && (
            <div className="px-5 pt-6 pb-2 text-center text-sm" style={{ color: "var(--ap-text-2)" }}>
              沒有標題或摘要裡有「{q.trim()}」的筆記或文章
            </div>
          )}

          {/* 筆記 */}
          {notes.length > 0 && (
            <div className="p-3">
              <div className="gs-group-label">筆記 · {notes.length}</div>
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
                  style={optStyle(i)}
                >
                  <div className="flex items-center gap-2 mb-0.5">
                    <span className="font-medium text-base truncate">{n.title ?? "（無標題）"}</span>
                  </div>
                  <div className="text-sm truncate" style={{ color: "var(--ap-text-2)" }}>{n.summary ?? ""}</div>
                </button>
              ))}
            </div>
          )}

          {/* 文章 */}
          {drafts.length > 0 && (
            <div className="p-3 hairline-t">
              <div className="gs-group-label">文章 · {drafts.length}</div>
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
                  style={optStyle(i)}
                >
                  <div className="flex items-center gap-2 mb-0.5">
                    <Icon name="auto_stories" size={14} style={{ color: "var(--ap-text-3)" }} />
                    <span className="font-medium text-base truncate">{d.title ?? "（無標題）"}</span>
                    {d.status && <span className="chip ml-auto shrink-0">{draftStatusLabel(d.status)}</span>}
                  </div>
                </button>
                );
              })}
            </div>
          )}

          {/* 永遠在最後一列：交給問問用意思找 */}
          {query && (
            <div className={"p-3" + (total > 0 ? " hairline-t" : "")}>
              <button
                id={`gs-opt-${aiIdx}`}
                role="option"
                aria-selected={aiIdx === active}
                tabIndex={-1}
                onClick={() => goAsk(aiHref)}
                onMouseMove={() => setActiveIdx(aiIdx)}
                className="w-full text-left px-3 py-2.5 rounded-lg flex items-center gap-2.5 text-sm"
                style={optStyle(aiIdx)}
              >
                <Icon name="auto_awesome" size={15} style={{ color: "var(--ap-accent-text)" }} />
                <span className="min-w-0 truncate">用 AI 找「{q.trim()}」</span>
                <span className="ml-auto shrink-0 text-xs" style={{ color: "var(--ap-text-2)" }}>到問問</span>
              </button>
            </div>
          )}
        </div>

        {/* 按鍵提示 */}
        <div className="gs-hints hairline-t">
          <span><Kbd>↑↓</Kbd> 選擇</span>
          <span><Kbd>Enter</Kbd> 開啟</span>
          <span><Kbd>Esc</Kbd> 關閉</span>
          <span className="ml-auto">{mod}+K 隨時叫出來</span>
        </div>
    </Dialog>
  );
}
