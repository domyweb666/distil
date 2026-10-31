"use client";

import { useState, useRef, useEffect, useCallback, Suspense } from "react";
import { useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { api, API_PUBLIC_BASE, type Note, type ChatConversationRecord } from "@/lib/api";
import { formatAgo } from "@/lib/time";
import { chatMarkdownToHtml } from "@/lib/chatMarkdown";
import { NoteDetailModal } from "@/components/notes/NoteDetailModal";
import { Icon } from "@/components/ui/Icon";

// ─── Types ──────────────────────────────────────────────────────────────────

type Role = "user" | "assistant";

interface ChatMessage {
  role: Role;
  content: string;
  referencedNotes?: { id: string; title: string | null }[];
  streaming?: boolean;
  error?: boolean;
}

interface Conversation {
  id: string;
  title: string;
  messages: ChatMessage[];
  updatedAt: string;
}

// ─── 儲存：後端 SQLite（/api/v1/chat/conversations）────────────────────────
//
// 以前存 localStorage：桌面版 WebView2 的 localStorage 跟著 origin（含埠）走，殼層每次
// 啟動隨機埠，對話每次重開都歸零。現在後端存；舊 localStorage 裡還有的對話第一次進頁
// 會搬過去，搬完就把舊 key 刪掉。

const LEGACY_STORE_KEY = "seednote-conversations-v2";

function loadLegacyConversations(): Conversation[] {
  if (typeof window === "undefined") return [];
  try {
    const list: Conversation[] = JSON.parse(localStorage.getItem(LEGACY_STORE_KEY) ?? "[]");
    return Array.isArray(list) ? list.filter((c) => (c.messages?.length ?? 0) > 0) : [];
  } catch { return []; }
}

function fromRecord(r: ChatConversationRecord): Conversation {
  return { id: r.id, title: r.title, messages: r.messages, updatedAt: r.updated_at };
}

function persistConversation(c: Conversation) {
  // 串流中的暫態不落地（後端也會濾掉 streaming）；空殼對話後端視同刪除
  return api.chat.saveConversation(c.id, {
    title: c.title,
    messages: c.messages.filter((m) => !m.streaming),
    updated_at: c.updatedAt,
  });
}

function newConv(): Conversation {
  return { id: crypto.randomUUID(), title: "新對話", messages: [], updatedAt: new Date().toISOString() };
}

// ─── Prompt suggestions ──────────────────────────────────────────────────────

const PROMPTS = [
  "最近我在想哪些重複出現的主題？",
  "哪些筆記互相矛盾，我應該重新審視？",
  "根據我的筆記，有什麼我應該深入研究的？",
  "幫我把最近的筆記整理成一個知識摘要",
];

// ─── Main inner component ────────────────────────────────────────────────────

function ChatPageInner() {
  const searchParams = useSearchParams();
  const initQ = searchParams.get("q") ?? "";

  const [convs, setConvs] = useState<Conversation[]>(() => [newConv()]);
  const [activeId, setActiveId] = useState<string>(() => convs[0]?.id ?? "");
  // 後端歷史還沒回來前不要把空殼對話存回去
  const [loaded, setLoaded] = useState(false);
  // 每段對話上次存成功的樣子（物件參考）：convs 變了只存真的變過的那幾段
  const savedRef = useRef<Map<string, Conversation>>(new Map());
  const [input, setInput] = useState(initQ);
  const [streaming, setStreaming] = useState(false);
  const [previewNote, setPreviewNote] = useState<Note | null>(null);
  const [loadingNoteId, setLoadingNoteId] = useState<string | null>(null);
  const [savingMsgIdx, setSavingMsgIdx] = useState<number | null>(null);
  const [savedMsgIdxs, setSavedMsgIdxs] = useState<Set<number>>(new Set());

  const openNote = useCallback(async (id: string) => {
    if (!id) return;
    setLoadingNoteId(id);
    try {
      const note = await api.notes.get(id);
      setPreviewNote(note);
    } catch { /* silently ignore */ }
    finally { setLoadingNoteId(null); }
  }, []);

  const saveAsNote = useCallback(async (msgIdx: number, content: string) => {
    if (savingMsgIdx !== null) return;
    setSavingMsgIdx(msgIdx);
    try {
      await api.notes.create({ raw_content: content, source_type: "text" });
      setSavedMsgIdxs((prev) => { const s = new Set(prev); s.add(msgIdx); return s; });
    } catch { /* silently ignore */ }
    finally { setSavingMsgIdx(null); }
  }, [savingMsgIdx]);

  const bottomRef = useRef<HTMLDivElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  // 使用者離底部 80 px 內就跟著回答往下捲；自己往上捲了就不搶（審查 #32）
  const stickToBottomRef = useRef(true);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const abortRef = useRef<AbortController | null>(null);
  // Infinity so first render never triggers a scroll (initial load should not auto-scroll)
  const prevMsgCountRef = useRef<number>(Infinity);

  // note stats for indexed count
  const { data: stats } = useQuery({
    queryKey: ["notes-stats"],
    queryFn: () => api.notes.stats(),
    staleTime: 60_000,
    refetchInterval: 60_000,
  });

  // 實際使用的模型（footer 顯示；原本寫死「Sonnet 4.6」與後端不符）
  const { data: aiSettings } = useQuery({
    queryKey: ["settings-model"],
    queryFn: () => api.settings.get(),
    staleTime: 300_000,
  });
  const modelLabel = (() => {
    if (!aiSettings) return "AI";
    if (aiSettings.ai_mode === "api") return aiSettings.api_model || "自訂 API";
    if (aiSettings.ai_mode === "codex_cli") return "Codex";
    const id = aiSettings.chat_model || "";
    if (id.includes("haiku")) return "Claude Haiku 4.5";
    if (id.includes("sonnet")) return "Claude Sonnet 4.6";
    if (id.includes("opus")) return "Claude Opus";
    return id || "Claude";
  })();

  const active = convs.find((c) => c.id === activeId) ?? convs[0];
  const messages = active?.messages ?? [];

  // 進頁：讀後端歷史；舊 localStorage 有東西就搬過去（只搬一次）
  useEffect(() => {
    let cancelled = false;
    (async () => {
      let remote: Conversation[] = [];
      try {
        remote = (await api.chat.listConversations()).map(fromRecord);
      } catch {
        // 後端沒醒：維持單一新對話，之後送出的訊息會在重試時存進去
      }
      const legacy = loadLegacyConversations().filter((c) => !remote.some((r) => r.id === c.id));
      if (legacy.length > 0) {
        await Promise.allSettled(legacy.map(persistConversation));
        try { localStorage.removeItem(LEGACY_STORE_KEY); } catch { /* noop */ }
      }
      if (cancelled) return;
      const all = [...remote, ...legacy].sort((a, b) => b.updatedAt.localeCompare(a.updatedAt)).slice(0, 80);
      for (const c of all) savedRef.current.set(c.id, c);
      if (all.length > 0 && !initQ) {
        setConvs(all);
        setActiveId(all[0].id);
      } else if (all.length > 0) {
        // 帶 ?q= 進來：保留自動建立的新對話在最前面
        setConvs((prev) => [...prev, ...all]);
      }
      setLoaded(true);
    })();
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // 存檔：對話變了（且不在串流中）就把變過的那幾段 PUT 回後端，停 600ms 才送
  useEffect(() => {
    if (!loaded || streaming) return;
    const t = window.setTimeout(() => {
      for (const c of convs) {
        if (c.messages.length === 0 || savedRef.current.get(c.id) === c) continue;
        savedRef.current.set(c.id, c);
        persistConversation(c).catch(() => savedRef.current.delete(c.id));
      }
    }, 600);
    return () => window.clearTimeout(t);
  }, [convs, loaded, streaming]);

  useEffect(() => {
    if (messages.length > prevMsgCountRef.current) {
      bottomRef.current?.scrollIntoView({ behavior: "smooth" });
      stickToBottomRef.current = true;
    } else if (streaming && stickToBottomRef.current && listRef.current) {
      // 串流中每個 delta 都會改 messages：貼著底就跟著捲
      listRef.current.scrollTop = listRef.current.scrollHeight;
    }
    prevMsgCountRef.current = messages.length;
  }, [messages, streaming]);

  // 進頁游標就在輸入框（W2-8 起始焦點）
  useEffect(() => { textareaRef.current?.focus(); }, []);

  const patchActive = useCallback((msgs: ChatMessage[], title?: string) => {
    setConvs((prev) =>
      prev.map((c) =>
        c.id === activeId
          ? { ...c, messages: msgs, updatedAt: new Date().toISOString(), title: title ?? c.title }
          : c
      )
    );
  }, [activeId]);

  const createNew = useCallback(() => {
    const c = newConv();
    setConvs((prev) => [c, ...prev]);
    setActiveId(c.id);
    setInput("");
  }, []);

  const send = useCallback(async (text: string) => {
    const userMsg = text.trim();
    if (!userMsg || streaming) return;
    setInput("");

    const history = messages
      .filter((m) => !m.streaming && !m.error)
      .slice(-10)
      .map(({ role, content }) => ({ role, content }));

    // derive title from first user message
    const isFirstMsg = messages.length === 0;
    const title = isFirstMsg ? userMsg.slice(0, 30) : active?.title ?? "對話";

    const next: ChatMessage[] = [
      ...messages,
      { role: "user", content: userMsg },
      { role: "assistant", content: "", streaming: true },
    ];
    patchActive(next, title);
    setStreaming(true);

    const ctrl = new AbortController();
    abortRef.current = ctrl;

    try {
      const res = await fetch(`${API_PUBLIC_BASE}/api/v1/chat/ask`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: userMsg, history }),
        signal: ctrl.signal,
      });

      if (!res.body) throw new Error("No stream body");
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let aiText = "";
      let refNotes: { id: string; title: string | null }[] = [];
      // 跨 chunk 行緩衝：data: 行可能被網路切在兩個 chunk 之間，直接 split 會讓
      // 前半 JSON.parse 失敗被吞、後半不以 data: 開頭被跳過 → 該段回應靜默缺字（2026-07-11）。
      let buffer = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop() ?? "";  // 最後一段可能是半行，留到下個 chunk
        for (const line of lines) {
          if (!line.startsWith("data: ")) continue;
          const payload = line.slice(6).trim();
          if (!payload) continue;
          try {
            const evt = JSON.parse(payload);
            if (evt.type === "delta") {
              aiText += evt.content ?? "";
              setConvs((prev) =>
                prev.map((c) => {
                  if (c.id !== activeId) return c;
                  const msgs = [...c.messages];
                  msgs[msgs.length - 1] = { role: "assistant", content: aiText, streaming: true };
                  return { ...c, messages: msgs };
                })
              );
            } else if (evt.type === "done") {
              refNotes = (evt.referenced_notes ?? []).map(
                (n: { note_id?: string; id?: string; title?: string | null }) => ({
                  id: n.note_id ?? n.id ?? "",
                  title: n.title ?? null,
                })
              );
            } else if (evt.type === "error") {
              aiText = evt.content ?? "發生錯誤";
              setConvs((prev) =>
                prev.map((c) => {
                  if (c.id !== activeId) return c;
                  const msgs = [...c.messages];
                  msgs[msgs.length - 1] = { role: "assistant", content: aiText, error: true };
                  return { ...c, messages: msgs };
                })
              );
              setStreaming(false);
              return;
            }
          } catch { /* noop */ }
        }
      }

      setConvs((prev) =>
        prev.map((c) => {
          if (c.id !== activeId) return c;
          const msgs = [...c.messages];
          msgs[msgs.length - 1] = {
            role: "assistant",
            content: aiText || "（無回應）",
            referencedNotes: refNotes.length > 0 ? refNotes : undefined,
          };
          return { ...c, messages: msgs, updatedAt: new Date().toISOString() };
        })
      );
    } catch (e) {
      const errText = (e as Error).name === "AbortError" ? "（已停止）" : `連線失敗：${(e as Error).message}`;
      setConvs((prev) =>
        prev.map((c) => {
          if (c.id !== activeId) return c;
          const msgs = [...c.messages];
          msgs[msgs.length - 1] = { role: "assistant", content: errText, error: (e as Error).name !== "AbortError" };
          return { ...c, messages: msgs };
        })
      );
    } finally {
      setStreaming(false);
      abortRef.current = null;
    }
  }, [messages, streaming, activeId, active, patchActive]);

  // auto-submit initQ on mount
  useEffect(() => {
    if (initQ && messages.length === 0) send(initQ);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const indexedCount = stats?.ready ?? stats?.total ?? 0;

  return (
    <>
    {/* 撐滿視窗：以前扣 80 px，768 高的視窗底下空一條、輸入列懸在半空（審查 #33） */}
    <div className="flex" style={{ height: "100vh", background: "var(--canvas)" }}>

      {/* ── Left sidebar ── */}
      <div
        className="shrink-0 flex flex-col hairline-r"
        style={{ width: 220, background: "var(--canvas)" }}
      >
        {/* New conversation button */}
        <div className="px-3 pt-4 pb-3 shrink-0">
          <button
            onClick={createNew}
            className="w-full flex items-center gap-2 px-3 py-2 rounded-xl font-medium text-[13px] transition-colors ui-hover"
            style={{
              backgroundColor: "var(--paper)",
              border: "1px solid var(--line)",
              color: "var(--ink-2)",
            }}
          >
            <Icon name="add" style={{ fontSize: 16, color: "var(--accent)" }} />
            新對話
          </button>
        </div>

        {/* History label */}
        <div className="px-4 pb-1 shrink-0">
          <span className="font-mono text-[10px] uppercase tracking-[0.18em]" style={{ color: "var(--ink-4)" }}>
            歷史
          </span>
        </div>

        {/* Conversation list：空殼對話只顯示目前這個，其餘不列 */}
        <div className="flex-1 overflow-y-auto px-2 pb-4">
          {convs.filter((c) => c.messages.length > 0 || c.id === activeId).map((c) => {
            const isActive = c.id === activeId;
            return (
              <button
                key={c.id}
                onClick={() => setActiveId(c.id)}
                className="row w-full text-left px-3 py-2.5 rounded-xl mb-0.5 group"
                style={{
                  backgroundColor: isActive ? "var(--canvas-dim)" : "transparent",
                  outline: isActive ? "1.5px solid var(--line)" : "none",
                }}
              >
                <div className="flex items-center justify-between gap-2">
                  <span
                    className="text-[13px] font-medium truncate flex-1"
                    style={{ color: isActive ? "var(--ink)" : "var(--ink-2)" }}
                  >
                    {c.title}
                  </span>
                  {isActive && c.messages.length > 0 && (
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        // 刪最後一個對話時要把新對話真的加進 state，否則 activeId 指向從未
                        // 加入的對話，之後送出的訊息全部靜默消失（2026-07-11）。
                        const fresh = newConv();
                        setConvs((prev) => {
                          const rest = prev.filter((x) => x.id !== c.id);
                          return rest.length ? rest : [fresh];
                        });
                        const remaining = convs.filter((x) => x.id !== c.id);
                        setActiveId(remaining[0]?.id ?? fresh.id);
                        savedRef.current.delete(c.id);
                        api.chat.deleteConversation(c.id).catch(() => { /* 後端沒醒：下次列表還會看到，再刪一次 */ });
                      }}
                      aria-label="刪除這段對話" className="ui-hit ui-hover opacity-80 hover:opacity-100 focus-visible:opacity-100"
                      style={{ color: "var(--ink-4)" }}
                    >
                      <Icon name="close" style={{ fontSize: 13 }} />
                    </button>
                  )}
                </div>
                <div className="font-mono text-[10px] mt-0.5 flex items-center gap-1.5" style={{ color: "var(--ink-4)" }}>
                  <span>{formatAgo(c.updatedAt)}</span>
                  {c.messages.length > 0 && (
                    <><span>·</span><span>{Math.ceil(c.messages.length / 2)} 輪</span></>
                  )}
                </div>
              </button>
            );
          })}
        </div>
      </div>

      {/* ── Main panel ── */}
      <div className="flex-1 flex flex-col overflow-hidden" style={{ background: "var(--paper)" }}>

        {/* Top stats bar */}
        <div
          className="shrink-0 px-6 py-2.5 hairline-b flex items-center gap-2"
          style={{ background: "var(--paper)" }}
        >
          <Icon name="hub" filled style={{ fontSize: 14, color: "var(--accent)" }} />
          {/* 問問是滿版對話介面，跟文章頁、書頁一樣用側面板那級的標題，不佔一整列 */}
          <h1 className="panel-title">問問</h1>
          <span className="text-[12.5px]" style={{ color: "var(--ink-3)" }}>
            與你的知識庫對話
          </span>
          {indexedCount > 0 && (
            <>
              <span style={{ color: "var(--line)" }}>·</span>
              <span className="font-mono text-[11px]" style={{ color: "var(--accent)" }}>
                {indexedCount.toLocaleString()} 則已索引
              </span>
            </>
          )}
          <div className="flex-1" />
          <span className="font-mono text-[10.5px]" style={{ color: "var(--ink-4)" }}>問知識庫</span>
        </div>

        {/* Messages area */}
        <div
          ref={listRef}
          className="flex-1 overflow-y-auto px-6 py-5"
          onScroll={(e) => {
            const el = e.currentTarget;
            stickToBottomRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
          }}
        >
          {messages.length === 0 ? (
            /* ── Empty state ── */
            <div className="max-w-[600px] mx-auto pt-10">
              {/* AI greeting */}
              <div className="flex items-start gap-3 mb-8">
                <div
                  className="shrink-0 w-8 h-8 rounded-full flex items-center justify-center"
                  style={{ background: "var(--accent-soft)" }}
                >
                  <Icon name="auto_awesome" filled style={{ fontSize: 16, color: "var(--accent)" }} />
                </div>
                <div
                  className="rounded-2xl rounded-tl-sm px-4 py-3 text-[14px]"
                  style={{ background: "var(--canvas-dim)", color: "var(--ink-2)", lineHeight: 1.75 }}
                >
                  你好，我是你的知識庫助手。你的{" "}
                  <span style={{ color: "var(--accent)", fontWeight: 600 }}>
                    {indexedCount > 0 ? indexedCount.toLocaleString() : ""}
                  </span>{" "}
                  則筆記都在我的索引裡。問我任何問題，我會從裡面找出最相關的幾則來回答。
                </div>
              </div>

              {/* Prompt suggestions */}
              <div
                className="font-mono text-[10.5px] uppercase tracking-[0.18em] mb-3"
                style={{ color: "var(--ink-4)" }}
              >
                試試看—
              </div>
              <div className="grid grid-cols-2 gap-2.5">
                {PROMPTS.map((p) => (
                  <button
                    key={p}
                    onClick={() => { send(p); textareaRef.current?.focus(); }}
                    className="text-left px-4 py-3 rounded-xl text-[13px] transition-colors hover-lift"
                    style={{
                      background: "var(--canvas)",
                      border: "1px solid var(--line)",
                      color: "var(--ink-2)",
                      lineHeight: 1.55,
                    }}
                  >
                    {p}
                  </button>
                ))}
              </div>
            </div>
          ) : (
            /* ── Messages ── */
            <div className="max-w-[600px] mx-auto space-y-5">
              {messages.map((msg, i) => (
                <div key={i} className={msg.role === "user" ? "flex justify-end" : "flex justify-start gap-3"}>
                  {msg.role === "assistant" && (
                    <div
                      className="shrink-0 w-7 h-7 rounded-full flex items-center justify-center mt-0.5"
                      style={{ background: "var(--accent-soft)" }}
                    >
                      <Icon name="auto_awesome" filled style={{ fontSize: 13, color: "var(--accent)" }} />
                    </div>
                  )}
                  <div style={{ maxWidth: "82%" }}>
                    <div
                      className="rounded-2xl px-4 py-3"
                      style={{
                        background: msg.role === "user" ? "var(--ink)" : "var(--canvas-dim)",
                        color: msg.role === "user" ? "var(--paper)" : "var(--ink-2)",
                        fontSize: 14,
                        lineHeight: 1.8,
                        // AI 回答走 markdown 渲染（表格/標題/粗體）；使用者訊息與錯誤訊息維持純文字
                        whiteSpace: msg.role === "assistant" && !msg.error ? "normal" : "pre-wrap",
                        borderRadius: msg.role === "user" ? "16px 16px 4px 16px" : "4px 16px 16px 16px",
                        border: msg.error ? "1px solid oklch(0.55 0.18 25)" : "none",
                      }}
                    >
                      {msg.role === "assistant" && !msg.error ? (
                        <div
                          className="chat-prose"
                          dangerouslySetInnerHTML={{ __html: chatMarkdownToHtml(msg.content) }}
                          onClick={(e) => {
                            const ref = (e.target as HTMLElement).closest(".chat-note-ref");
                            if (!ref) return;
                            const idx = parseInt(ref.getAttribute("data-note-idx") ?? "", 10);
                            const note = msg.referencedNotes?.[idx - 1];
                            if (note?.id) openNote(note.id);
                          }}
                        />
                      ) : (
                        msg.content
                      )}
                      {msg.streaming && (
                        <span
                          className="inline-block w-1.5 h-[1em] ml-0.5 align-middle rounded-sm"
                          style={{ background: "var(--accent)", animation: "live 1s ease-in-out infinite" }}
                        />
                      )}
                    </div>
                    {/* Referenced notes */}
                    {msg.referencedNotes && msg.referencedNotes.length > 0 && (
                      <div className="mt-2 px-1 space-y-0.5">
                        <div className="font-mono text-[9.5px] uppercase tracking-[0.15em] mb-1" style={{ color: "var(--ink-4)" }}>
                          引用筆記
                        </div>
                        {msg.referencedNotes.map((n) => (
                          <button
                            key={n.id}
                            onClick={() => openNote(n.id)}
                            disabled={loadingNoteId === n.id}
                            className="w-full text-left text-[12px] flex items-center gap-1.5 rounded-md px-1.5 py-0.5 transition-colors ui-hover"
                            style={{ color: loadingNoteId === n.id ? "var(--ink-4)" : "var(--accent)" }}
                            title="點擊查看筆記內容"
                          >
                            <Icon name={loadingNoteId === n.id ? "hourglass_empty" : "sticky_note_2"} className="shrink-0" style={{ fontSize: 12 }} />
                            <span className="truncate">{n.title ?? "(無標題)"}</span>
                            <Icon name="open_in_new" className="shrink-0 ml-auto opacity-50" style={{ fontSize: 10 }} />
                          </button>
                        ))}
                      </div>
                    )}

                    {/* Save as note button — only for completed assistant messages */}
                    {msg.role === "assistant" && !msg.streaming && !msg.error && (
                      <div className="mt-2 px-1 flex items-center gap-1">
                        {savedMsgIdxs.has(i) ? (
                          <span className="flex items-center gap-1 font-mono text-[10.5px]" style={{ color: "var(--accent)" }}>
                            <Icon name="check_circle" filled style={{ fontSize: 12 }} />
                            已存入筆記，AI 將自動建立連結
                          </span>
                        ) : (
                          <button
                            onClick={() => saveAsNote(i, msg.content)}
                            disabled={savingMsgIdx === i}
                            className="flex items-center gap-1 font-mono text-[10.5px] px-2 py-0.5 rounded-md transition-colors ui-hover disabled:opacity-50"
                            style={{ color: "var(--ink-4)" }}
                            title="將這則 AI 回答存入知識庫"
                          >
                            <Icon name={savingMsgIdx === i ? "autorenew" : "note_add"} filled style={{ fontSize: 12 }} />
                            {savingMsgIdx === i ? "儲存中⋯" : "存為筆記"}
                          </button>
                        )}
                      </div>
                    )}
                  </div>
                </div>
              ))}
              <div ref={bottomRef} />
            </div>
          )}
        </div>

        {/* ── Input area ── */}
        <div
          className="shrink-0 px-6 py-4 hairline-t"
          style={{ background: "var(--paper)" }}
        >
          <div className="max-w-[600px] mx-auto">
            <div
              className="field flex items-end gap-3 rounded-2xl px-4 py-3"
              style={{
                background: "var(--canvas-dim)",
                border: "1px solid var(--line)",
              }}
            >
              <textarea
                ref={textareaRef}
                value={input}
                onChange={(e) => {
                  setInput(e.target.value);
                  e.target.style.height = "auto";
                  e.target.style.height = Math.min(e.target.scrollHeight, 160) + "px";
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    send(input);
                  }
                }}
                placeholder="問關於你的知識庫的任何問題⋯"
                rows={1}
                className="flex-1 bg-transparent resize-none"
                style={{ fontSize: 14, lineHeight: 1.65, maxHeight: 160, color: "var(--ink)" }}
              />
              {streaming ? (
                <button
                  onClick={() => abortRef.current?.abort()}
                  className="shrink-0 w-8 h-8 rounded-full flex items-center justify-center"
                  style={{ background: "var(--ink)", color: "var(--paper)" }}
                >
                  <Icon name="stop" filled style={{ fontSize: 15 }} />
                </button>
              ) : (
                <button
                  disabled={!input.trim()}
                  onClick={() => { send(input); textareaRef.current?.focus(); }}
                  className="shrink-0 w-8 h-8 rounded-full flex items-center justify-center transition-colors"
                  style={{
                    background: input.trim() ? "var(--ink)" : "var(--canvas)",
                    color: input.trim() ? "var(--paper)" : "var(--ink-4)",
                    border: input.trim() ? "none" : "1px solid var(--line)",
                  }}
                >
                  <Icon name="arrow_upward" style={{ fontSize: 16 }} />
                </button>
              )}
            </div>

            {/* Footer */}
            {/* 索引數上方狀態列已有，這裡不重複；快捷鍵照實寫（Enter 送出，不是 Ctrl+Enter），字樣規則見 lib/kbd.ts */}
            <div className="flex items-center justify-center gap-1.5 mt-2 font-mono text-[10.5px]" style={{ color: "var(--ink-4)" }}>
              <span>Enter 送出 · Shift+Enter 換行</span>
              <span style={{ color: "var(--line)" }}>·</span>
              <span>{modelLabel}</span>
            </div>
          </div>
        </div>
      </div>
    </div>

    {/* Note preview modal */}
    {previewNote && (
      <NoteDetailModal
        note={previewNote}
        onClose={() => setPreviewNote(null)}
      />
    )}
    </>
  );
}

export default function ChatPage() {
  return (
    <Suspense fallback={null}>
      <ChatPageInner />
    </Suspense>
  );
}
