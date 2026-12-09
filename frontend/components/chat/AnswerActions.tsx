"use client";

import { Icon } from "@/components/ui/Icon";
import { toast } from "@/lib/toast";
import { stripCitationMarks } from "./citations";

/** 回答尾列：引用 N 則筆記、複製、存為筆記、寫成文章 */
export function AnswerActions({
  content,
  question,
  refCount,
  panelOpen,
  onTogglePanel,
  saving,
  saved,
  onSave,
  onBeforeLeave,
}: {
  content: string;
  /** 這則回答對應的使用者問題（寫成文章時預填題目） */
  question: string;
  refCount: number;
  panelOpen: boolean;
  onTogglePanel: () => void;
  saving: boolean;
  saved: boolean;
  onSave: () => void;
  /** 換頁前要先做完的事（例如把對話存好） */
  onBeforeLeave?: () => Promise<unknown>;
}) {
  // 「寫成文章」會整頁換走：先等對話存好再走（新分頁開啟就不用等）
  const goWrite = async (e: React.MouseEvent<HTMLAnchorElement>) => {
    if (!onBeforeLeave || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    try { await onBeforeLeave(); } catch { /* 存不成也照樣走，pagehide 還會再補一次 */ }
    window.location.href = writeHref;
  };
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(stripCitationMarks(content));
      toast("已複製");
    } catch {
      toast("沒複製成功，再試一次", { tone: "error" });
    }
  };

  const writeHref = question ? `/write?topic=${encodeURIComponent(question.slice(0, 500))}` : "/write";

  return (
    <div className="chat-answer-actions">
      {refCount > 0 && (
        <button
          type="button"
          onClick={onTogglePanel}
          className="btn btn-ghost btn-sm"
          aria-expanded={panelOpen}
          aria-pressed={panelOpen}
        >
          <Icon name="sticky_note_2" style={{ fontSize: 14 }} />
          引用 <span className="tabular-nums">{refCount}</span> 則筆記
        </button>
      )}
      <button type="button" onClick={copy} className="btn btn-ghost btn-sm">
        <Icon name="content_copy" style={{ fontSize: 14 }} />
        複製
      </button>
      {saved ? (
        <span className="chat-answer-saved">
          <Icon name="check_circle" filled style={{ fontSize: 14 }} />
          已存成筆記
        </span>
      ) : (
        <button
          type="button"
          onClick={onSave}
          disabled={saving}
          className="btn btn-ghost btn-sm"
          title="把這則回答存成一則新筆記"
        >
          <Icon name={saving ? "autorenew" : "note_add"} style={{ fontSize: 14 }} />
          {saving ? "儲存中⋯" : "存為筆記"}
        </button>
      )}
      <a href={writeHref} onClick={goWrite} className="btn btn-soft btn-sm" title="用這個問題當題目寫一篇文章">
        <Icon name="edit" style={{ fontSize: 14 }} />
        寫成文章
      </a>
    </div>
  );
}
