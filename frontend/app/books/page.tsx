"use client";

/**
 * 書：把一個領域的子題文章編成一本書。
 * 流程：選領域 → 架構師在背景編目錄（SSE 通知）→ 使用者調目錄（改章名/排序/砍章）
 * → 逐章生成 → 匯出 markdown。
 * 生成類動作全部入列即回；頁面靠 SSE 失效重抓 + 生成中每 15 秒輪詢兜底。
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type Book, type BookChapterItem } from "@/lib/api";
import { formatAgo } from "@/lib/time";

const STATUS_LABEL: Record<string, string> = {
  outline_generating: "編目錄中…",
  ready: "可編輯",
  error: "失敗",
};

const CH_STATUS: Record<string, { label: string; color: string }> = {
  pending: { label: "未生成", color: "var(--ink-4)" },
  generating: { label: "生成中…", color: "var(--accent)" },
  ready: { label: "已完成", color: "var(--ok, #3a7d44)" },
  error: { label: "失敗", color: "var(--warn, #b4552d)" },
};

export default function BooksPage() {
  const qc = useQueryClient();
  const [activeId, setActiveId] = useState<string | null>(null);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [toast, setToast] = useState<string | null>(null);

  const showToast = useCallback((msg: string) => {
    setToast(msg);
    window.setTimeout(() => setToast(null), 5000);
  }, []);

  const { data: books } = useQuery({
    queryKey: ["books"],
    queryFn: () => api.books.list(),
    refetchInterval: (q) =>
      (q.state.data ?? []).some((b) => b.status === "outline_generating") ? 15_000 : false,
  });

  const { data: book } = useQuery({
    queryKey: ["book", activeId],
    queryFn: () => api.books.get(activeId!),
    enabled: !!activeId,
    refetchInterval: (q) => {
      const b = q.state.data as Book | undefined;
      if (!b) return false;
      const busy = b.status === "outline_generating" || b.chapters.some((c) => c.status === "generating");
      return busy ? 15_000 : false;
    },
  });

  // SSE：書相關事件一律失效重抓（AppShell 全域連線扇出的 window 事件）
  useEffect(() => {
    const onSse = (e: Event) => {
      const data = (e as CustomEvent).detail as Record<string, unknown> & { type: string };
      if (!String(data.type || "").startsWith("book_")) return;
      qc.invalidateQueries({ queryKey: ["books"] });
      if (data.book_id) qc.invalidateQueries({ queryKey: ["book", data.book_id] });
    };
    window.addEventListener("ainote:sse", onSse);
    return () => window.removeEventListener("ainote:sse", onSse);
  }, [qc]);

  // 開新書
  const { data: domains } = useQuery({
    queryKey: ["book-domains"],
    queryFn: () => api.books.domains(),
    enabled: pickerOpen,
    staleTime: 60_000,
  });
  const { mutate: createBook, isPending: creating } = useMutation({
    mutationFn: (domainIdx: number) => api.books.create(domainIdx),
    onSuccess: (data) => {
      setPickerOpen(false);
      setActiveId(data.book_id);
      qc.invalidateQueries({ queryKey: ["books"] });
      showToast("架構師開始編目錄（約 3–6 分鐘），編好會通知");
    },
    onError: (e) => showToast(e instanceof Error ? e.message : "開書失敗"),
  });

  const refetchBook = useCallback(() => {
    qc.invalidateQueries({ queryKey: ["books"] });
    if (activeId) qc.invalidateQueries({ queryKey: ["book", activeId] });
  }, [qc, activeId]);

  const { mutate: generateChapter } = useMutation({
    mutationFn: (chapterId: string) => api.books.generateChapter(activeId!, chapterId),
    onSuccess: () => {
      refetchBook();
      showToast("章節開始生成（約 3–6 分鐘），完成會通知");
    },
    onError: (e) => showToast(e instanceof Error ? e.message : "章節生成啟動失敗"),
  });

  const { mutate: writeAll } = useMutation({
    mutationFn: () => api.books.writeAll(activeId!),
    onSuccess: (data) => {
      refetchBook();
      showToast(`開始生成 ${data.total} 章（一章約 3–8 分鐘，依序寫），每章完成都會通知`);
    },
    onError: (e) => showToast(e instanceof Error ? e.message : "全書生成啟動失敗"),
  });

  const { mutate: deleteBook } = useMutation({
    mutationFn: (id: string) => api.books.delete(id),
    onSuccess: () => {
      setActiveId(null);
      qc.invalidateQueries({ queryKey: ["books"] });
    },
  });

  const { mutate: regenerateOutline } = useMutation({
    mutationFn: () => api.books.regenerateOutline(activeId!),
    onSuccess: () => {
      refetchBook();
      showToast("架構師重新編目錄中（約 3–6 分鐘），編好會通知");
    },
    onError: (e) => showToast(e instanceof Error ? e.message : "重編目錄啟動失敗"),
  });

  const busy = !!book && (book.status === "outline_generating" || book.chapters.some((c) => c.status === "generating"));

  return (
    <main className="flex h-full min-h-0">
      {/* 書列表 */}
      <div className="w-72 shrink-0 h-full overflow-y-auto hairline-r px-3 py-4">
        <div className="flex items-center justify-between px-1 mb-3">
          <h1 className="font-serif font-semibold" style={{ fontSize: 18, color: "var(--ink)" }}>書</h1>
          <button
            onClick={() => setPickerOpen(true)}
            className="btn btn-ink flex items-center gap-1"
            style={{ fontSize: 12 }}
          >
            <span className="material-symbols-outlined" style={{ fontSize: 14 }}>add</span>
            新書
          </button>
        </div>

        {(books ?? []).length === 0 && (
          <div className="px-2 py-8 text-[12.5px] leading-relaxed" style={{ color: "var(--ink-3)" }}>
            還沒有書。按「新書」選一個領域，AI 會把該領域的文章編排成一本書的目錄，
            你調整後再逐章生成。
          </div>
        )}

        <div className="flex flex-col gap-2">
          {(books ?? []).map((b) => (
            <button
              key={b.id}
              onClick={() => setActiveId(b.id)}
              className="text-left rounded-xl px-3 py-2.5"
              style={{
                border: `1px solid ${activeId === b.id ? "var(--accent)" : "var(--line)"}`,
                background: "var(--canvas-dim)",
              }}
            >
              <div className="font-serif font-medium text-[13.5px] truncate" style={{ color: "var(--ink)" }}>
                {b.title || "（未命名書）"}
              </div>
              <div className="flex items-center gap-2 mt-1 text-[11px]" style={{ color: "var(--ink-4)" }}>
                <span>{STATUS_LABEL[b.status] ?? b.status}</span>
                {b.chapter_count > 0 && <span>{b.ready_count}/{b.chapter_count} 章完成</span>}
                <span className="ml-auto">{formatAgo(b.updated_at)}</span>
              </div>
            </button>
          ))}
        </div>
      </div>

      {/* 書詳情 */}
      <div className="flex-1 min-w-0 h-full overflow-y-auto">
        {!book ? (
          <div className="h-full flex items-center justify-center text-[13px]" style={{ color: "var(--ink-4)" }}>
            選一本書，或按「新書」開始
          </div>
        ) : (
          <BookDetail
            book={book}
            busy={busy}
            onGenerate={(cid) => generateChapter(cid)}
            onWriteAll={() => {
              const pending = book.chapters.filter((c) => !c.content).length;
              if (pending === 0) { showToast("所有章節都已生成"); return; }
              if (window.confirm(`還有 ${pending} 章未生成，會依序全部寫完（統整章壓最後），估 ${pending * 5}–${pending * 8} 分鐘。開始？`)) {
                writeAll();
              }
            }}
            onChanged={refetchBook}
            onRegenerate={() => {
              const generated = book.chapters.filter((c) => c.content).length;
              const warn = generated > 0 ? `已生成的 ${generated} 章內容會被清掉，` : "";
              if (window.confirm(`重編目錄會重跑架構師（每次編排都不同），${warn}現有章節安排會整份換新。確定？`)) {
                regenerateOutline();
              }
            }}
            onDelete={() => {
              if (window.confirm(`確定刪除《${book.title || "未命名書"}》？章節內容會一併刪除（來源文章不受影響）`)) {
                deleteBook(book.id);
              }
            }}
            showToast={showToast}
          />
        )}
      </div>

      {/* 選領域 */}
      {pickerOpen && (
        <div className="fixed inset-0 z-[60] flex items-center justify-center" style={{ background: "rgba(0,0,0,0.35)" }} onClick={() => setPickerOpen(false)}>
          <div className="paper rounded-2xl w-full max-w-md max-h-[70vh] flex flex-col" onClick={(e) => e.stopPropagation()}>
            <div className="px-5 py-4 hairline-b">
              <div className="font-medium" style={{ fontSize: 15, color: "var(--ink)" }}>把哪個領域編成書？</div>
              <div className="text-[11.5px] mt-1" style={{ color: "var(--ink-3)" }}>
                AI 會讀完該領域的所有文章，按讀者的學習順序編出章節目錄
              </div>
            </div>
            <div className="flex-1 overflow-y-auto px-3 py-3 flex flex-col gap-1.5">
              {!domains ? (
                <div className="text-[12.5px] py-6 text-center" style={{ color: "var(--ink-4)" }}>載入領域中⋯</div>
              ) : domains.length === 0 ? (
                <div className="text-[12.5px] py-6 text-center leading-relaxed" style={{ color: "var(--ink-3)" }}>
                  還沒有可編書的領域（領域要先命名、且文章數量足夠）
                </div>
              ) : (
                domains.map((d) => {
                  const booked = d.book_count > 0;
                  return (
                    <button
                      key={d.domain_idx}
                      disabled={creating}
                      onClick={() => {
                        if (booked && !window.confirm(
                          `「${d.name}」已經編過《${d.book_title || "未命名書"}》了，還要再編一本新的嗎？（原本那本不受影響）`
                        )) return;
                        createBook(d.domain_idx);
                      }}
                      className="flex items-center gap-2 px-3 py-2.5 rounded-lg text-left hover:bg-black/5"
                      style={{ opacity: booked ? 0.55 : 1 }}
                      title={booked ? `已編過：《${d.book_title || "未命名書"}》` : undefined}
                    >
                      <span className="material-symbols-outlined" style={{ fontSize: 16, color: booked ? "var(--ink-4)" : "var(--accent)" }}>
                        {booked ? "check_circle" : "menu_book"}
                      </span>
                      <span className="flex-1 truncate text-[13px]" style={{ color: "var(--ink)" }}>{d.name}</span>
                      {booked && (
                        <span className="chip shrink-0" style={{ fontSize: 10.5, background: "var(--canvas-dim)", color: "var(--ink-4)" }}>
                          已編過
                        </span>
                      )}
                      <span className="font-mono text-[11px] shrink-0" style={{ color: "var(--ink-4)" }}>{d.article_count} 篇</span>
                    </button>
                  );
                })
              )}
            </div>
          </div>
        </div>
      )}

      {toast && (
        <div
          className="fixed bottom-5 left-1/2 -translate-x-1/2 z-[70] px-4 py-2.5 rounded-xl text-[12.5px]"
          style={{ background: "var(--ink)", color: "var(--paper)", boxShadow: "0 8px 24px -4px rgba(0,0,0,.3)" }}
        >
          {toast}
        </div>
      )}
    </main>
  );
}

