"use client";

import { useState } from "react";
import Link from "next/link";
import { NoteDetailModal } from "@/components/notes/NoteDetailModal";
import type { Note } from "@/lib/api";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { getISOWeek, ZH_WEEKDAYS } from "@/lib/time";
import { Capture } from "@/components/home/Capture";
import { SetupBanner } from "@/components/home/SetupBanner";
import { QueueStrip } from "@/components/home/QueueStrip";
import { AIInsightStrip } from "@/components/home/AIInsightStrip";
import { NoteCard } from "@/components/notes/NoteCard";
import { ArticleReadyBanner } from "@/components/home/ArticleReadyBanner";
import { ToastStack } from "@/components/ui/ToastStack";
import { useNotifications } from "@/lib/hooks/useNotifications";

function useMeta() {
  const now = new Date();
  const year = now.getFullYear();
  const week = getISOWeek(now);
  const weekday = ZH_WEEKDAYS[now.getDay()];
  return `${year} · W${String(week).padStart(2, "0")} · 週${weekday}`;
}

export default function HomePage() {
  const meta = useMeta();
  const { toasts, articleReadyDraft, dismissArticleReady, dismissToast } = useNotifications();
  const [openNote, setOpenNote] = useState<Note | null>(null);
  const [localToasts, setLocalToasts] = useState<{ id: string; type: string; message: string; payload: Record<string, unknown> }[]>([]);

  const pushLocalToast = (msg: string, ok: boolean = true) => {
    const id = Math.random().toString(36).slice(2);
    const type = ok ? "processing_complete" : "error";
    setLocalToasts((prev) => [...prev.slice(-3), { id, type, message: msg, payload: {} }]);
    setTimeout(() => setLocalToasts((prev) => prev.filter((t) => t.id !== id)), 4000);
  };

  const dismissLocalToast = (id: string) => setLocalToasts((prev) => prev.filter((t) => t.id !== id));

  const { data: stats } = useQuery({
    queryKey: ["notes-stats"],
    queryFn: api.notes.stats,
    staleTime: 30_000,
  });

  const { data: notesData } = useQuery({
    queryKey: ["notes", { size: 6 }],
    queryFn: () => api.notes.list({ size: 6, include_tags: true }),
    staleTime: 30_000,
  });

  const notes = notesData?.items ?? [];
  const total = stats?.total ?? notesData?.total ?? 0;

  return (
    <div className="px-10 py-10">
      {/* ── Top meta bar ── */}
      <div className="flex items-center justify-between mb-12">
        <div className="flex items-baseline gap-3">
          <span
            className="font-mono text-[11px] uppercase tracking-[0.18em]"
            style={{ color: "var(--ink-3)" }}
          >
            {meta}
          </span>
          <span
            className="w-1 h-1 rounded-full"
            style={{ background: "var(--ink-4)" }}
          />
          <span className="font-mono text-[11px]" style={{ color: "var(--ink-4)" }}>
            知識庫 · {total} 篇
          </span>
        </div>
        <div className="flex items-center gap-2">
          <Link href="/chat" className="btn btn-ghost">
            <span className="material-symbols-outlined" style={{ fontSize: 18 }}>chat</span>
            問 AI
          </Link>
        </div>
      </div>

      {/* ── Hero ── */}
      <section className="max-w-3xl mx-auto text-center mb-12">
        <h1
          className="font-serif font-normal tracking-tight"
          style={{ fontSize: 54, lineHeight: 1.08, letterSpacing: "-0.02em" }}
        >
          你今天在想什麼？
        </h1>
        <p
          className="font-serif italic mt-4"
          style={{ fontSize: 17, color: "var(--ink-3)" }}
        >
          記下來。剩下的交給 AI。
        </p>
      </section>

      {/* ── Capture ── */}
      <section className="max-w-3xl mx-auto mb-10">
        <SetupBanner />
        <Capture onToast={pushLocalToast} />
      </section>

      {/* ── Queue strip ── */}
      <section className="max-w-3xl mx-auto mb-20">
        <QueueStrip />
      </section>

      {/* ── 01 最近筆記 ── */}
      <section className="mb-20">
        <div className="rule-h mb-8">
          <span
            className="font-mono text-[11px] uppercase tracking-[0.2em]"
            style={{ color: "var(--ink-3)" }}
          >
            01
          </span>
          <h2 className="font-serif font-medium" style={{ fontSize: 22 }}>
            最近筆記
          </h2>
          <div className="line" />
          <Link
            href="/notes"
            className="text-[12px]"
            style={{ color: "var(--ink-3)", textDecoration: "none" }}
          >
            查看全部 →
          </Link>
        </div>

        {notes.length === 0 ? (
          <div
            className="paper pad-density flex flex-col items-center justify-center text-center py-16"
          >
            <span
              className="material-symbols-outlined mb-4"
              style={{ fontSize: 36, color: "var(--ink-4)" }}
            >
              edit_note
            </span>
            <p className="font-serif italic text-[15px]" style={{ color: "var(--ink-3)" }}>
              還沒有筆記。把第一個想法種下來吧。
            </p>
          </div>
        ) : (
          <div className="grid grid-cols-3 gap-5">
            {notes.map((n) => (
              <NoteCard key={n.id} note={n} onOpen={(note) => setOpenNote(note)} />
            ))}
          </div>
        )}
      </section>

      {/* ── 02 AI 為你找到的 ── */}
      <AIInsightStrip />

      {/* ── Footer ── */}
      <footer
        className="pt-10 hairline-t flex items-center justify-between font-mono text-[11px]"
        style={{ color: "var(--ink-4)" }}
      >
        <span>SEEDNOTE · LOCAL · PGVECTOR</span>
        <span>CLAUDE SONNET 4.6 · OPENAI EMBED-3</span>
      </footer>

      {/* Global notifications */}
      <ToastStack toasts={[...toasts, ...localToasts]} onDismiss={(id) => { dismissToast(id); dismissLocalToast(id); }} />
      {articleReadyDraft && (
        <ArticleReadyBanner draft={articleReadyDraft} onDismiss={dismissArticleReady} />
      )}

      {openNote && (
        <NoteDetailModal
          note={openNote}
          onClose={() => setOpenNote(null)}
          onOpenRelated={async (id) => {
            try { setOpenNote(await api.notes.get(id)); } catch { /* swallow */ }
          }}
          onNotePatched={(n) => setOpenNote(n)}
        />
      )}
    </div>
  );
}
