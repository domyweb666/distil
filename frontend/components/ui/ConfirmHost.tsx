"use client";

import { useRef } from "react";
import { settleAsk, useAsk } from "@/lib/confirm";
import { Dialog } from "@/components/ui/Dialog";

/** lib/confirm.ts 的畫面：掛在 AppShell，全站一份。Escape 是取消；Enter 按的是焦點所在那顆。 */
export function ConfirmHost() {
  const pending = useAsk();
  const okRef = useRef<HTMLButtonElement>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);
  if (!pending) return null;

  return (
    <Dialog
      onClose={() => settleAsk(false)}
      label={pending.title}
      // 會蓋掉東西的，焦點先放「取消」：手滑按 Enter 不會出事
      initialFocusRef={pending.danger ? cancelRef : okRef}
      className="paper rounded-2xl w-full max-w-sm px-5 py-4"
      style={{ boxShadow: "0 24px 64px -16px rgba(0,0,0,.3)" }}
    >
      <div className="text-[15px] font-semibold" style={{ color: "var(--ink)" }}>{pending.title}</div>
      {pending.body && (
        <p className="mt-2 text-[13px] leading-relaxed whitespace-pre-line" style={{ color: "var(--ink-2)" }}>
          {pending.body}
        </p>
      )}
      <div className="mt-5 flex justify-end gap-2">
        <button ref={cancelRef} onClick={() => settleAsk(false)} className="btn btn-ghost" style={{ fontSize: 13 }}>
          {pending.cancelLabel ?? "取消"}
        </button>
        <button
          ref={okRef}
          onClick={() => settleAsk(true)}
          className="btn btn-ink"
          style={{ fontSize: 13, ...(pending.danger ? { background: "var(--warn)", borderColor: "var(--warn)" } : {}) }}
        >
          {pending.confirmLabel ?? "確定"}
        </button>
      </div>
    </Dialog>
  );
}
