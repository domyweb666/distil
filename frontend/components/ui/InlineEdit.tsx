"use client";

import { useEffect, useRef, useState, type CSSProperties } from "react";
import { useEscape } from "@/lib/escapeStack";

/**
 * 就地改名（審查 #30）：取代 window.prompt。點字變輸入框，Enter 存、Escape 退、點外面也存。
 * 空字串不存（退回原名）。
 */
export function InlineEdit({
  value,
  placeholder,
  onSave,
  label,
  className,
  style,
}: {
  value: string;
  /** 沒名字時顯示的字 */
  placeholder: string;
  onSave: (next: string) => void | Promise<void>;
  /** 滑過提示與輸入框的無障礙名稱，例如「書名」 */
  label: string;
  className?: string;
  style?: CSSProperties;
}) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(value);
  const inputRef = useRef<HTMLInputElement>(null);
  const done = useRef(false);

  useEffect(() => {
    if (!editing) return;
    done.current = false;
    inputRef.current?.focus();
    inputRef.current?.select();
  }, [editing]);

  // 編輯中的 Escape 佔住全站堆疊頂：只退出改名，不會連外層對話框一起關
  useEscape(editing, () => finish(false));

  const finish = (save: boolean) => {
    if (done.current) return;
    done.current = true;
    setEditing(false);
    const next = draft.trim();
    if (save && next && next !== value) onSave(next);
  };

  if (editing) {
    return (
      <input
        ref={inputRef}
        value={draft}
        aria-label={label}
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={(e) => {
          if (e.nativeEvent.isComposing) return;
          if (e.key === "Enter") { e.preventDefault(); finish(true); }
        }}
        onBlur={() => finish(true)}
        className={`${className ?? ""} w-full rounded-md px-1 -mx-1`}
        style={{ ...style, background: "var(--ap-surface)", outline: "2px solid var(--ap-accent)", outlineOffset: 0 }}
      />
    );
  }

  return (
    <button
      type="button"
      onClick={() => { setDraft(value); setEditing(true); }}
      title={`點一下改${label}`}
      className={`${className ?? ""} text-left max-w-full truncate rounded-md px-1 -mx-1 ui-hover`}
      style={style}
    >
      {value || placeholder}
    </button>
  );
}
