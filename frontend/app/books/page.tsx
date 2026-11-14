"use client";

/**
 * 書：把一個領域的子題文章編成一本書。
 * 流程：選領域 → 架構師在背景編目錄（SSE 通知）→ 使用者調目錄（改章名/排序/砍章）
 * → 逐章生成 → 匯出 markdown。
 * 生成類動作全部入列即回；頁面靠 SSE 失效重抓 + 生成中每 15 秒輪詢兜底。
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import { toast } from "@/lib/toast";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type Book, type BookChapterItem } from "@/lib/api";
import { formatAgo } from "@/lib/time";
import { Icon } from "@/components/ui/Icon";
import { Dialog } from "@/components/ui/Dialog";
import { InlineEdit } from "@/components/ui/InlineEdit";
import { ask } from "@/lib/confirm";
import { deferDelete } from "@/lib/deferredDelete";

const STATUS_LABEL: Record<string, string> = {
  outline_generating: "編目錄中⋯",
  ready: "可編輯",
  error: "失敗",
};

const CH_STATUS: Record<string, { label: string; color: string }> = {
  pending: { label: "未生成", color: "var(--ap-text-3)" },
  generating: { label: "生成中⋯", color: "var(--ap-accent-text)" },
  ready: { label: "已完成", color: "var(--ap-success)" },
  error: { label: "失敗", color: "var(--ap-warning)" },
};

export default function BooksPage() {
  const qc = useQueryClient();
  const [activeId, setActiveId] = useState<string | null>(null);
  const [pickerOpen, setPickerOpen] = useState(false);
  // 按了刪除、還在 6 秒復原窗口裡的書：先從清單藏起來
  const [hiddenBookIds, setHiddenBookIds] = useState<Set<string>>(new Set());

  const showToast = useCallback((msg: string) => {
    // 書的訊息多半是「開始生成，幾分鐘後通知」這種要讀的，給 5 秒
    toast(msg, { tone: /失敗|錯誤/.test(msg) ? "error" : "info", duration: 5000 });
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

  // 延後刪＋復原（審查 #30）：以前是 window.confirm 確定就直接刪
  const requestDeleteBook = (b: Book) => {
    deferDelete({
      message: `已刪除《${b.title || "未命名書"}》`,
      hide: () => {
        setHiddenBookIds((h) => new Set([...Array.from(h), b.id]));
        setActiveId((cur) => (cur === b.id ? null : cur));
      },
      restore: () => {
        setHiddenBookIds((h) => { const n = new Set(h); n.delete(b.id); return n; });
        setActiveId(b.id);
      },
      commit: () => api.books.delete(b.id).then(() => qc.invalidateQueries({ queryKey: ["books"] })),
    });
  };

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
          <h1 className="panel-title">書</h1>
          <button
            onClick={() => setPickerOpen(true)}
            className="btn btn-ink flex items-center gap-1" >
            <Icon name="add" style={{ fontSize: 14 }} />
            新書
          </button>
        </div>

        {(books ?? []).filter((b) => !hiddenBookIds.has(b.id)).length === 0 && (
          <div className="px-2 py-8 text-sm leading-relaxed" style={{ color: "var(--ap-text-2)" }}>
            還沒有書。按「新書」選一個領域，AI 會把該領域的文章編排成一本書的目錄，
            你調整後再逐章生成。
          </div>
        )}

        <div className="flex flex-col gap-2">
          {(books ?? []).filter((b) => !hiddenBookIds.has(b.id)).map((b) => (
            <button
              key={b.id}
              onClick={() => setActiveId(b.id)}
              className="row text-left rounded-xl px-3 py-2.5"
              style={{
                border: `1px solid ${activeId === b.id ? "var(--ap-accent)" : "var(--ap-border)"}`,
                backgroundColor: "var(--ap-fill)",
              }}
            >
              <div className="font-medium text-sm truncate" style={{ color: "var(--ap-text)" }}>
                {b.title || "（未命名書）"}
              </div>
              <div className="flex items-center gap-2 mt-1 text-xs" style={{ color: "var(--ap-text-3)" }}>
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
        {!book || hiddenBookIds.has(book.id) ? (
          <div className="h-full flex items-center justify-center text-sm" style={{ color: "var(--ap-text-3)" }}>
            選一本書，或按「新書」開始
          </div>
        ) : (
          <BookDetail
            book={book}
            busy={busy}
            onGenerate={(cid) => generateChapter(cid)}
            onWriteAll={async () => {
              const pending = book.chapters.filter((c) => !c.content).length;
              if (pending === 0) { showToast("所有章節都已生成"); return; }
              if (await ask({
                title: `把剩下 ${pending} 章全部寫完？`,
                body: `一章一章依序寫，統整章壓最後，估 ${pending * 5}–${pending * 8} 分鐘。每章寫好都會通知，可以先去做別的事。`,
                confirmLabel: "開始寫",
              })) {
                writeAll();
              }
            }}
            onChanged={refetchBook}
            onRegenerate={async () => {
              const generated = book.chapters.filter((c) => c.content).length;
              if (await ask({
                title: "重編目錄？",
                body: (generated > 0 ? `已經寫好的 ${generated} 章會被清掉。` : "") + "架構師會重新排一份章節，每次排的都不一樣。",
                confirmLabel: "重編",
                danger: generated > 0,
              })) {
                regenerateOutline();
              }
            }}
            onDelete={() => requestDeleteBook(book)}
            showToast={showToast}
          />
        )}
      </div>

      {/* 選領域 */}
      {pickerOpen && (
        <Dialog onClose={() => setPickerOpen(false)} label="把哪個領域編成書" className="paper rounded-2xl w-full max-w-md max-h-[70vh] flex flex-col">
            <div className="px-5 py-4 hairline-b">
              <div className="font-medium" style={{ fontSize: "var(--fs-body)", color: "var(--ap-text)" }}>把哪個領域編成書？</div>
              <div className="text-xs mt-1" style={{ color: "var(--ap-text-2)" }}>
                AI 會讀完該領域的所有文章，按讀者的學習順序編出章節目錄
              </div>
            </div>
            <div className="flex-1 overflow-y-auto px-3 py-3 flex flex-col gap-1.5">
              {!domains ? (
                <div className="text-sm py-6 text-center" style={{ color: "var(--ap-text-3)" }}>載入領域中⋯</div>
              ) : domains.length === 0 ? (
                <div className="text-sm py-6 text-center leading-relaxed" style={{ color: "var(--ap-text-2)" }}>
                  還沒有能編成書的領域。某個領域長出夠多文章，就會出現在這裡。
                </div>
              ) : (
                domains.map((d) => {
                  const booked = d.book_count > 0;
                  return (
                    <button
                      key={d.domain_idx}
                      disabled={creating}
                      onClick={async () => {
                        if (booked && !(await ask({
                          title: `「${d.name}」已經編過一本了`,
                          body: `已經有《${d.book_title || "未命名書"}》。再編一本新的，原本那本不受影響。`,
                          confirmLabel: "再編一本",
                        }))) return;
                        createBook(d.domain_idx);
                      }}
                      className="flex items-center gap-2 px-3 py-2.5 rounded-lg text-left ui-hover"
                      style={{ opacity: booked ? 0.55 : 1 }}
                      title={booked ? `已編過：《${d.book_title || "未命名書"}》` : undefined}
                    >
                      <Icon name={booked ? "check_circle" : "menu_book"} style={{ fontSize: 16, color: booked ? "var(--ap-text-3)" : "var(--ap-accent-text)" }} />
                      <span className="flex-1 truncate text-sm" style={{ color: "var(--ap-text)" }}>{d.name}</span>
                      {booked && (
                        <span className="chip shrink-0" style={{ fontSize: "var(--fs-caption)", background: "var(--ap-fill)", color: "var(--ap-text-3)" }}>
                          已編過
                        </span>
                      )}
                      <span className="tabular-nums text-xs shrink-0" style={{ color: "var(--ap-text-3)" }}>{d.article_count} 篇</span>
                    </button>
                  );
                })
              )}
            </div>
        </Dialog>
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
  const [hiddenChapterIds, setHiddenChapterIds] = useState<Set<string>>(new Set());
  const chapters = useMemo(
    () => [...book.chapters].filter((c) => !hiddenChapterIds.has(c.id)).sort((a, b) => a.position - b.position),
    [book.chapters, hiddenChapterIds],
  );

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

  const renameChapter = async (ch: BookChapterItem, title: string) => {
    try {
      await api.books.updateChapter(book.id, ch.id, { title });
      onChanged();
    } catch (e) {
      showToast(e instanceof Error ? e.message : "改章名失敗");
    }
  };

  const removeChapter = (ch: BookChapterItem) => {
    deferDelete({
      message: `已刪除「${ch.title || "未命名章"}」`,
      hide: () => setHiddenChapterIds((h) => new Set([...Array.from(h), ch.id])),
      restore: () => setHiddenChapterIds((h) => { const n = new Set(h); n.delete(ch.id); return n; }),
      commit: () => api.books.deleteChapter(book.id, ch.id).then(onChanged),
    });
  };

  const renameBook = async (title: string) => {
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
        <Icon name="progress_activity" className="animate-spin" style={{ fontSize: 28, color: "var(--ap-accent-text)" }} />
        <div className="text-base" style={{ color: "var(--ap-text-body)" }}>
          架構師正在讀「{book.domain_name}」的所有文章、編排目錄⋯
        </div>
        <div className="text-sm" style={{ color: "var(--ap-text-3)" }}>大約 3–6 分鐘，編好會通知，可先去做別的事</div>
      </div>
    );
  }

  if (book.status === "error") {
    return (
      <div className="h-full flex flex-col items-center justify-center gap-3 px-8 text-center">
        <Icon name="error" style={{ fontSize: 28, color: "var(--ap-warning)" }} />
        <div className="text-sm leading-relaxed max-w-md" style={{ color: "var(--ap-text-body)" }}>
          {book.last_error || "目錄生成失敗"}
        </div>
        <button onClick={onDelete} className="btn btn-soft" >刪除這本書重來</button>
      </div>
    );
  }

  return (
    <div className="max-w-3xl mx-auto px-8 py-8">
      {/* 書頭：窄視窗時按鈕列換到下一行，標題不被擠成一條 */}
      <div className="flex flex-wrap items-start gap-3">
        <div className="flex-1 min-w-[240px]">
          <h2 className="font-semibold m-0" style={{ fontSize: "var(--fs-title)", color: "var(--ap-text)" }}>
            <InlineEdit value={book.title ?? ""} placeholder="（未命名書）" label="書名" onSave={renameBook} />
          </h2>
          {book.thesis && (
            <div className="mt-1.5 text-sm leading-relaxed" style={{ color: "var(--ap-text-body)" }}>{book.thesis}</div>
          )}
          <div className="mt-1 text-xs" style={{ color: "var(--ap-text-3)" }}>
            {book.reader && <>寫給：{book.reader}　·　</>}來源領域：{book.domain_name}
          </div>
        </div>
        <button
          onClick={onWriteAll}
          disabled={busy || book.chapters.every((c) => !!c.content)}
          className="btn btn-ink shrink-0 flex items-center gap-1"
          style={{ opacity: busy || book.chapters.every((c) => !!c.content) ? 0.5 : 1 }}
          title="還沒生成的章一次全部依序生成（已生成的跳過、統整章壓最後）"
        >
          <Icon name="auto_mode" style={{ fontSize: 14 }} />
          全部生成
        </button>
        <button
          onClick={onRegenerate}
          disabled={busy}
          className="btn btn-soft shrink-0"
          style={{ opacity: busy ? 0.5 : 1 }}
          title="重跑架構師、換一份章節編排（已生成的章內容會被清掉）"
        >
          <Icon name="casino" style={{ fontSize: 14 }} />
          重編目錄
        </button>
        <a
          href={api.books.exportUrl(book.id)}
          className="btn shrink-0 flex items-center gap-1"
          style={{ fontSize: "var(--fs-small)", background: "var(--ap-fill)", color: "var(--ap-text-2)", border: "1px solid var(--ap-sep-soft)" }}
          title="整本書匯出成 Markdown（未生成的章會標註）"
        >
          <Icon name="download" style={{ fontSize: 14 }} />
          匯出
        </a>
        <button
          onClick={onDelete}
          className="btn btn-soft is-danger shrink-0" >
          <Icon name="delete" style={{ fontSize: 14 }} />
          刪除
        </button>
      </div>

      {/* 書名候選 */}
      {(book.meta?.titles?.length ?? 0) > 1 && (
        <div className="mt-3 flex items-center gap-1.5 flex-wrap">
          <span className="text-xs" style={{ color: "var(--ap-text-3)" }}>書名候選：</span>
          {book.meta!.titles!.map((t) => (
            <button
              key={t}
              onClick={() => pickTitle(t)}
              className="chip hover:opacity-70"
              style={{
                fontSize: "var(--fs-caption)",
                background: t === book.title ? "var(--ap-accent-bg)" : "var(--ap-fill)",
                color: t === book.title ? "var(--ap-accent-text)" : "var(--ap-text-2)",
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
            <div key={ch.id} className="rounded-xl overflow-hidden" style={{ border: "1px solid var(--ap-border)", background: "var(--ap-fill)" }}>
              <div className="flex items-center gap-2 px-3.5 py-3">
                <span className="tabular-nums text-xs shrink-0 w-10" style={{ color: "var(--ap-text-3)" }}>
                  第 {ch.position} 章
                </span>
                <div className="flex-1 min-w-0">
                  <InlineEdit
                    value={ch.title ?? ""}
                    placeholder="（未命名章）"
                    label="章名"
                    onSave={(t) => renameChapter(ch, t)}
                    className="font-medium text-sm block"
                    style={{ color: "var(--ap-text)" }}
                  />
                  {ch.goal && (
                    <div className="text-xs mt-0.5 truncate" style={{ color: "var(--ap-text-2)" }}>{ch.goal}</div>
                  )}
                </div>
                <span className="chip shrink-0" style={{ fontSize: "var(--fs-caption)", color: st.color, background: "var(--ap-surface)" }}>
                  {st.label}
                </span>
              </div>

              <div className="flex items-center gap-1 px-3.5 pb-2.5 flex-wrap">
                {/* 配的文章／統整章標記 */}
                {isSynthesis ? (
                  <span className="chip" style={{ fontSize: "var(--fs-caption)", background: "var(--ap-accent-bg)", color: "var(--ap-accent-text)" }} title="吃其他章的骨架，把全書串成主題地圖；要等至少 2 章寫好">
                    統整章 · 素材是其他章
                  </span>
                ) : (
                  ch.articles.map((a) => (
                    <span key={a.id} className="chip" style={{ fontSize: "var(--fs-caption)", background: "var(--ap-surface)", color: "var(--ap-text-3)" }} title={a.title}>
                      {a.title.length > 14 ? a.title.slice(0, 14) + "⋯" : a.title}
                    </span>
                  ))
                )}
                {ch.gap && !isSynthesis && (
                  <span className="chip" style={{ fontSize: "var(--fs-caption)", background: "var(--ap-surface)", color: "var(--ap-warning)" }} title={ch.gap}>
                    ⚠ 素材缺口
                  </span>
                )}
                <div className="flex-1" />
                <button onClick={() => move(ch, -1)} disabled={busy} className="btn-icon btn-icon-sm" title="上移" >
                  <Icon name="arrow_upward" style={{ fontSize: 15 }} />
                </button>
                <button onClick={() => move(ch, 1)} disabled={busy} className="btn-icon btn-icon-sm" title="下移" >
                  <Icon name="arrow_downward" style={{ fontSize: 15 }} />
                </button>
                <button onClick={() => removeChapter(ch)} disabled={busy} className="btn-icon btn-icon-sm" title="刪除這章" >
                  <Icon name="delete" style={{ fontSize: 15 }} />
                </button>
                {ch.content && (
                  <button
                    onClick={() => setOpenChapter(opened ? null : ch.id)}
                    className="btn btn-soft btn-sm" >
                    {opened ? "收起" : "閱讀"}
                  </button>
                )}
                <button
                  onClick={() => onGenerate(ch.id)}
                  disabled={busy || ch.status === "generating" || !canGen}
                  className="btn btn-ink"
                  style={{ opacity: busy || !canGen ? 0.5 : 1 }}
                  title={
                    isSynthesis
                      ? (canGen ? "用其他章的骨架寫全書統整" : "要等至少 2 章寫好，統整章才有東西可串")
                      : ch.article_ids.length === 0
                        ? "這章還沒配文章（素材缺口），先在目錄補素材"
                        : ch.content ? "用配的文章重新生成這一章（原本的內容會被換掉）" : "把配的文章寫成這一章"
                  }
                >
                  {ch.status === "generating" ? "生成中⋯" : ch.content ? "重新生成" : "生成"}
                </button>
              </div>

              {ch.status === "error" && ch.last_error && (
                <div className="px-3.5 pb-2.5 text-xs" style={{ color: "var(--ap-warning)" }}>
                  {ch.last_error}
                </div>
              )}

              {opened && ch.content && (
                <div
                  className="px-4 py-3.5 hairline-t text-sm leading-relaxed whitespace-pre-wrap "
                  style={{ color: "var(--ap-text-body)", background: "var(--ap-surface)", maxHeight: 480, overflow: "auto" }}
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
          className="btn btn-dashed w-full mt-3 justify-center" title="在書尾加一章全書統整（吃其他章的骨架，把整本書串成主題地圖）"
        >
          ＋ 加一章「全書統整」
        </button>
      )}

      {/* 沒編進書的文章 */}
      {(book.meta?.unused?.length ?? 0) > 0 && (
        <div className="mt-6">
          <div className="text-xs mb-1.5" style={{ color: "var(--ap-text-3)" }}>架構師沒編進書的文章</div>
          {book.meta!.unused!.map((u) => (
            <div key={u.draft_id} className="text-sm py-0.5" style={{ color: "var(--ap-text-2)" }}>
              《{u.title}》—{u.why}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
