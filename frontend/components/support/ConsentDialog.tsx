"use client";

import { useRef } from "react";
import { Dialog } from "@/components/ui/Dialog";
import { answerConsent, useSupport } from "@/lib/support/store";

/** 第一次傳送前問一次。沒同意就什麼都不送，寫好的字留在輸入框 */
export function ConsentDialog() {
  const { asking } = useSupport();
  const noRef = useRef<HTMLButtonElement>(null);
  if (!asking) return null;
  return (
    <Dialog
      label="傳送前先跟你說"
      onClose={() => void answerConsent(false)}
      // 剛按完 Ctrl+Enter，焦點不放在「同意」，免得連按就同意了
      initialFocusRef={noRef}
      className="dialog pop-in w-full max-w-[440px] gap-3 p-6"
    >
      <h2 className="title-lg">傳送前先跟你說</h2>
      <p style={{ lineHeight: 1.75 }}>
        訊息和圖會送到多米的網站 domyweb.org。文字再交給 Anthropic 的 Claude（AI）自動分類，圖不會拿去分類。多米找問題時，可能把對話和圖交給寫程式用的 AI 工具。傳過之後，打開或切回筍記時，會連網看有沒有新回覆。
      </p>
      <p className="support-promise">你的筆記和文章留在這台電腦，不會跟著送出。</p>
      <div className="flex items-center gap-2 mt-2">
        <span className="support-hint flex-1">只問這一次</span>
        <button ref={noRef} type="button" className="btn btn-soft" onClick={() => void answerConsent(false)}>先不要</button>
        <button type="button" className="btn btn-ink" onClick={() => void answerConsent(true)}>同意並傳送</button>
      </div>
    </Dialog>
  );
}
