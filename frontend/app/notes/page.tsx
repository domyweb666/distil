"use client";

import { useState, useMemo, useEffect, useRef, Suspense } from "react";
import { toast } from "@/lib/toast";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useRouter, useSearchParams } from "next/navigation";
import Link from "next/link";
import { api, type Note } from "@/lib/api";
import { formatAgo, parseUTC } from "@/lib/time";
import { NoteCard } from "@/components/notes/NoteCard";
import { NoteStatusDot } from "@/components/notes/NoteStatusDot";
import { NoteDetailModal } from "@/components/notes/NoteDetailModal";
import { Icon } from "@/components/ui/Icon";
import { Capture } from "@/components/home/Capture";
import { AutoGenerationLine } from "@/app/settings/AutoGeneration";

// 每頁筆數固定：原本 20/50/100/200 四選一沒人會調，砍成常數
const PAGE_SIZE = 50;

const SRC_FILTERS = [
  { k: "all",     l: "全部" },
  { k: "text",    l: "手寫" },
  { k: "pdf",     l: "PDF"  },
  { k: "youtube", l: "影片" },
  { k: "image",   l: "圖片" },
] as const;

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
    <button aria-pressed={active}
      onClick={onClick}
      className="seg-item" >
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
  const qc = useQueryClient();
  const router = useRouter();
  const searchParams = useSearchParams();

  /* ── /notes?focus=capture：別頁按「新筆記」或 Ctrl+N 跳來，游標直接落進捕捉框並撐開 ──
     捕捉框掛上時已經安靜聚焦過，再呼叫 focus() 不會觸發 onFocus、框撐不開，
     所以發它自己聽的 sunji:capture 事件（聚焦＋撐開）。
     聚焦完把參數清掉，重新整理或上一頁不會再搶一次焦點。 */
  const focusParam = searchParams.get("focus");
  useEffect(() => {
    if (focusParam !== "capture") return;
    const raf = requestAnimationFrame(() => {
      document.querySelector<HTMLElement>("[data-capture-input]")?.focus();
      window.dispatchEvent(new CustomEvent("sunji:capture"));
      if (!searchParams.get("id")) router.replace("/notes", { scroll: false });
    });
    return () => cancelAnimationFrame(raf);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusParam]);

  /* ── 平常進種下頁是來翻筆記、篩選的：捕捉框掛上時會自己搶游標（收成頁要這樣），
     這頁把它還回去，免得打的字跑進新筆記、框一直亮著聚焦光圈。
     只看進頁那一刻：?focus=capture 或之後按 Ctrl+N 才放進格子。
     子元件的 effect 先跑，所以這裡跑的時候捕捉框已經聚焦好了 */
  useEffect(() => {
    if (searchParams.get("focus") === "capture") return;
    const el = document.querySelector<HTMLElement>("[data-capture-input]");
    if (el && document.activeElement === el) el.blur();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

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
    // 6 秒內可復原（W2-12）；toast 的「復原」按鈕與上面的計時器同一個 6 秒
    toast(`已刪除 ${ids.length} 則`, {
      tone: "info",
      duration: 6000,
      key: "notes:undo",
      action: {
        label: "復原",
        run: () => {
          window.clearTimeout(timer);
          setHiddenIds((h) => { const n = new Set(h); ids.forEach((i) => n.delete(i)); return n; });
          setUndoable(null);
        },
      },
    });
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
  const showToast = (msg: string, ok = false) => toast(msg, { tone: ok ? "ok" : "error" });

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
  // 連結規則升版後，背景 relink worker 逐篇重新驗證；只是個安靜的進度指示，不是按鈕
  const relinking = stats?.relink_pending ?? 0;
  const subtitle = failed > 0
    ? `${total.toLocaleString()} 則，${failed.toLocaleString()} 則分析失敗`
    : busy > 0
      ? `${total.toLocaleString()} 則，${busy.toLocaleString()} 則還在分析`
      : `${total.toLocaleString()} 則，全部分析完成`;

  return (
    <div className="page flex flex-col gap-3">
      {/* ── 頁首：名字、數量；動作靠右 ── */}
      <div className="page-head flex-wrap" style={{ marginBottom: 0 }}>
        <h1 className="page-title">種下</h1>
        <span className="text-sm" style={{ color: "var(--ap-text-2)" }}>{subtitle}</span>
        <div className="flex items-center gap-1 ml-auto">
          {!selectMode ? (
            <button onClick={() => setSelectMode(true)} className="btn btn-ghost" title="一次選好幾則，重新分析或刪除">
              <Icon name="check_box" size={16} />選取
            </button>
          ) : (
            <button onClick={exitSelect} className="btn btn-soft" aria-pressed="true">
              <Icon name="close" size={16} />取消
            </button>
          )}
          <Link href="/import" className="btn btn-ghost" title="從檔案、資料夾或其他筆記軟體匯入">
            <Icon name="download" size={16} />匯入
          </Link>
          <div className="relative" ref={viewMenuRef}>
            <button
              onClick={() => setViewMenuOpen((v) => !v)}
              aria-label="檢視方式"
              aria-expanded={viewMenuOpen}
              title="排序、版面、來源"
              className="btn-icon" >
              <Icon name="tune" size={16} />
            </button>
            {viewMenuOpen && (
              <div
                className="popover pop-in absolute right-0 top-[40px] w-[248px] p-3 z-30"
                style={{ transformOrigin: "top right" }}
              >
                <div className="panel-title mb-1.5">排序</div>
                <div className="seg flex mb-3">
                  {([ ["recent","最近"], ["links","連結數"], ["words","字數"] ] as const).map(([k,l]) => (
                    <SegBtn key={k} active={sort === k} onClick={() => setSort(k)}>{l}</SegBtn>
                  ))}
                </div>
                <div className="panel-title mb-1.5">版面</div>
                <div className="seg flex mb-3">
                  <SegBtn active={view === "list"} onClick={() => setView("list")}><Icon name="view_list" size={15} /> 清單</SegBtn>
                  <SegBtn active={view === "grid"} onClick={() => setView("grid")}><Icon name="grid_view" size={15} /> 卡片</SegBtn>
                </div>
                <div className="panel-title mb-1.5">來源</div>
                <div className="seg flex flex-wrap">
                  {SRC_FILTERS.map(({ k, l }) => (
                    <SegBtn key={k} active={srcFilter === k} onClick={() => setSrcFilter(k)}>{l}</SegBtn>
                  ))}
                </div>
              </div>
            )}
          </div>
        </div>
      </div>

      {/* ── 種下頁也能種：跟收成頁同一個捕捉框；進頁不搶游標，Ctrl+N 在這頁才聚焦它 ── */}
      <Capture onToast={(msg, ok = true) => toast(msg, { tone: ok ? "ok" : "error" })} />

      {/* ── 一列：只找筆記的搜尋框（全站搜尋在頂部工具列）＋篩選 ── */}
      <div className="flex flex-wrap items-center gap-2">
      <div className="search-field flex-1 min-w-[240px]" style={{ maxWidth: "none" }}>
        <Icon name="search" size={16} />
        <label htmlFor="notes-q" className="sr-only">搜尋筆記</label>
        <input
          id="notes-q"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="找筆記，用關鍵字或一句話描述都行"
        />
        {q && (
          <button onClick={() => setQ("")} aria-label="清除搜尋" className="btn-icon btn-icon-sm mr-1" >
            <Icon name="close" size={14} />
          </button>
        )}
      </div>

        {/* 篩選：平常只有兩格；處理中 / 失敗只在數字不是 0 時冒出來 */}
        <div role="group" aria-label="篩選" className="seg">
          <button
            type="button"
            aria-pressed={conn === "all" && statusFilter === "all"}
            onClick={() => { setConn("all"); changeStatus("all"); }}
            className="seg-item" >
            最近
          </button>
          <button
            type="button"
            aria-pressed={conn === "isolated"}
            onClick={() => { setConn("isolated"); changeStatus("all"); }}
            title="還沒跟任何筆記連起來的"
            className="seg-item" >
            還沒長成主題
          </button>
          {busy > 0 && (
            <button
              type="button"
              aria-pressed={statusFilter === "processing" || statusFilter === "pending"}
              onClick={() => { setConn("all"); changeStatus(stats && stats.processing > 0 ? "processing" : "pending"); }}
              className="seg-item" >
              <span className="w-1.5 h-1.5 rounded-full" style={{ background: "var(--ap-warning)" }} />
              分析中 {busy.toLocaleString()}
            </button>
          )}
          {failed > 0 && (
            <button
              type="button"
              aria-pressed={statusFilter === "error"}
              onClick={() => { setConn("all"); changeStatus("error"); }}
              className="seg-item" >
              <span className="w-1.5 h-1.5 rounded-full" style={{ background: "var(--ap-danger-fill)" }} />
              失敗 {failed.toLocaleString()}
            </button>
          )}
        </div>
        {relinking > 0 && (
          <span
            className="inline-flex items-center gap-1.5 tabular-nums text-xs"
            style={{ color: "var(--ap-text-2)" }}
            title="連結規則更新後，背景逐篇重新驗證筆記之間的連結；跑完之前主題地圖不會重建"
          >
            <span
              className="live-dot"
              style={{ display: "inline-block", width: 6, height: 6, borderRadius: 999, background: "var(--ap-text-3)" }}
              aria-hidden
            />
            連結重新驗證中 {relinking.toLocaleString()} 則
          </span>
        )}
        {failed > 0 && (
          <button
            onClick={() => repairAll()}
            disabled={repairing}
            className="btn btn-soft"
            title="把分析失敗的筆記重新排回佇列"
          >
            <Icon name={repairing ? "hourglass_top" : "autorenew"} size={16} />
            {repairing ? "排入中⋯" : "重試失敗的"}
          </button>
        )}
      </div>

      {/* ── 自動長文章：只留一行狀態，開關在設定頁「文章生成」 ── */}
      <AutoGenerationLine />

      {/* ── Selection action bar ── */}
      {selectMode && (
        <div className="flex items-center gap-3 pl-4 pr-2 h-10 rounded-lg sticky z-10 shadow-float"
          style={{ top: "calc(var(--shell-toolbar-h) + var(--sp-2))", background: "var(--ap-inverse-bg)", color: "var(--ap-text-on-color)" }}>
          <span className="text-base font-medium tabular-nums">已選 {selected.size} 則</span>
          <button onClick={() => setSelected(new Set(pageNotes.map((n) => n.id)))}
            className="text-sm opacity-80 hover:opacity-100 underline underline-offset-2">
            全選本頁
          </button>
          {selected.size > 0 && (
            <button onClick={() => setSelected(new Set())}
              className="text-sm opacity-80 hover:opacity-100 underline underline-offset-2">清除</button>
          )}
          <div className="flex-1" />
          <button disabled={selected.size === 0}
            onClick={() => reanalyzeBulk(Array.from(selected))}
            className="toast-action inline-flex items-center gap-1.5 disabled:opacity-45">
            <Icon name="auto_awesome" size={14} />重新分析
          </button>
          <button disabled={selected.size === 0}
            onClick={() => deleteNotes(Array.from(selected))}
            className="toast-action inline-flex items-center gap-1.5 disabled:opacity-45"
            style={{ color: "var(--sj-danger-on-inverse)" }}>
            <Icon name="delete" size={14} />刪除
          </button>
        </div>
      )}

      {/* ── Notes list / grid ── */}
      {isFetching && pageNotes.length === 0 ? (
        <div className="flex flex-col gap-2">
          {Array.from({ length: 6 }).map((_, i) => (
            <div key={i} className="paper shimmer" style={{ height: 52 }} />
          ))}
        </div>
      ) : pageNotes.length === 0 ? (
        <div className="paper p-12 text-center" style={{ color: "var(--ap-text-2)", borderStyle: "dashed" }}>
          <div className="text-lg font-semibold" style={{ color: "var(--ap-text)" }}>沒有符合的筆記</div>
          <div className="text-base mt-1">換個關鍵字，或把篩選切回「最近」。</div>
        </div>
      ) : view === "grid" ? (
        <div className="grid gap-3" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(240px, 1fr))" }}>
          {pageNotes.map((n) => (
            <NoteCard key={n.id} note={n} onOpen={openNoteById}
              selectable={selectMode} selected={selected.has(n.id)} onToggleSelect={toggleSel} />
          ))}
        </div>
      ) : (
        <div className="flex flex-col gap-4">
          {grouped.map((g) => (
            <section key={g.label || "all"} className="flex flex-col gap-1.5">
              {g.label && <h2 className="panel-title px-1">{g.label}</h2>}
              <div className="paper overflow-hidden">
                {g.items.map((n, i) => {
                  const tags = n.tag_names ?? [];
                  const isSel = selected.has(n.id);
                  return (
                    <button
                      key={n.id}
                      type="button"
                      onClick={() => selectMode ? toggleSel(n.id) : openNoteById(n)}
                      aria-pressed={selectMode ? isSel : undefined}
                      className="row w-full text-left flex items-center gap-3 px-4 py-2.5"
                      style={{
                        borderTop: i > 0 ? "1px solid var(--ap-sep-soft)" : "none",
                        backgroundColor: selectMode && isSel ? "var(--ap-accent-bg)" : undefined,
                      }}
                    >
                      {selectMode && (
                        <span className="w-4 h-4 rounded-sm flex items-center justify-center shrink-0"
                          style={{ background: isSel ? "var(--ap-accent)" : "var(--ap-surface)", boxShadow: isSel ? "none" : "inset 0 0 0 1px var(--ap-border-strong)" }}>
                          {isSel && <Icon name="check" size={12} style={{ color: "var(--ap-accent-on)" }} />}
                        </span>
                      )}
                      <div className="flex-1 min-w-0 flex flex-col gap-0.5">
                        <div className="flex items-center gap-2 min-w-0">
                          <span className="text-base font-medium truncate" style={{ color: "var(--ap-text)" }}>{n.title ?? "（無標題）"}</span>
                          {n.status !== "ready" && <NoteStatusDot status={n.status} />}
                        </div>
                        <div className="text-sm truncate" style={{ color: "var(--ap-text-2)" }}>{n.summary ?? ""}</div>
                      </div>
                      <div className="hidden mid:flex items-center gap-1.5 shrink-0">
                        {tags.slice(0, 2).map((t) => (
                          <span key={t} className="chip">{t}</span>
                        ))}
                        {tags.length > 2 && <span className="text-xs" style={{ color: "var(--ap-text-2)" }}>+{tags.length - 2}</span>}
                      </div>
                      <span className="text-xs shrink-0 w-14 text-right tabular-nums" style={{ color: "var(--ap-text-2)" }}>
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
        <div className="flex items-center justify-center gap-2 mt-2">
          <button
            disabled={page <= 1}
            onClick={() => setPage((p) => p - 1)}
            className="btn btn-ghost"
          >
            <Icon name="chevron_left" size={16} />
            上一頁
          </button>
          <span className="text-sm flex items-center gap-1.5 tabular-nums" style={{ color: "var(--ap-text-2)" }}>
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
              className="input text-center tabular-nums"
              style={{ width: 56, height: 26, padding: 0 }}
            />
            <span>/ {totalPages.toLocaleString()}</span>
          </span>
          <button
            disabled={page >= totalPages}
            onClick={() => setPage((p) => p + 1)}
            className="btn btn-ghost"
          >
            下一頁
            <Icon name="chevron_right" size={16} />
          </button>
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
