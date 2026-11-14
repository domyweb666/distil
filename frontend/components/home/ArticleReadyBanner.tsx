"use client";

import { useRouter } from "next/navigation";
import type { ArticleReadyDraft } from "@/lib/hooks/useNotifications";
import { Icon } from "@/components/ui/Icon";

interface Props {
  draft: ArticleReadyDraft;
  onDismiss: () => void;
}

export function ArticleReadyBanner({ draft, onDismiss }: Props) {
  const router = useRouter();
  return (
    <div
      className="fixed bottom-6 left-1/2 -translate-x-1/2 w-full max-w-lg px-4"
      style={{ zIndex: "var(--z-toast)" }}
    >
      <div
        className="paper flex items-start gap-3 px-4 py-4"
        style={{
          background: "var(--ap-inverse-bg)",
          color: "var(--ap-text-on-color)",
          border: "none",
          boxShadow: "0 24px 48px -12px rgba(0,0,0,.40)",
        }}
      >
        <div
          className="shrink-0 w-9 h-9 rounded-lg flex items-center justify-center"
          style={{ background: "var(--ap-accent)" }}
        >
          <Icon name="auto_awesome" filled style={{ fontSize: 18, color: "var(--ap-text-on-color)" }} />
        </div>
        <div className="flex-1 min-w-0">
          <p className="text-base font-medium">文章長出來了</p>
          <p className="text-sm truncate mt-0.5" style={{ opacity: 0.72 }}>
            {draft.title}
          </p>
          <button
            onClick={() => { router.push(`/drafts#${draft.draft_id}`); onDismiss(); }}
            className="flex items-center gap-1 mt-2 text-sm"
            style={{ color: "var(--ap-accent-text)" }}
          >
            打開文章
            <Icon name="arrow_forward" style={{ fontSize: 14 }} />
          </button>
        </div>
        <button
          onClick={onDismiss}
          className="ui-hit ui-hover shrink-0 opacity-60 hover:opacity-100"
          aria-label="關閉"
        >
          <Icon name="close" style={{ fontSize: 16 }} />
        </button>
      </div>
    </div>
  );
}
