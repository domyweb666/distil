"use client";

import { useState, useMemo, useEffect, useRef, Suspense } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useRouter, useSearchParams } from "next/navigation";
import Link from "next/link";
import { api, type Note } from "@/lib/api";
import { formatAgo, parseUTC } from "@/lib/time";
import { NoteCard } from "@/components/notes/NoteCard";
import { NoteStatusDot } from "@/components/notes/NoteStatusDot";
import { NoteDetailModal } from "@/components/notes/NoteDetailModal";
import { Icon } from "@/components/ui/Icon";

// 每頁筆數固定：原本 20/50/100/200 四選一沒人會調，砍成常數
const PAGE_SIZE = 50;

const SRC_FILTERS = [
  { k: "all",     l: "全部" },
  { k: "text",    l: "手寫" },
  { k: "pdf",     l: "PDF"  },
  { k: "youtube", l: "影片" },
  { k: "image",   l: "圖片" },
] as const;

/** 把後端的 UTC ISO（naive）轉成本地 HH:MM，給「下次掃描約 15:32」用 */
function formatClock(iso: string): string {
  try {
    return parseUTC(iso).toLocaleTimeString("zh-TW", { hour: "2-digit", minute: "2-digit" });
  } catch {
    return "";
  }
}

/** 清單照日期分組：今天 / 昨天 / 本週 / 更早 */
function dateGroup(iso: string): string {
  const d = parseUTC(iso);
  const n = new Date();
  const startToday = new Date(n.getFullYear(), n.getMonth(), n.getDate()).getTime();
  const t = d.getTime();
  if (t >= startToday) return "今天";
  if (t >= startToday - 86_400_000) return "昨天";
  if (t >= startToday - 6 * 86_400_000) return "本週";
  if (t >= startToday - 30 * 86_400_000) return "這個月";
  return "更早";
}

function SegBtn({ active, onClick, children }: { active: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      onClick={onClick}
      className="text-[12px] px-3 py-1.5 rounded-md transition-colors"
      style={{
        background: active ? "var(--paper)" : "transparent",
        color:      active ? "var(--ink)"   : "var(--ink-3)",
        boxShadow:  active ? "0 1px 2px rgba(0,0,0,.06)" : "none",
      }}
    >
      {children}
    </button>
  );
}

