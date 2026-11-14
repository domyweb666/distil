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
      className="dialog pop-in w-full max-w-[400px] gap-2.5 px-6 pt-5 pb-4"
    >
      <div className="dialog-title">{pending.title}</div>
      {pending.body && (
        <p className="leading-normal whitespace-pre-line">
          {pending.body}
        </p>
      )}
      <div className="dialog-actions mt-1">
        <button ref={cancelRef} onClick={() => settleAsk(false)} className="btn btn-soft">
          {pending.cancelLabel ?? "取消"}
        </button>
        <button
          ref={okRef}
          onClick={() => settleAsk(true)}
          className={pending.danger ? "btn btn-danger" : "btn btn-ink"}
        >
          {pending.confirmLabel ?? "確定"}
        </button>
      </div>
    </Dialog>
  );
}
