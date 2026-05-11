"use client";

import { useRouter } from "next/navigation";
import type { ArticleReadyDraft } from "@/lib/hooks/useNotifications";

interface Props {
  draft: ArticleReadyDraft;
  onDismiss: () => void;
}

export function ArticleReadyBanner({ draft, onDismiss }: Props) {
  const router = useRouter();
  return (
    <div
      className="fixed bottom-6 left-1/2 -translate-x-1/2 w-full max-w-lg px-4"
      style={{ zIndex: 55 }}
    >
      <div
        className="paper flex items-start gap-3 px-4 py-4"
        style={{
          background: "var(--ink)",
          color: "var(--paper)",
          border: "none",
          boxShadow: "0 24px 48px -12px rgba(0,0,0,.40)",
        }}
      >
        <div
          className="shrink-0 w-9 h-9 rounded-lg flex items-center justify-center"
          style={{ background: "var(--accent)" }}
        >
          <span className="material-symbols-outlined msf" style={{ fontSize: 18, color: "var(--paper)" }}>
            auto_awesome
          </span>
        </div>
        <div className="flex-1 min-w-0">
          <p className="font-serif text-[14px] font-medium">草稿已就緒</p>
          <p className="text-[12.5px] truncate mt-0.5" style={{ opacity: 0.72 }}>
            {draft.title}
          </p>
          <button
            onClick={() => { router.push(`/drafts/${draft.draft_id}`); onDismiss(); }}
            className="flex items-center gap-1 mt-2 text-[13px]"
            style={{ color: "var(--accent)" }}
          >
            開啟草稿
            <span className="material-symbols-outlined" style={{ fontSize: 14 }}>arrow_forward</span>
          </button>
        </div>
        <button
          onClick={onDismiss}
          className="shrink-0 opacity-40 hover:opacity-100"
          aria-label="關閉"
        >
          <span className="material-symbols-outlined" style={{ fontSize: 16 }}>close</span>
        </button>
      </div>
    </div>
  );
}