function BookDetail({
  book, busy, onGenerate, onWriteAll, onChanged, onRegenerate, onDelete, showToast,
}: {
  book: Book;
  busy: boolean;
  onGenerate: (chapterId: string) => void;
  onWriteAll: () => void;
  onChanged: () => void;
  onRegenerate: () => void;
  onDelete: () => void;
  showToast: (msg: string) => void;
}) {
  const [openChapter, setOpenChapter] = useState<string | null>(null);
  const chapters = useMemo(() => [...book.chapters].sort((a, b) => a.position - b.position), [book.chapters]);

  const move = async (ch: BookChapterItem, dir: -1 | 1) => {
    const idx = chapters.findIndex((c) => c.id === ch.id);
    const j = idx + dir;
    if (j < 0 || j >= chapters.length) return;
    const ids = chapters.map((c) => c.id);
    [ids[idx], ids[j]] = [ids[j], ids[idx]];
    try {
      await api.books.reorderChapters(book.id, ids);
      onChanged();
    } catch (e) {
      showToast(e instanceof Error ? e.message : "排序失敗");
    }
  };

  const renameChapter = async (ch: BookChapterItem) => {
    const title = window.prompt("章名", ch.title ?? "");
    if (title === null) return;
    try {
      await api.books.updateChapter(book.id, ch.id, { title });
      onChanged();
    } catch (e) {
      showToast(e instanceof Error ? e.message : "改章名失敗");
    }
  };

  const removeChapter = async (ch: BookChapterItem) => {
    if (!window.confirm(`刪除「${ch.title || "未命名章"}」？`)) return;
    try {
      await api.books.deleteChapter(book.id, ch.id);
      onChanged();
    } catch (e) {
      showToast(e instanceof Error ? e.message : "刪章失敗");
    }
  };

  const renameBook = async () => {
    const title = window.prompt("書名", book.title ?? "");
    if (title === null || !title.trim()) return;
    try {
      await api.books.update(book.id, { title });
      onChanged();
    } catch (e) {
      showToast(e instanceof Error ? e.message : "改書名失敗");
    }
  };

  const pickTitle = async (t: string) => {
    try {
      await api.books.update(book.id, { title: t });
      onChanged();
    } catch { /* 失敗就維持原書名 */ }
  };

  if (book.status === "outline_generating") {
    return (
      <div className="h-full flex flex-col items-center justify-center gap-3 px-8 text-center">
        <span className="material-symbols-outlined animate-spin" style={{ fontSize: 28, color: "var(--accent)" }}>progress_activity</span>
        <div className="text-[14px]" style={{ color: "var(--ink-2)" }}>
          架構師正在讀「{book.domain_name}」的所有文章、編排目錄⋯
        </div>
        <div className="text-[12px]" style={{ color: "var(--ink-4)" }}>大約 3–6 分鐘，編好會通知，可先去做別的事</div>
      </div>
    );
  }

  if (book.status === "error") {
    return (
      <div className="h-full flex flex-col items-center justify-center gap-3 px-8 text-center">
        <span className="material-symbols-outlined" style={{ fontSize: 28, color: "var(--warn, #b4552d)" }}>error</span>
        <div className="text-[13.5px] leading-relaxed max-w-md" style={{ color: "var(--ink-2)" }}>
          {book.last_error || "目錄生成失敗"}
        </div>
        <button onClick={onDelete} className="btn" style={{ fontSize: 12.5 }}>刪除這本書重來</button>
      </div>
    );
  }

  return (
    <div className="max-w-3xl mx-auto px-8 py-8">
      {/* 書頭 */}
      <div className="flex items-start gap-3">
        <div className="flex-1 min-w-0">
          <h2
            className="font-serif font-semibold cursor-pointer hover:opacity-70"
            style={{ fontSize: 24, color: "var(--ink)" }}
            title="點擊改書名"
            onClick={renameBook}
          >
            {book.title || "（未命名書）"}
          </h2>
          {book.thesis && (
            <div className="mt-1.5 text-[13px] leading-relaxed" style={{ color: "var(--ink-2)" }}>{book.thesis}</div>
          )}
          <div className="mt-1 text-[11.5px]" style={{ color: "var(--ink-4)" }}>
            {book.reader && <>寫給：{book.reader}　·　</>}來源領域：{book.domain_name}
          </div>
        </div>
        <button
          onClick={onWriteAll}
          disabled={busy || book.chapters.every((c) => !!c.content)}
          className="btn btn-ink shrink-0 flex items-center gap-1"
          style={{ fontSize: 12, opacity: busy || book.chapters.every((c) => !!c.content) ? 0.5 : 1 }}
          title="還沒生成的章一次全部依序生成（已生成的跳過、統整章壓最後）"
        >
          <span className="material-symbols-outlined" style={{ fontSize: 14 }}>auto_mode</span>
          全部生成
        </button>
        <button
          onClick={onRegenerate}
          disabled={busy}
          className="btn shrink-0 flex items-center gap-1"
          style={{ fontSize: 12, background: "var(--canvas-dim)", color: "var(--ink-3)", border: "1px solid var(--line-2)", opacity: busy ? 0.5 : 1 }}
          title="重跑架構師、換一份章節編排（已生成的章內容會被清掉）"
        >
          <span className="material-symbols-outlined" style={{ fontSize: 14 }}>casino</span>
          重編目錄
        </button>
        <a
          href={api.books.exportUrl(book.id)}
          className="btn shrink-0 flex items-center gap-1"
          style={{ fontSize: 12, background: "var(--canvas-dim)", color: "var(--ink-3)", border: "1px solid var(--line-2)" }}
          title="整本書匯出成 Markdown（未生成的章會標註）"
        >
          <span className="material-symbols-outlined" style={{ fontSize: 14 }}>download</span>
          匯出
        </a>
        <button
          onClick={onDelete}
          className="btn shrink-0 flex items-center gap-1"
          style={{ fontSize: 12, background: "var(--canvas-dim)", color: "var(--ink-3)", border: "1px solid var(--line-2)" }}
        >
          <span className="material-symbols-outlined" style={{ fontSize: 14 }}>delete</span>
          刪除
        </button>
      </div>

      {/* 書名候選 */}
      {(book.meta?.titles?.length ?? 0) > 1 && (
        <div className="mt-3 flex items-center gap-1.5 flex-wrap">
          <span className="text-[11px]" style={{ color: "var(--ink-4)" }}>書名候選：</span>
          {book.meta!.titles!.map((t) => (
            <button
              key={t}
              onClick={() => pickTitle(t)}
              className="chip hover:opacity-70"
              style={{
                fontSize: 11,
                background: t === book.title ? "var(--accent-soft)" : "var(--canvas-dim)",
                color: t === book.title ? "var(--accent)" : "var(--ink-3)",
              }}
            >
              {t}
            </button>
          ))}
        </div>
      )}

      {/* 章節 */}
      <div className="mt-6 flex flex-col gap-2.5">
        {chapters.map((ch) => {
          const st = CH_STATUS[ch.status] ?? CH_STATUS.pending;
          const opened = openChapter === ch.id;
          const isSynthesis = ch.kind === "synthesis";
          const readyOthers = chapters.filter((c) => c.id !== ch.id && c.content).length;
          const canGen = isSynthesis ? readyOthers >= 2 : ch.article_ids.length > 0;
          return (
            <div key={ch.id} className="rounded-xl overflow-hidden" style={{ border: "1px solid var(--line)", background: "var(--canvas-dim)" }}>
              <div className="flex items-center gap-2 px-3.5 py-3">
                <span className="font-mono text-[11px] shrink-0 w-10" style={{ color: "var(--ink-4)" }}>
                  第 {ch.position} 章
                </span>
                <div className="flex-1 min-w-0">
                  <div
                    className="font-medium text-[13.5px] truncate cursor-pointer hover:opacity-70"
                    style={{ color: "var(--ink)" }}
                    title="點擊改章名"
                    onClick={() => renameChapter(ch)}
                  >
                    {ch.title || "（未命名章）"}
                  </div>
                  {ch.goal && (
                    <div className="text-[11.5px] mt-0.5 truncate" style={{ color: "var(--ink-3)" }}>{ch.goal}</div>
                  )}
                </div>
                <span className="chip shrink-0" style={{ fontSize: 10.5, color: st.color, background: "var(--paper)" }}>
                  {st.label}
                </span>
              </div>

              <div className="flex items-center gap-1 px-3.5 pb-2.5 flex-wrap">
                {/* 配的文章／統整章標記 */}
                {isSynthesis ? (
                  <span className="chip" style={{ fontSize: 10.5, background: "var(--accent-soft)", color: "var(--accent)" }} title="吃其他章的骨架，把全書串成主題地圖；要等至少 2 章寫好">
                    統整章 · 素材是其他章
                  </span>
                ) : (
                  ch.articles.map((a) => (
                    <span key={a.id} className="chip" style={{ fontSize: 10.5, background: "var(--paper)", color: "var(--ink-4)" }} title={a.title}>
                      {a.title.length > 14 ? a.title.slice(0, 14) + "…" : a.title}
                    </span>
                  ))
                )}
                {ch.gap && !isSynthesis && (
                  <span className="chip" style={{ fontSize: 10.5, background: "var(--paper)", color: "var(--warn, #b4552d)" }} title={ch.gap}>
                    ⚠ 素材缺口
                  </span>
                )}
                <div className="flex-1" />
                <button onClick={() => move(ch, -1)} disabled={busy} className="w-6 h-6 rounded hover:bg-black/5" title="上移" style={{ color: "var(--ink-4)" }}>
                  <span className="material-symbols-outlined" style={{ fontSize: 15 }}>arrow_upward</span>
                </button>
                <button onClick={() => move(ch, 1)} disabled={busy} className="w-6 h-6 rounded hover:bg-black/5" title="下移" style={{ color: "var(--ink-4)" }}>
                  <span className="material-symbols-outlined" style={{ fontSize: 15 }}>arrow_downward</span>
                </button>
                <button onClick={() => removeChapter(ch)} disabled={busy} className="w-6 h-6 rounded hover:bg-black/5" title="刪除這章" style={{ color: "var(--ink-4)" }}>
                  <span className="material-symbols-outlined" style={{ fontSize: 15 }}>delete</span>
                </button>
                {ch.content && (
                  <button
                    onClick={() => setOpenChapter(opened ? null : ch.id)}
                    className="btn"
                    style={{ fontSize: 11.5, background: "var(--paper)", color: "var(--ink-3)", border: "1px solid var(--line-2)" }}
                  >
                    {opened ? "收起" : "閱讀"}
                  </button>
                )}
                <button
                  onClick={() => onGenerate(ch.id)}
                  disabled={busy || ch.status === "generating" || !canGen}
                  className="btn btn-ink"
                  style={{ fontSize: 11.5, opacity: busy || !canGen ? 0.5 : 1 }}
                  title={
                    isSynthesis
                      ? (canGen ? "用其他章的骨架寫全書統整" : "要等至少 2 章寫好，統整章才有東西可串")
                      : ch.article_ids.length === 0
                        ? "這章還沒配文章（素材缺口），先在目錄補素材"
                        : ch.content ? "用配的文章重寫這一章" : "把配的文章寫成這一章"
                  }
                >
                  {ch.status === "generating" ? "生成中…" : ch.content ? "重寫" : "生成"}
                </button>
              </div>

              {ch.status === "error" && ch.last_error && (
                <div className="px-3.5 pb-2.5 text-[11.5px]" style={{ color: "var(--warn, #b4552d)" }}>
                  {ch.last_error}
                </div>
              )}

              {opened && ch.content && (
                <div
                  className="px-4 py-3.5 hairline-t text-[13px] leading-relaxed whitespace-pre-wrap font-serif"
                  style={{ color: "var(--ink-2)", background: "var(--paper)", maxHeight: 480, overflow: "auto" }}
                >
                  {ch.content}
                </div>
              )}
            </div>
          );
        })}
      </div>

      {/* 舊書補統整章（新書的目錄會自動附） */}
      {!chapters.some((c) => c.kind === "synthesis") && (
        <button
          onClick={async () => {
            try {
              await api.books.addChapter(book.id, "全書統整：一張主題地圖",
                "把各章串成主線回顧＋貫穿全書的底層概念＋讀者接下來怎麼用", "synthesis");
              onChanged();
            } catch (e) {
              showToast(e instanceof Error ? e.message : "加統整章失敗");
            }
          }}
          className="mt-3 w-full rounded-xl px-3 py-2.5 text-[12.5px] hover:bg-black/5"
          style={{ border: "1px dashed var(--line-2)", color: "var(--ink-3)" }}
          title="在書尾加一章全書統整（吃其他章的骨架，把整本書串成主題地圖）"
        >
          ＋ 加一章「全書統整」
        </button>
      )}

      {/* 沒編進書的文章 */}
      {(book.meta?.unused?.length ?? 0) > 0 && (
        <div className="mt-6">
          <div className="text-[11.5px] mb-1.5" style={{ color: "var(--ink-4)" }}>架構師沒編進書的文章</div>
          {book.meta!.unused!.map((u) => (
            <div key={u.draft_id} className="text-[12px] py-0.5" style={{ color: "var(--ink-3)" }}>
              《{u.title}》—{u.why}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
