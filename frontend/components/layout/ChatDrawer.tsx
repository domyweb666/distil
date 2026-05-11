"use client";

import { useState, useRef, useEffect } from "react";
import { useRouter } from "next/navigation";
import { API_PUBLIC_BASE } from "@/lib/api";

const PROMPTS = [
  "幫我整理「向量檢索」叢集的重點",
  "我在 LLM 工程還有哪些盲點？",
  "比較我筆記中對 RAG 的不同觀點",
  "找出最近七天筆記的共通主題",
];

const RECENT_CHATS = [
  "向量檢索叢集的重點",
  "LLM 工程的盲點清單",
  "RAG 與 fine-tune 的取捨",
];

interface ChatDrawerProps {
  open: boolean;
  onClose: () => void;
}

export function ChatDrawer({ open, onClose }: ChatDrawerProps) {
  const [q, setQ] = useState("");
  const router = useRouter();
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (open) setTimeout(() => inputRef.current?.focus(), 100);
  }, [open]);

  const goChat = (prompt?: string) => {
    onClose();
    if (prompt) {
      router.push(`/chat?q=${encodeURIComponent(prompt)}`);
    } else {
      router.push("/chat");
    }
  };

  if (!open) return null;

  return (
    <>
      {/* Backdrop */}
      <div
        onClick={onClose}
        className="fixed inset-0"
        style={{ background: "rgba(0,0,0,0.28)", zIndex: 44 }}
      />
      {/* Drawer */}
      <aside
        className="fixed top-0 right-0 h-screen overflow-y-auto flex flex-col"
        style={{
          width: 400,
          background: "var(--paper)",
          borderLeft: "1px solid var(--line)",
          zIndex: 45,
          boxShadow: "-24px 0 60px -20px rgba(0,0,0,.25)",
        }}
      >
        {/* Header */}
        <div className="px-5 py-4 hairline-b flex items-center justify-between">
          <div className="flex items-center gap-2">
            <span
              className="w-6 h-6 rounded-md flex items-center justify-center"
              style={{ background: "var(--accent-soft)" }}
            >
              <span className="material-symbols-outlined msf" style={{ fontSize: 14, color: "var(--accent)" }}>
                auto_awesome
              </span>
            </span>
            <span className="font-serif" style={{ fontSize: 16 }}>問你的知識庫</span>
          </div>
          <button
            onClick={onClose}
            className="w-7 h-7 rounded-lg hover:bg-black/5 flex items-center justify-center"
            aria-label="關閉"
          >
            <span className="material-symbols-outlined" style={{ fontSize: 18 }}>close</span>
          </button>
        </div>

        {/* Body */}
        <div className="px-5 py-4 flex-1 overflow-y-auto">
          <div
            className="font-mono text-[10px] uppercase tracking-[0.2em] mb-2"
            style={{ color: "var(--ink-3)" }}
          >
            建議提問
          </div>
          <div className="space-y-1.5 mb-6">
            {PROMPTS.map((p) => (
              <button
                key={p}
                onClick={() => goChat(p)}
                className="w-full text-left p-3 rounded-lg text-[13px] hover-lift paper"
              >
                <span className="font-serif italic" style={{ color: "var(--ink-2)" }}>{p}</span>
              </button>
            ))}
          </div>

          <div
            className="font-mono text-[10px] uppercase tracking-[0.2em] mb-2"
            style={{ color: "var(--ink-3)" }}
          >
            最近對話
          </div>
          <div className="space-y-1">
            {RECENT_CHATS.map((t) => (
              <button
                key={t}
                onClick={() => goChat()}
                className="w-full text-left px-3 py-2 rounded-lg hover:bg-black/5 text-[12.5px] truncate flex items-center gap-2"
                style={{ color: "var(--ink-2)" }}
              >
                <span className="material-symbols-outlined" style={{ fontSize: 14, color: "var(--ink-4)" }}>
                  chat_bubble
                </span>
                {t}
              </button>
            ))}
          </div>
        </div>

        {/* Input footer */}
        <div className="px-5 py-4 hairline-t" style={{ background: "var(--paper)" }}>
          <div className="paper flex items-center gap-2 px-3 py-2.5 mb-2">
            <input
              ref={inputRef}
              value={q}
              onChange={(e) => setQ(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && q.trim()) goChat(q.trim());
              }}
              placeholder="詢問關於你的筆記⋯"
              className="flex-1 bg-transparent outline-none text-[13px]"
            />
            <button
              onClick={() => q.trim() && goChat(q.trim())}
              className="w-7 h-7 rounded-md flex items-center justify-center"
              style={{
                background: q ? "var(--ink)" : "transparent",
                color: q ? "var(--paper)" : "var(--ink-3)",
              }}
              aria-label="送出"
            >
              <span className="material-symbols-outlined" style={{ fontSize: 16 }}>send</span>
            </button>
          </div>
          <div className="text-center text-[11px]" style={{ color: "var(--ink-4)" }}>
            AI 根據筆記庫回答，內容僅供參考
          </div>
        </div>
      </aside>
    </>
  );
}
