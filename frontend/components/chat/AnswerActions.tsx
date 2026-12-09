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
}) {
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
      <a href={writeHref} className="btn btn-soft btn-sm" title="用這個問題當題目寫一篇文章">
        <Icon name="edit" style={{ fontSize: 14 }} />
        寫成文章
      </a>
    </div>
  );
}
