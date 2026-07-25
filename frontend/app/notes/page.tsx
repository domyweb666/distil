"use client";

import { useState, useMemo, useEffect, useRef, Suspense } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useRouter, useSearchParams } from "next/navigation";
import Link from "next/link";
import { api, type Note } from "@/lib/api";
import { formatAgo, parseUTC, getISOWeek, ZH_WEEKDAYS } from "@/lib/time";
import { NoteCard } from "@/components/notes/NoteCard";
import { NoteStatusDot } from "@/components/notes/NoteStatusDot";
import { NoteDetailModal } from "@/components/notes/NoteDetailModal";
import { Capture } from "@/components/home/Capture";
import { SetupBanner } from "@/components/home/SetupBanner";
import { ToastStack } from "@/components/ui/ToastStack";
import { ArticleReadyBanner } from "@/components/home/ArticleReadyBanner";
import { useNotifications } from "@/lib/hooks/useNotifications";

// 每頁筆數固定：原本 20/50/100/200 四選一沒人會調，砍成常數
const PAGE_SIZE = 50;

const STATUS_FILTERS = [
  { k: "all",        l: "全部",     dot: null              },
  { k: "pending",    l: "未處理",   dot: "var(--ink-4)"    },
  { k: "processing", l: "處理中",   dot: "#c58a2e"         },
  { k: "ready",      l: "已完成",   dot: "var(--accent)"   },
  { k: "error",      l: "分析失敗", dot: "#b5443a"         },
] as const;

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
  const [view, setView] = useState<"grid" | "list">("grid");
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

  // 頂部日期 meta（原首頁那條 mono 資訊列，合併後移到這裡）
  const dateMeta = useMemo(() => {
    const now = new Date();
    return `${now.getFullYear()} · W${String(getISOWeek(now)).padStart(2, "0")} · 週${ZH_WEEKDAYS[now.getDay()]}`;
  }, []);

  // 全域 SSE 通知（草稿就緒橫幅 + 右上角 toast）——原本掛在首頁，首頁併走後改由這裡承接
  const { toasts: notifToasts, articleReadyDraft, dismissArticleReady, dismissToast } = useNotifications();
  // Capture 擷取/匯入的結果 toast，餵進同一個右上角 ToastStack
  const [captureToasts, setCaptureToasts] = useState<{ id: string; type: string; message: string; payload: Record<string, unknown> }[]>([]);
  const pushCaptureToast = (msg: string, ok = true) => {
    const id = Math.random().toString(36).slice(2);
    setCaptureToasts((p) => [...p.slice(-3), { id, type: ok ? "processing_complete" : "error", message: msg, payload: {} }]);
    setTimeout(() => setCaptureToasts((p) => p.filter((t) => t.id !== id)), 4000);
  };
  const dismissCaptureToast = (id: string) => setCaptureToasts((p) => p.filter((t) => t.id !== id));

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
    queryKey: ["notes", { page, size: PAGE_SIZE, status: apiStatus, include_tags: true }],
    queryFn: () => api.notes.list({ page, size: PAGE_SIZE, status: apiStatus, include_tags: true }),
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

  const { mutate: deleteNotes } = useMutation({
    mutationFn: (ids: string[]) => api.notes.deleteBulk(ids),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["notes"] });
      qc.invalidateQueries({ queryKey: ["notes-stats"] });
      showToast("已刪除選取的筆記");
      exitSelect();
    },
  });

  /* ── Derived data ── */
  const rawItems: Note[] = notesData?.items ?? [];
  const total: number    = notesData?.total ?? 0;

  const pageNotes = useMemo<Note[]>(() => {
    if (q.trim().length >= 2 && searchResults) return searchResults as Note[];
    let list = rawItems;
    if (srcFilter !== "all") list = list.filter((n: Note) => n.source_type === srcFilter);
    if (sort === "links") list = [...list].sort((a: Note, b: Note) => b.connection_count - a.connection_count);
    if (sort === "words") list = [...list].sort((a: Note, b: Note) => b.word_count - a.word_count);
    return list;
  }, [rawItems, searchResults, q, srcFilter, sort]);

  /* ── Status counts from stats endpoint ── */
  const statCounts: Record<string, number> = {
    all:        total,
    pending:    stats?.pending ?? 0,
    processing: stats?.processing ?? 0,
    ready:      stats?.ready ?? 0,
    error:      stats?.error ?? 0,
  };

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
  return (
    <div className="px-10 py-8">
      {/* ── Top meta bar（日期 · 知識庫總量）── */}
      <div className="flex items-center gap-3 mb-6 font-mono text-[11px]" style={{ color: "var(--ink-3)" }}>
        <span className="uppercase tracking-[0.18em]">{dateMeta}</span>
        <span className="w-1 h-1 rounded-full" style={{ background: "var(--ink-4)" }} />
        <span style={{ color: "var(--ink-4)" }}>知識庫 · {(stats?.total ?? total).toLocaleString()} 篇</span>
      </div>

      {/* ── Capture：萬能輸入（原首頁核心，合併後放清單最上方；收合成一行、置中收窄）── */}
      <div className="mb-8 max-w-2xl mx-auto">
        <SetupBanner />
        <Capture onToast={pushCaptureToast} />
      </div>

      {/* ── Header ── */}
      <div className="flex items-end justify-between mb-6">
        <div>
          <div className="font-mono text-[11px] uppercase tracking-[0.18em] mb-1" style={{ color: "var(--ink-3)" }}>
            所有筆記 · {total.toLocaleString()}
          </div>
          <h1 className="font-serif" style={{ fontSize: 34, letterSpacing: "-0.01em" }}>筆記</h1>
        </div>
        <div className="flex items-center gap-2 flex-wrap justify-end">
          {!selectMode ? (
            <button onClick={() => setSelectMode(true)} className="btn btn-ghost">
              <span className="material-symbols-outlined" style={{ fontSize: 16 }}>check_box</span>選取
            </button>
          ) : (
            <button onClick={exitSelect} className="btn btn-ghost">
              <span className="material-symbols-outlined" style={{ fontSize: 16 }}>close</span>取消
            </button>
          )}
          <Link href="/import" className="btn btn-ghost">
            <span className="material-symbols-outlined" style={{ fontSize: 17 }}>download</span>匯入
          </Link>
        </div>
      </div>

      {/* ── 自動生成文章開關 ── */}
      <div
        className="paper mb-4 flex items-center gap-3 px-4 py-3 rounded-xl"
        style={{ border: "1px solid var(--line-2)" }}
      >
        <span
          className={`material-symbols-outlined shrink-0${autoStatus?.running ? " animate-spin" : ""}`}
          style={{ fontSize: 20, color: autoOn ? "var(--accent)" : "var(--ink-4)" }}
        >
          {autoStatus?.running ? "progress_activity" : autoOn ? "auto_awesome" : "auto_awesome_off"}
        </span>
        <div className="flex-1 min-w-0">
          <div className="text-[13.5px] font-medium" style={{ color: "var(--ink)" }}>自動把筆記變成文章</div>
          <div className="text-[12px] mt-0.5" style={{ color: "var(--ink-3)" }}>
            {autoStatusLine}
          </div>
          {/* 失敗原因：不再無聲空轉——額度耗盡、逾時等原因直接攤在這裡 */}
          {autoErrorLine && (
            <div className="text-[12px] mt-0.5 flex items-start gap-1" style={{ color: "var(--warn)" }}>
              <span className="material-symbols-rounded shrink-0" style={{ fontSize: 14, lineHeight: "16px" }}>
                warning
              </span>
              <span className="min-w-0">{autoErrorLine}</span>
            </div>
          )}
          {/* 進度條：讓「有沒有在跑」看得見——生成中圖示轉圈，每完成一篇這條就往前走 */}
          {autoProgress && (
            <div className="mt-1.5 flex items-center gap-2">
              <div
                className="flex-1 h-1.5 rounded-full overflow-hidden"
                style={{ background: "var(--line)" }}
              >
                <div
                  className="h-full rounded-full transition-all duration-700"
                  style={{
                    width: `${autoProgress.pct}%`,
                    background: "var(--accent)",
                    opacity: autoProgress.running ? 1 : 0.65,
                  }}
                />
              </div>
              <span
                className="text-[11px] tabular-nums shrink-0"
                style={{ color: "var(--ink-4)" }}
                title={`已生成 ${autoProgress.done} 篇 · 還有 ${autoProgress.pending} 個成熟主題待生成`}
              >
                {autoProgress.done}/{autoProgress.total}（{autoProgress.pct}%）
              </span>
            </div>
          )}
        </div>
        {autoOn && (
          <button
            onClick={() => checkNow()}
            disabled={checkingNow}
            className="btn btn-ghost text-[12px] px-3 py-1.5 rounded-lg shrink-0 flex items-center gap-1"
            style={{ border: "1px solid var(--line-2)", opacity: checkingNow ? 0.6 : 1 }}
            title="立即掃描一次成熟主題並開始生成，不用等 30 分鐘的自動排程"
          >
            <span className="material-symbols-outlined" style={{ fontSize: 14 }}>
              {checkingNow ? "hourglass_top" : "bolt"}
            </span>
            {checkingNow ? "檢查中…" : "立即檢查"}
          </button>
        )}
        <button
          onClick={() => toggleAutoGen(!autoOn)}
          disabled={togglingAuto}
          role="switch"
          aria-checked={autoOn}
          title={autoOn ? "點一下關閉自動生成" : "點一下開啟自動生成"}
          className="shrink-0 relative rounded-full transition-colors"
          style={{
            width: 44, height: 24,
            background: autoOn ? "var(--accent)" : "var(--line)",
            opacity: togglingAuto ? 0.6 : 1,
          }}
        >
          <span
            className="absolute rounded-full transition-all"
            style={{
              width: 18, height: 18, top: 3,
              left: autoOn ? 23 : 3,
              background: "var(--paper)",
            }}
          />
        </button>
      </div>

      {/* ── 修復橫幅：只在有分析失敗的筆記時出現 ── */}
      {(stats?.error ?? 0) > 0 && (
        <div
          className="paper mb-4 flex items-center gap-3 px-4 py-3 rounded-xl"
          style={{ background: "oklch(0.97 0.03 80)", border: "1px solid oklch(0.85 0.09 80)" }}
        >
          <span className="material-symbols-outlined msf" style={{ fontSize: 18, color: "oklch(0.50 0.12 65)" }}>
            build_circle
          </span>
          <span className="text-[13px] flex-1" style={{ color: "oklch(0.40 0.10 65)" }}>
            {stats!.error.toLocaleString()} 篇筆記分析失敗。點一下重試，系統會自動排回佇列。
          </span>
          <button
            onClick={() => repairAll()}
            disabled={repairing}
            className="btn btn-ink shrink-0"
            style={{ opacity: repairing ? 0.6 : 1 }}
          >
            <span className="material-symbols-outlined msf" style={{ fontSize: 15 }}>
              {repairing ? "hourglass_top" : "auto_awesome"}
            </span>
            {repairing ? "排入中…" : "一鍵重試"}
          </button>
        </div>
      )}

      {/* ── Search ── */}
      <div className="paper mb-4 flex items-center gap-2 px-4 py-2.5" style={{ border: "1px solid var(--line-2)" }}>
        <span className="material-symbols-outlined" style={{ fontSize: 19, color: "var(--ink-3)" }}>search</span>
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="語意搜尋：用一句話描述你要找的筆記⋯"
          className="flex-1 bg-transparent outline-none text-[14px]"
        />
        {q && (
          <button onClick={() => setQ("")} className="material-symbols-outlined" style={{ fontSize: 18, color: "var(--ink-4)" }}>
            close
          </button>
        )}
      </div>

      {/* ── Status filter pills ── */}
      <div className="flex items-center gap-1.5 mb-4 flex-wrap">
        {STATUS_FILTERS.map(({ k, l, dot }) => (
          <button
            key={k}
            onClick={() => changeStatus(k)}
            className="flex items-center gap-1.5 px-3 h-8 rounded-full text-[12px] transition-colors"
            style={{
              background: statusFilter === k ? "var(--ink)" : "transparent",
              color:      statusFilter === k ? "var(--paper)" : "var(--ink-2)",
              border: "1px solid " + (statusFilter === k ? "var(--ink)" : "var(--line-2)"),
            }}
          >
            {dot && <span style={{ display: "inline-block", width: 6, height: 6, borderRadius: 999, background: dot }} />}
            <span className="font-mono font-medium">{(statCounts[k] ?? 0).toLocaleString()}</span>
            <span>{l}</span>
          </button>
        ))}
        {/* ── 檢視下拉：排序 + 版面收成一顆按鈕 ── */}
        <div className="flex-1" />
        <div className="relative self-center" ref={viewMenuRef}>
          <button
            onClick={() => setViewMenuOpen((v) => !v)}
            className="flex items-center gap-1.5 px-3 h-8 rounded-full text-[12px] transition-colors"
            style={{
              background: viewMenuOpen ? "var(--canvas-dim)" : "transparent",
              color: "var(--ink-2)",
              border: "1px solid var(--line-2)",
            }}
          >
            <span className="material-symbols-outlined" style={{ fontSize: 15 }}>tune</span>
            檢視 · {sort === "recent" ? "最近" : sort === "links" ? "連結數" : "字數"}
          </button>
          {viewMenuOpen && (
            <div
              className="absolute right-0 top-[38px] w-[200px] rounded-xl p-3 z-30 paper"
              style={{ border: "1px solid var(--line-2)", background: "var(--paper)", boxShadow: "0 8px 24px rgba(0,0,0,0.10)" }}
            >
              <div className="font-mono text-[10px] uppercase tracking-[0.15em] mb-2" style={{ color: "var(--ink-4)" }}>排序</div>
              <div className="flex rounded-lg p-0.5 mb-3" style={{ background: "var(--canvas-dim)" }}>
                {([ ["recent","最近"], ["links","連結數"], ["words","字數"] ] as const).map(([k,l]) => (
                  <SegBtn key={k} active={sort === k} onClick={() => setSort(k)}>{l}</SegBtn>
                ))}
              </div>
              <div className="font-mono text-[10px] uppercase tracking-[0.15em] mb-2" style={{ color: "var(--ink-4)" }}>版面</div>
              <div className="flex rounded-lg p-0.5" style={{ background: "var(--canvas-dim)" }}>
                <SegBtn active={view === "grid"} onClick={() => setView("grid")}>
                  <span className="material-symbols-outlined" style={{ fontSize: 15 }}>grid_view</span>
                </SegBtn>
                <SegBtn active={view === "list"} onClick={() => setView("list")}>
                  <span className="material-symbols-outlined" style={{ fontSize: 15 }}>view_list</span>
                </SegBtn>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* ── Selection action bar ── */}
      {selectMode && (
        <div className="paper mb-5 flex items-center gap-3 px-4 py-2.5 sticky z-10"
          style={{ top: 64, background: "var(--ink)", color: "var(--paper)", border: "none" }}>
          <span className="font-mono text-[12px]">已選 {selected.size} 則</span>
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
            className="flex items-center gap-1.5 px-3 h-8 rounded text-[12px]"
            style={{ color: selected.size > 0 ? "var(--paper)" : "rgba(255,255,255,.35)" }}>
            <span className="material-symbols-outlined" style={{ fontSize: 15 }}>auto_awesome</span>重新分析
          </button>
          <button disabled={selected.size === 0}
            onClick={() => { if (!confirm(`確定刪除 ${selected.size} 則筆記？`)) return; deleteNotes(Array.from(selected)); }}
            className="flex items-center gap-1.5 px-3 h-8 rounded text-[12px]"
            style={{ color: selected.size > 0 ? "#f0a59c" : "rgba(255,255,255,.35)" }}>
            <span className="material-symbols-outlined" style={{ fontSize: 15 }}>delete</span>刪除
          </button>
        </div>
      )}

      {/* ── Notes grid / list ── */}
      {isFetching && pageNotes.length === 0 ? (
        <div className="grid grid-cols-3 gap-5">
          {Array.from({ length: 6 }).map((_, i) => (
            <div key={i} className="paper shimmer" style={{ height: 200, borderRadius: 14 }} />
          ))}
        </div>
      ) : pageNotes.length === 0 ? (
        <div className="paper p-14 text-center" style={{ color: "var(--ink-3)" }}>
          <div className="font-serif" style={{ fontSize: 20 }}>沒有符合的筆記</div>
          <div className="text-[13px] mt-2">試試清除篩選或改用其他關鍵字。</div>
        </div>
      ) : view === "grid" ? (
        <div className="grid grid-cols-3 gap-5">
          {pageNotes.map((n) => (
            <NoteCard key={n.id} note={n} onOpen={openNoteById}
              selectable={selectMode} selected={selected.has(n.id)} onToggleSelect={toggleSel} />
          ))}
        </div>
      ) : (
        <div className="space-y-2">
          {pageNotes.map((n) => (
            <div key={n.id}
              onClick={() => selectMode ? toggleSel(n.id) : openNoteById(n)}
              role="button"
              tabIndex={0}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  selectMode ? toggleSel(n.id) : openNoteById(n);
                }
              }}
              className="paper hover-lift cursor-pointer flex items-center gap-4 px-5 py-3.5"
              style={{ outline: selectMode && selected.has(n.id) ? "2px solid var(--ink)" : "none", outlineOffset: -2 }}>
              {selectMode && (
                <div className="w-5 h-5 rounded flex items-center justify-center shrink-0"
                  style={{ background: selected.has(n.id) ? "var(--ink)" : "var(--paper)",
                    border: "1.5px solid " + (selected.has(n.id) ? "var(--ink)" : "var(--line-2)") }}>
                  {selected.has(n.id) && <span className="material-symbols-outlined" style={{ fontSize: 13, color: "var(--paper)" }}>check</span>}
                </div>
              )}
              <span className="font-mono text-[10px] w-24 shrink-0" style={{ color: "var(--ink-4)" }}>
                {formatAgo(n.updated_at)}
              </span>
              <div className="flex-1 min-w-0">
                <div className="font-serif font-medium truncate" style={{ fontSize: 15 }}>{n.title ?? "(無標題)"}</div>
                <div className="text-[12.5px] truncate" style={{ color: "var(--ink-3)" }}>{n.summary ?? ""}</div>
              </div>
              <div className="flex items-center gap-2 shrink-0 flex-wrap justify-end">
                {(n.tag_names ?? []).slice(0, 2).map((t) => (
                  <span key={t} className="chip" style={{ fontSize: 10 }}>{t}</span>
                ))}
              </div>
              <NoteStatusDot status={n.status} />
              <div className="flex items-center gap-3 font-mono text-[11px] shrink-0" style={{ color: "var(--ink-4)" }}>
                {n.word_count > 0 && <span>{n.word_count}字</span>}
                {n.connection_count > 0 && (
                  <span className="flex items-center gap-0.5">
                    <span className="material-symbols-outlined" style={{ fontSize: 12 }}>star</span>
                    {n.connection_count}
                  </span>
                )}
              </div>
            </div>
          ))}
        </div>
      )}

      {/* ── Pagination ── */}
      {totalPages > 1 && (
        <div className="flex items-center justify-center gap-3 mt-8">
          <button
            disabled={page <= 1}
            onClick={() => setPage((p) => p - 1)}
            className="btn btn-ghost"
            style={{ opacity: page <= 1 ? 0.4 : 1 }}
          >
            <span className="material-symbols-outlined" style={{ fontSize: 18 }}>chevron_left</span>
            上一頁
          </button>
          {/* 頁碼可直接輸入跳頁：270 頁只靠前後鍵翻不完 */}
          <span className="font-mono text-[12px] flex items-center gap-1.5" style={{ color: "var(--ink-3)" }}>
            <input
              key={page}
              type="number"
              min={1}
              max={totalPages}
              defaultValue={page}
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
              className="w-14 text-center bg-transparent outline-none rounded-md"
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
            <span className="material-symbols-outlined" style={{ fontSize: 18 }}>chevron_right</span>
          </button>
        </div>
      )}

      {/* ── Toast ── */}
      {toast && (
        <div className="fixed bottom-6 left-1/2 -translate-x-1/2 paper px-4 py-2.5 flex items-center gap-2 z-50"
          style={{ background: "var(--ink)", color: "var(--paper)", border: "none", boxShadow: "0 12px 32px -10px rgba(0,0,0,.4)" }}>
          <span className="material-symbols-outlined msf" style={{ fontSize: 15, color: toast.ok ? "var(--accent)" : "#f0a59c" }}>
            {toast.ok ? "check_circle" : "info"}
          </span>
          <span className="text-[13px]">{toast.msg}</span>
        </div>
      )}

      {/* ── 右上角全域通知：Capture 結果 + SSE 事件（草稿就緒等）── */}
      <ToastStack
        toasts={[...notifToasts, ...captureToasts]}
        onDismiss={(id) => { dismissToast(id); dismissCaptureToast(id); }}
      />
      {articleReadyDraft && (
        <ArticleReadyBanner draft={articleReadyDraft} onDismiss={dismissArticleReady} />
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