function NotesPageContent() {
  const [q, setQ] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [srcFilter, setSrcFilter] = useState("all");
  const [sort, setSort] = useState<"recent" | "links" | "words">("recent");
  const [view, setView] = useState<"grid" | "list">("list");
  const [conn, setConn] = useState<"all" | "isolated">("all");
  const [selectMode, setSelectMode] = useState(false);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [page, setPage] = useState(1);
  const [viewMenuOpen, setViewMenuOpen] = useState(false);
  const viewMenuRef = useRef<HTMLDivElement | null>(null);

  /* 檢視下拉點外面關閉 */
  useEffect(() => {
    if (!viewMenuOpen) return;
    const onDown = (e: MouseEvent) => {
      if (viewMenuRef.current && !viewMenuRef.current.contains(e.target as Node)) setViewMenuOpen(false);
    };
    window.addEventListener("mousedown", onDown);
    return () => window.removeEventListener("mousedown", onDown);
  }, [viewMenuOpen]);
  const [openNote, setOpenNote] = useState<Note | null>(null);
  const [toast, setToast] = useState<{ msg: string; ok?: boolean } | null>(null);
  const qc = useQueryClient();
  const router = useRouter();
  const searchParams = useSearchParams();


  // 「自動生成文章」開關（開＝Leiden 定期小批自動生成 + 接力；關＝完全不自動）
  const { data: autoGen } = useQuery({
    queryKey: ["auto-generation"],
    queryFn: () => api.drafts.getAutoGeneration(),
    staleTime: 60_000,
  });
  const { mutate: toggleAutoGen, isPending: togglingAuto } = useMutation({
    mutationFn: (enabled: boolean) => api.drafts.setAutoGeneration(enabled),
    onSuccess: (r) => qc.setQueryData(["auto-generation"], r),
  });
  const autoOn = autoGen?.enabled ?? false;

  // 自動生成的即時狀態（狀態列）：開啟時輪詢，生成中加快到 5 秒。
  // 關閉後若後端還在收尾（running）要繼續輪詢到它停——否則快取凍結在
  // running:true，圈圈永遠轉不停（2026-07-11 實錄）。
  const { data: autoStatus } = useQuery({
    queryKey: ["auto-generation-status"],
    queryFn: () => api.drafts.getAutoGenerationStatus(),
    enabled: (query) => autoOn || Boolean(query.state.data?.running),
    staleTime: 5_000,
    refetchInterval: (query) => (query.state.data?.running ? 5_000 : 30_000),
  });
  // 「立即檢查」：不等 30 分排程，當場掃描成熟主題並開始生成，用數字證明它有在動
  const { mutate: checkNow, isPending: checkingNow } = useMutation({
    mutationFn: () => api.drafts.generateLeiden(5),
    onSuccess: (r) => {
      showToast(
        r.queued > 0
          ? `找到 ${r.queued} 個成熟主題，開始生成…`
          : `目前沒有新的成熟主題可生成（累計已生成 ${r.already_done} 個）`,
        true,
      );
      qc.invalidateQueries({ queryKey: ["auto-generation-status"] });
      qc.invalidateQueries({ queryKey: ["drafts"] });
      // 生成是背景進行，8 秒後再刷一次狀態，讓「生成中→完成」反映到狀態列
      setTimeout(() => qc.invalidateQueries({ queryKey: ["auto-generation-status"] }), 8000);
    },
    onError: (e: Error) => showToast(`檢查失敗：${e.message}`),
  });
  const autoStatusLine = useMemo<string>(() => {
    if (!autoOn) {
      // 關閉只擋新一輪；已開跑的文章會寫完（中途砍掉＝白燒額度＋半成品）
      const now = autoStatus?.running ? (autoStatus.now_generating ?? []) : [];
      if (autoStatus?.running)
        return `關閉中：先把已開跑的${now.length > 1 ? ` ${now.length} 篇` : ""}文章寫完，之後不再自動生成。`;
      return "關閉中：不會自動生成。";
    }
    if (!autoStatus) return "開啟中：讀取狀態…";
    if (autoStatus.running) {
      const now = autoStatus.now_generating ?? [];
      const done = `本次啟動已生成 ${autoStatus.generated_session} 篇`;
      // 把後台正在跑的主題名攤到前台：一篇顯示題名，多篇顯示第一篇＋還有幾篇
      if (now.length === 1) return `正在生成：${now[0]}（${done}）`;
      if (now.length > 1) return `正在生成：${now[0]} 等 ${now.length} 篇（${done}）`;
      return `生成中…（${done}）`;
    }
    const when = autoStatus.next_run_at ? formatClock(autoStatus.next_run_at) : "";
    const mins = autoStatus.poll_seconds ? Math.round(autoStatus.poll_seconds / 60) : 0;
    if (autoStatus.pending > 0)
      return `排隊中：${autoStatus.pending} 個成熟主題待生成${when ? ` · 下次自動掃描約 ${when}` : ""}`;
    return `已追平：成熟主題都生成過了${mins ? `，每 ${mins} 分自動巡查新主題` : ""}${when ? `（下次約 ${when}）` : ""}`;
  }, [autoOn, autoStatus]);
  // 上一輪生成的失敗原因（額度耗盡、逾時等）翻成人話攤在狀態列。
  // 2026-07-08 教訓：額度用完時後端每篇都失敗，前台卻顯示一切正常，
  // 使用者只看到「開著卻永遠沒有新文章」，完全無從得知原因。
  const autoErrorLine = useMemo<string | null>(() => {
    // 額度警戒讓路：優先於一般錯誤顯示（這是刻意的暫停，不是故障）
    if (autoOn && autoStatus?.usage_paused) {
      const resetAt = autoStatus.usage?.resets_at;
      const when = resetAt
        ? `（約 ${new Date(resetAt * 1000).toLocaleString("zh-TW", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" })} 重置）`
        : "";
      return `Claude 額度接近上限，自動生成先讓路，把額度留給你的對話與分析${when}`;
    }
    const err = autoStatus?.last_error;
    if (!autoOn || !err) return null;
    // 後端 worker 每 3 分鐘才巡一次，額度恢復到它清掉讓路訊息之間有空窗；
    // 這句是刻意的暫停不是故障，別翻成「生成失敗」嚇人
    if (err.includes("自動生成先讓路"))
      return "Claude 額度接近上限，自動生成先讓路，把額度留給你的對話與分析（額度恢復後自動續跑）";
    const s = err.toLowerCase();
    if (s.includes("用量已達上限") || s.includes("out of extra usage")
        || s.includes("usage limit") || s.includes("rate limit"))
      return `Claude 用量已達上限，生成暫停中，額度重置後會自動續跑（${err.slice(0, 90)}）`;
    if (err.includes("未完成，放棄本次"))
      return "上一輪生成逾時（可能是額度受限或文章太長），稍後會自動重試";
    return `上一輪生成失敗：${err.slice(0, 120)}`;
  }, [autoOn, autoStatus]);
  // 進度條資料：已生成 vs（已生成＋待生成）= 成熟主題被寫成文章的整體完成度。
  // 每完成一篇，下次輪詢 already_done +1、pending −1，條就往前走一格。
  const autoProgress = useMemo(() => {
    if (!autoOn || !autoStatus) return null;
    const done = autoStatus.already_done ?? 0;
    const pending = autoStatus.pending ?? 0;
    const total = done + pending;
    if (total <= 0) return null;
    return { done, pending, total, pct: Math.round((done / total) * 100), running: autoStatus.running };
  }, [autoOn, autoStatus]);

  /* ── Deep link: /notes?id=<noteId> opens the detail modal (e.g. from GlobalSearch) ── */
  const deepLinkId = searchParams.get("id");
  useEffect(() => {
    if (!deepLinkId) return;
    let cancelled = false;
    // fetch 全文再開：搜尋/清單傳進來只有截斷 preview，且 modal 只在 note.id 變更時
    // 重播內容，所以先抓全文再 setOpenNote。cancelled 防止 id 快速切換時舊回應覆蓋新的。
    api.notes.get(deepLinkId)
      .then((n) => { if (!cancelled) setOpenNote(n); })
      .catch(() => { if (!cancelled) showToast("找不到這則筆記"); });
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [deepLinkId]);

  const closeNote = () => {
    setOpenNote(null);
    // 清掉 ?id= 讓同一筆可以再次從搜尋點開
    if (searchParams.get("id")) router.replace("/notes", { scroll: false });
  };

  /* ── Server-side paginated notes ── */
  const apiStatus = statusFilter !== "all" ? statusFilter : undefined;
  const { data: notesData, isFetching } = useQuery({
    queryKey: ["notes", { page, size: PAGE_SIZE, status: apiStatus, include_tags: true, conn }],
    queryFn: () => api.notes.list({ page, size: PAGE_SIZE, status: apiStatus, include_tags: true, connectivity: conn === "isolated" ? "isolated" : undefined }),
    staleTime: 20_000,
  });

  /* ── Search ── */
  const { data: searchResults } = useQuery({
    queryKey: ["search", q],
    queryFn: () => api.search.query(q),
    enabled: q.trim().length >= 2,
    staleTime: 15_000,
  });

  /* ── Stats (for status counts in pills) ── */
  // SSE 為主（下方 ainote:status_changed 監聽），輪詢拉長成斷線 fallback
  const { data: stats } = useQuery({
    queryKey: ["notes-stats"],
    queryFn: () => api.notes.stats(),
    staleTime: 15_000,
    refetchInterval: 60_000,
  });

  /* ── SSE 驅動更新：note 狀態變化才 invalidate，2 秒節流防批量分析時的風暴 ── */
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | null = null;
    const onStatusChanged = () => {
      if (timer) return;
      timer = setTimeout(() => {
        timer = null;
        qc.invalidateQueries({ queryKey: ["notes-stats"] });
        qc.invalidateQueries({ queryKey: ["notes"] });
      }, 2000);
    };
    window.addEventListener("ainote:status_changed", onStatusChanged);
    return () => {
      window.removeEventListener("ainote:status_changed", onStatusChanged);
      if (timer) clearTimeout(timer);
    };
  }, [qc]);

  /* ── Mutations ── */
  const { mutate: reanalyzeBulk, isPending: reanalyzing } = useMutation({
    mutationFn: (ids?: string[]) =>
      api.notes.reanalyzeBulk(ids?.length ? { note_ids: ids } : { scope: "retry_eligible" }),
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ["notes"] });
      qc.invalidateQueries({ queryKey: ["notes-stats"] });
      showToast(`已排入 ${res.queued} 則重新分析`, true);
      exitSelect();
    },
  });

  // 一鍵修復：先把遺留的未清理筆記標成可分析（新匯入都已自動清理，這步只救舊資料），
  // 再把失敗的批量重排。取代原本常駐的「清理文字」+「AI 批量重新分析」兩顆按鈕。
  const { mutate: repairAll, isPending: repairing } = useMutation({
    mutationFn: async () => {
      await api.notes.normalizeTextBulk().catch(() => null);
      return api.notes.reanalyzeBulk({ scope: "retry_eligible" });
    },
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ["notes"] });
      qc.invalidateQueries({ queryKey: ["notes-stats"] });
      showToast(`已排入 ${res.queued} 則重新分析`, true);
    },
  });

  // 刪除走「先藏起來、6 秒內可復原、時間到才真的送 DELETE」（W2-12：復原比確認框好）
  const [hiddenIds, setHiddenIds] = useState<Set<string>>(new Set());
  const [undoable, setUndoable] = useState<{ ids: string[]; timer: number } | null>(null);
  const commitDelete = async (ids: string[]) => {
    await api.notes.deleteBulk(ids);
    qc.invalidateQueries({ queryKey: ["notes"] });
    qc.invalidateQueries({ queryKey: ["notes-stats"] });
    setHiddenIds((h) => { const n = new Set(h); ids.forEach((i) => n.delete(i)); return n; });
  };
  const deleteNotes = (ids: string[]) => {
    if (undoable) { window.clearTimeout(undoable.timer); void commitDelete(undoable.ids); }
    setHiddenIds((h) => new Set([...Array.from(h), ...ids]));
    const timer = window.setTimeout(() => { setUndoable(null); void commitDelete(ids); }, 6000);
    setUndoable({ ids, timer });
    exitSelect();
  };
  const undoDelete = () => {
    if (!undoable) return;
    window.clearTimeout(undoable.timer);
    setHiddenIds((h) => { const n = new Set(h); undoable.ids.forEach((i) => n.delete(i)); return n; });
    setUndoable(null);
  };
  // 離開頁面前把還沒送出的刪除送掉，免得「以為刪了其實沒刪」
  useEffect(() => {
    if (!undoable) return;
    const flush = () => {
      void commitDelete(undoable.ids);
    };
    window.addEventListener("pagehide", flush);
    return () => window.removeEventListener("pagehide", flush);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [undoable]);

  /* ── Derived data ── */
  const rawItems: Note[] = notesData?.items ?? [];
  const total: number    = notesData?.total ?? 0;

  const pageNotes = useMemo<Note[]>(() => {
    if (q.trim().length >= 2 && searchResults) return searchResults as Note[];
    let list = rawItems;
    list = list.filter((n: Note) => !hiddenIds.has(n.id));
    if (srcFilter !== "all") list = list.filter((n: Note) => n.source_type === srcFilter);
    if (sort === "links") list = [...list].sort((a: Note, b: Note) => b.connection_count - a.connection_count);
    if (sort === "words") list = [...list].sort((a: Note, b: Note) => b.word_count - a.word_count);
    return list;
  }, [rawItems, searchResults, q, srcFilter, sort, hiddenIds]);

  const totalPages = Math.ceil(total / PAGE_SIZE);

  /* ── Helpers ── */
  const showToast = (msg: string, ok = false) => {
    setToast({ msg, ok });
    setTimeout(() => setToast(null), 2800);
  };

  const toggleSel = (id: string) =>
    setSelected((s) => { const n = new Set(s); n.has(id) ? n.delete(id) : n.add(id); return n; });

  // 開 modal 前先抓全文：搜尋結果的 raw_content 是後端截斷的 preview，
  // 直接塞進編輯器會在自動存檔時把全文蓋成截斷版；modal 只認 note.id 換人才重播內容
  const openNoteById = (n: Note) => {
    api.notes.get(n.id).then(setOpenNote).catch(() => setOpenNote(n));
  };

  const exitSelect = () => { setSelectMode(false); setSelected(new Set()); };

  const changeStatus = (k: string) => { setStatusFilter(k); setPage(1); };

  /* ─────────────────────────────────────────── */
  const grouped = useMemo(() => {
    const out: { label: string; items: Note[] }[] = [];
    if (q.trim().length >= 2 || sort !== "recent") return [{ label: "", items: pageNotes }];
    for (const n of pageNotes) {
      const g = dateGroup(n.updated_at);
      const last = out[out.length - 1];
      if (last && last.label === g) last.items.push(n);
      else out.push({ label: g, items: [n] });
    }
    return out;
  }, [pageNotes, q, sort]);

  const busy = (stats?.pending ?? 0) + (stats?.processing ?? 0);
  const failed = stats?.error ?? 0;
  const subtitle = failed > 0
    ? `${total.toLocaleString()} 則，${failed.toLocaleString()} 則分析失敗`
    : busy > 0
      ? `${total.toLocaleString()} 則，${busy.toLocaleString()} 則還在分析`
      : `${total.toLocaleString()} 則，全部分析完成`;

  return (
    <div className="mx-auto w-full max-w-[920px] px-5 mid:px-8 nav:px-12 py-7 nav:py-10 flex flex-col gap-5">
      {/* ── Header ── */}
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="flex flex-col gap-1">
          <div className="text-[14px]" style={{ color: "var(--ink-3)" }}>{subtitle}</div>
          <h1 className="m-0 text-[26px] nav:text-[32px] font-bold">種下</h1>
        </div>
        <div className="flex items-center gap-2">
          {!selectMode ? (
            <button onClick={() => setSelectMode(true)} className="btn btn-ghost" style={{ border: "1px solid var(--line-2)", background: "var(--paper)" }}>
              <Icon name="check_box" size={16} />選取
            </button>
          ) : (
            <button onClick={exitSelect} className="btn btn-ghost" style={{ border: "1px solid var(--line-2)", background: "var(--paper)" }}>
              <Icon name="close" size={16} />取消
            </button>
          )}
          <Link href="/import" className="btn btn-ghost" style={{ border: "1px solid var(--line-2)", background: "var(--paper)" }}>
            <Icon name="download" size={16} />匯入
          </Link>
          <div className="relative" ref={viewMenuRef}>
            <button
              onClick={() => setViewMenuOpen((v) => !v)}
              aria-label="檢視方式"
              aria-expanded={viewMenuOpen}
              className="w-10 h-10 rounded-xl flex items-center justify-center"
              style={{ background: viewMenuOpen ? "var(--canvas-dim)" : "var(--paper)", color: "var(--ink-2)", border: "1px solid var(--line-2)" }}
            >
              <Icon name="tune" size={16} />
            </button>
            {viewMenuOpen && (
              <div
                className="absolute right-0 top-[44px] w-[220px] rounded-xl p-3 z-30"
                style={{ border: "1px solid var(--line-2)", background: "var(--paper)", boxShadow: "0 8px 24px rgba(0,0,0,0.10)" }}
              >
                <div className="text-[11px] font-medium mb-2" style={{ color: "var(--ink-4)" }}>排序</div>
                <div className="flex rounded-lg p-0.5 mb-3" style={{ background: "var(--canvas-dim)" }}>
                  {([ ["recent","最近"], ["links","連結數"], ["words","字數"] ] as const).map(([k,l]) => (
                    <SegBtn key={k} active={sort === k} onClick={() => setSort(k)}>{l}</SegBtn>
                  ))}
                </div>
                <div className="text-[11px] font-medium mb-2" style={{ color: "var(--ink-4)" }}>版面</div>
                <div className="flex rounded-lg p-0.5 mb-3" style={{ background: "var(--canvas-dim)" }}>
                  <SegBtn active={view === "list"} onClick={() => setView("list")}><Icon name="view_list" size={15} /> 清單</SegBtn>
                  <SegBtn active={view === "grid"} onClick={() => setView("grid")}><Icon name="grid_view" size={15} /> 卡片</SegBtn>
                </div>
                <div className="text-[11px] font-medium mb-2" style={{ color: "var(--ink-4)" }}>來源</div>
                <div className="flex flex-wrap rounded-lg p-0.5" style={{ background: "var(--canvas-dim)" }}>
                  {SRC_FILTERS.map(({ k, l }) => (
                    <SegBtn key={k} active={srcFilter === k} onClick={() => setSrcFilter(k)}>{l}</SegBtn>
                  ))}
                </div>
              </div>
            )}
          </div>
        </div>
      </div>

      {/* ── Search（這頁唯一的搜尋框；全域 ⌘K 在側欄）── */}
      <div className="field flex items-center gap-2.5 px-4 h-11 rounded-xl" style={{ background: "var(--paper)", border: "1px solid var(--line-2)" }}>
        <Icon name="search" size={18} style={{ color: "var(--ink-3)" }} />
        <label htmlFor="notes-q" className="sr-only">搜尋筆記</label>
        <input
          id="notes-q"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="找筆記，用關鍵字或一句話描述都行"
          className="flex-1 bg-transparent text-[15px]"
        />
        {q && (
          <button onClick={() => setQ("")} aria-label="清除搜尋" className="w-8 h-8 flex items-center justify-center rounded-lg" style={{ color: "var(--ink-4)" }}>
            <Icon name="close" size={16} />
          </button>
        )}
      </div>

      {/* ── 篩選：平常只有兩格；處理中 / 失敗只在數字不是 0 時冒出來 ── */}
      <div className="flex flex-wrap items-center gap-2">
        <div role="group" aria-label="篩選" className="inline-flex rounded-xl p-[3px] gap-0.5" style={{ background: "var(--canvas-dim)" }}>
          <button
            type="button"
            aria-pressed={conn === "all" && statusFilter === "all"}
            onClick={() => { setConn("all"); changeStatus("all"); }}
            className="h-8 px-3.5 rounded-lg text-[13px] transition-colors"
            style={conn === "all" && statusFilter === "all"
              ? { background: "var(--paper)", color: "var(--ink)", fontWeight: 700, boxShadow: "0 1px 2px rgba(0,0,0,.08)" }
              : { color: "var(--ink-2)" }}
          >
            最近
          </button>
          <button
            type="button"
            aria-pressed={conn === "isolated"}
            onClick={() => { setConn("isolated"); changeStatus("all"); }}
            title="還沒跟任何筆記連起來的"
            className="h-8 px-3.5 rounded-lg text-[13px] transition-colors"
            style={conn === "isolated"
              ? { background: "var(--paper)", color: "var(--ink)", fontWeight: 700, boxShadow: "0 1px 2px rgba(0,0,0,.08)" }
              : { color: "var(--ink-2)" }}
          >
            還沒長成主題
          </button>
          {busy > 0 && (
            <button
              type="button"
              aria-pressed={statusFilter === "processing" || statusFilter === "pending"}
              onClick={() => { setConn("all"); changeStatus(stats && stats.processing > 0 ? "processing" : "pending"); }}
              className="h-8 px-3.5 rounded-lg text-[13px] transition-colors flex items-center gap-1.5"
              style={statusFilter === "processing" || statusFilter === "pending"
                ? { background: "var(--paper)", color: "var(--ink)", fontWeight: 700, boxShadow: "0 1px 2px rgba(0,0,0,.08)" }
                : { color: "var(--ink-2)" }}
            >
              <span className="w-1.5 h-1.5 rounded-full" style={{ background: "#c58a2e" }} />
              分析中 {busy.toLocaleString()}
            </button>
          )}
          {failed > 0 && (
            <button
              type="button"
              aria-pressed={statusFilter === "error"}
              onClick={() => { setConn("all"); changeStatus("error"); }}
              className="h-8 px-3.5 rounded-lg text-[13px] transition-colors flex items-center gap-1.5"
              style={statusFilter === "error"
                ? { background: "var(--paper)", color: "var(--ink)", fontWeight: 700, boxShadow: "0 1px 2px rgba(0,0,0,.08)" }
                : { color: "var(--ink-2)" }}
            >
              <span className="w-1.5 h-1.5 rounded-full" style={{ background: "#b5443a" }} />
              失敗 {failed.toLocaleString()}
            </button>
          )}
        </div>
        <div className="flex-1" />
        {failed > 0 && (
          <button
            onClick={() => repairAll()}
            disabled={repairing}
            className="btn text-[13px]"
            style={{ background: "var(--warn-soft)", color: "var(--warn)", opacity: repairing ? 0.6 : 1 }}
            title="把分析失敗的筆記重新排回佇列"
          >
            <Icon name={repairing ? "hourglass_top" : "autorenew"} size={15} />
            {repairing ? "排入中…" : "重試失敗的"}
          </button>
        )}
      </div>

      {/* ── 自動生成：一條安靜的狀態列，有事才顯眼 ── */}
      <div
        className="flex items-center gap-3 px-4 py-2.5 rounded-xl"
        style={{
          background: autoErrorLine ? "var(--warn-soft)" : "var(--paper)",
          border: "1px solid var(--line-2)",
        }}
      >
        <Icon
          name={autoStatus?.running ? "progress_activity" : "auto_awesome"}
          size={18}
          className={autoStatus?.running ? "animate-spin" : ""}
          style={{ color: autoOn ? "var(--accent)" : "var(--ink-4)" }}
        />
        <div className="flex-1 min-w-0 flex flex-col gap-0.5">
          <div className="text-[13px]" style={{ color: autoOn ? "var(--ink)" : "var(--ink-3)" }}>
            <span className="font-medium">自動長出文章</span>
            <span style={{ color: "var(--ink-3)" }}>　{autoStatusLine}</span>
          </div>
          {autoErrorLine && (
            <div className="text-[12px] flex items-start gap-1" style={{ color: "var(--warn)" }}>
              <Icon name="warning" size={13} style={{ marginTop: 2 }} />
              <span className="min-w-0">{autoErrorLine}</span>
            </div>
          )}
          {autoProgress && (
            <div className="mt-1 flex items-center gap-2">
              <div className="flex-1 h-1 rounded-full overflow-hidden" style={{ background: "var(--line)" }}>
                <div className="h-full rounded-full transition-all duration-700" style={{ width: `${autoProgress.pct}%`, background: "var(--accent)", opacity: autoProgress.running ? 1 : 0.65 }} />
              </div>
              <span className="text-[11px] tabular-nums shrink-0" style={{ color: "var(--ink-4)" }} title={`已生成 ${autoProgress.done} 篇 · 還有 ${autoProgress.pending} 個成熟主題待生成`}>
                {autoProgress.done}/{autoProgress.total}
              </span>
            </div>
          )}
        </div>
        {autoOn && (
          <button
            onClick={() => checkNow()}
            disabled={checkingNow}
            className="text-[12px] px-3 h-8 rounded-lg shrink-0 flex items-center gap-1"
            style={{ border: "1px solid var(--line-2)", color: "var(--ink-2)", opacity: checkingNow ? 0.6 : 1 }}
            title="現在就掃一次成熟主題，不等排程"
          >
            <Icon name={checkingNow ? "hourglass_top" : "bolt"} size={14} />
            {checkingNow ? "檢查中…" : "現在檢查"}
          </button>
        )}
        <button
          onClick={() => toggleAutoGen(!autoOn)}
          disabled={togglingAuto}
          role="switch"
          aria-checked={autoOn}
          aria-label="自動長出文章"
          title={autoOn ? "關閉自動生成" : "開啟自動生成"}
          className="shrink-0 relative rounded-full transition-colors"
          style={{ width: 44, height: 24, background: autoOn ? "var(--accent)" : "var(--ink-4)", opacity: togglingAuto ? 0.6 : 1 }}
        >
          <span className="absolute rounded-full transition-all" style={{ width: 18, height: 18, top: 3, left: autoOn ? 23 : 3, background: "#fff" }} />
        </button>
      </div>

      {/* ── Selection action bar ── */}
      {selectMode && (
        <div className="flex items-center gap-3 px-4 py-2.5 rounded-xl sticky z-10"
          style={{ top: 12, background: "var(--ink)", color: "var(--paper)" }}>
          <span className="text-[13px] tabular-nums">已選 {selected.size} 則</span>
          <button onClick={() => setSelected(new Set(pageNotes.map((n) => n.id)))}
            className="text-[12px] opacity-80 hover:opacity-100 underline underline-offset-2">
            全選本頁
          </button>
          {selected.size > 0 && (
            <button onClick={() => setSelected(new Set())}
              className="text-[12px] opacity-80 hover:opacity-100 underline underline-offset-2">清除</button>
          )}
          <div className="flex-1" />
          <button disabled={selected.size === 0}
            onClick={() => reanalyzeBulk(Array.from(selected))}
            className="flex items-center gap-1.5 px-3 h-8 rounded-lg text-[12px]"
            style={{ color: selected.size > 0 ? "var(--paper)" : "rgba(255,255,255,.35)" }}>
            <Icon name="auto_awesome" size={15} />重新分析
          </button>
          <span aria-hidden="true" className="w-3" />
          <button disabled={selected.size === 0}
            onClick={() => deleteNotes(Array.from(selected))}
            className="flex items-center gap-1.5 px-3 h-8 rounded-lg text-[12px]"
            style={{ color: selected.size > 0 ? "#f0a59c" : "rgba(255,255,255,.35)" }}>
            <Icon name="delete" size={15} />刪除
          </button>
        </div>
      )}

      {/* ── Notes list / grid ── */}
      {isFetching && pageNotes.length === 0 ? (
        <div className="flex flex-col gap-2">
          {Array.from({ length: 6 }).map((_, i) => (
            <div key={i} className="shimmer rounded-xl" style={{ height: 64, background: "var(--paper)" }} />
          ))}
        </div>
      ) : pageNotes.length === 0 ? (
        <div className="p-12 text-center rounded-2xl" style={{ color: "var(--ink-3)", background: "var(--paper)", border: "1px dashed var(--line)" }}>
          <div className="text-[16px] font-bold" style={{ color: "var(--ink)" }}>沒有符合的筆記</div>
          <div className="text-[13px] mt-2">換個關鍵字，或把篩選切回「最近」。</div>
        </div>
      ) : view === "grid" ? (
        <div className="grid gap-4" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(260px, 1fr))" }}>
          {pageNotes.map((n) => (
            <NoteCard key={n.id} note={n} onOpen={openNoteById}
              selectable={selectMode} selected={selected.has(n.id)} onToggleSelect={toggleSel} />
          ))}
        </div>
      ) : (
        <div className="flex flex-col gap-5">
          {grouped.map((g) => (
            <section key={g.label || "all"} className="flex flex-col gap-2">
              {g.label && <h2 className="m-0 px-1 text-[13px] font-medium" style={{ color: "var(--ink-3)" }}>{g.label}</h2>}
              <div className="rounded-2xl overflow-hidden" style={{ background: "var(--paper)", border: "1px solid var(--line-2)" }}>
                {g.items.map((n, i) => {
                  const tags = n.tag_names ?? [];
                  const isSel = selected.has(n.id);
                  return (
                    <button
                      key={n.id}
                      type="button"
                      onClick={() => selectMode ? toggleSel(n.id) : openNoteById(n)}
                      aria-pressed={selectMode ? isSel : undefined}
                      className="w-full text-left flex items-center gap-4 px-4 mid:px-5 py-3.5 transition-colors hover:bg-[var(--canvas)]"
                      style={{
                        borderTop: i > 0 ? "1px solid var(--line-2)" : "none",
                        background: selectMode && isSel ? "var(--accent-soft)" : undefined,
                      }}
                    >
                      {selectMode && (
                        <span className="w-5 h-5 rounded-md flex items-center justify-center shrink-0"
                          style={{ background: isSel ? "var(--accent)" : "var(--paper)", border: "1.5px solid " + (isSel ? "var(--accent)" : "var(--line)") }}>
                          {isSel && <Icon name="check" size={13} style={{ color: "#fff" }} />}
                        </span>
                      )}
                      <div className="flex-1 min-w-0 flex flex-col gap-0.5">
                        <div className="flex items-center gap-2 min-w-0">
                          <span className="text-[15px] font-bold truncate" style={{ color: "var(--ink)" }}>{n.title ?? "（無標題）"}</span>
                          {n.status !== "ready" && <NoteStatusDot status={n.status} />}
                        </div>
                        <div className="text-[13.5px] truncate" style={{ color: "var(--ink-2)" }}>{n.summary ?? ""}</div>
                      </div>
                      <div className="hidden mid:flex items-center gap-1.5 shrink-0">
                        {tags.slice(0, 2).map((t) => (
                          <span key={t} className="text-[12px] rounded-full px-2.5 py-0.5" style={{ background: "var(--canvas-dim)", color: "var(--ink-2)" }}>{t}</span>
                        ))}
                        {tags.length > 2 && <span className="text-[12px]" style={{ color: "var(--ink-4)" }}>+{tags.length - 2}</span>}
                      </div>
                      <span className="text-[12px] shrink-0 w-14 text-right tabular-nums" style={{ color: "var(--ink-4)" }}>
                        {formatAgo(n.updated_at)}
                      </span>
                    </button>
                  );
                })}
              </div>
            </section>
          ))}
        </div>
      )}

      {/* ── Pagination ── */}
      {totalPages > 1 && (
        <div className="flex items-center justify-center gap-3 mt-4">
          <button
            disabled={page <= 1}
            onClick={() => setPage((p) => p - 1)}
            className="btn btn-ghost"
            style={{ opacity: page <= 1 ? 0.4 : 1 }}
          >
            <Icon name="chevron_left" size={18} />
            上一頁
          </button>
          <span className="text-[13px] flex items-center gap-1.5 tabular-nums" style={{ color: "var(--ink-3)" }}>
            <input
              key={page}
              type="number"
              min={1}
              max={totalPages}
              defaultValue={page}
              aria-label="頁碼"
              onKeyDown={(e) => {
                if (e.key !== "Enter") return;
                const v = Math.min(totalPages, Math.max(1, Number(e.currentTarget.value) || 1));
                setPage(v);
              }}
              onBlur={(e) => {
                const v = Math.min(totalPages, Math.max(1, Number(e.currentTarget.value) || page));
                if (v !== page) setPage(v);
              }}
              title="輸入頁碼後按 Enter 跳頁"
              className="w-14 text-center bg-transparent rounded-md"
              style={{ border: "1px solid var(--line-2)", padding: "3px 0", color: "var(--ink-2)" }}
            />
            <span>/ {totalPages.toLocaleString()}</span>
          </span>
          <button
            disabled={page >= totalPages}
            onClick={() => setPage((p) => p + 1)}
            className="btn btn-ghost"
            style={{ opacity: page >= totalPages ? 0.4 : 1 }}
          >
            下一頁
            <Icon name="chevron_right" size={18} />
          </button>
        </div>
      )}

      {/* ── 復原刪除 ── */}
      {undoable && (
        <div role="status" className="fixed bottom-6 left-1/2 -translate-x-1/2 flex items-center gap-3 pl-4 pr-2 py-2 rounded-xl z-50"
          style={{ background: "var(--ink)", color: "var(--paper)", boxShadow: "0 12px 32px -10px rgba(0,0,0,.4)" }}>
          <span className="text-[13px]">已刪除 {undoable.ids.length} 則</span>
          <button onClick={undoDelete} className="text-[13px] font-bold px-3 h-8 rounded-lg" style={{ background: "rgba(255,255,255,.12)", color: "var(--paper)" }}>
            復原
          </button>
        </div>
      )}

      {/* ── Toast ── */}
      {toast && (
        <div className="fixed bottom-6 left-1/2 -translate-x-1/2 px-4 py-2.5 rounded-xl flex items-center gap-2 z-50"
          style={{ background: "var(--ink)", color: "var(--paper)", boxShadow: "0 12px 32px -10px rgba(0,0,0,.4)" }}>
          <Icon name={toast.ok ? "check_circle" : "info"} size={15} style={{ color: toast.ok ? "var(--accent-mid)" : "#f0a59c" }} />
          <span className="text-[13px]">{toast.msg}</span>
        </div>
      )}

      {openNote && (
        <NoteDetailModal
          note={openNote}
          onClose={closeNote}
          onOpenRelated={async (id) => {
            try {
              const n = await api.notes.get(id);
              setOpenNote(n);
            } catch {
              /* swallow */
            }
          }}
          onNotePatched={(n) => setOpenNote(n)}
        />
      )}
    </div>
  );
}

export default function NotesPage() {
  return (
    <Suspense fallback={null}>
      <NotesPageContent />
    </Suspense>
  );
}
