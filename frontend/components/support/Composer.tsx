"use client";

import { useEffect, useRef } from "react";
import { Icon } from "@/components/ui/Icon";
import { useModKey } from "@/lib/kbd";
import { BODY_MAX, isLocal, pickImage, removeImage, send, setDraft, useSupport } from "@/lib/support/store";

/** 剩不到這麼多字才顯示字數，平常不吵 */
const COUNT_FROM = BODY_MAX - 400;

/** 寫訊息的框：新問題用高的，接著寫用一行、打多了自己長高 */
export function Composer({ ticket, tall, autoFocus }: { ticket: string; tall?: boolean; autoFocus?: boolean }) {
  const { drafts, images } = useSupport();
  const mod = useModKey();
  const textRef = useRef<HTMLTextAreaElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const draft = drafts[ticket] ?? "";
  const image = images[ticket];
  const length = draft.trim().length;
  const waiting = isLocal(ticket);
  const canSend = (length > 0 || !!image) && length <= BODY_MAX && !waiting;

  useEffect(() => {
    if (autoFocus) textRef.current?.focus();
  }, [autoFocus]);

  useEffect(() => {
    const el = textRef.current;
    if (!el || tall) return;
    el.style.height = "auto";
    el.style.height = `${el.scrollHeight}px`;
  }, [draft, tall]);

  const onKeyDown = (e: React.KeyboardEvent) => {
    // 注音、拼音選字中的 Enter 是在選字（keyCode 229 是舊 WebKit 的寫法）
    if (e.nativeEvent.isComposing || e.keyCode === 229) return;
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && !e.repeat) {
      e.preventDefault();
      send(ticket);
    }
  };

  const onPaste = (e: React.ClipboardEvent) => {
    // 從 Word、Excel 複製時剪貼簿裡文字和圖都有，使用者要的是文字
    if (e.clipboardData.getData("text/plain")) return;
    const file = Array.from(e.clipboardData.files).find((f) => f.type.startsWith("image/"));
    if (!file) return;
    e.preventDefault();
    void pickImage(ticket, file);
  };

  return (
    <div className="support-composer field">
      <textarea
        ref={textRef}
        className={`no-ring${tall ? " is-tall" : ""}`}
        rows={1}
        aria-label="訊息內容"
        placeholder={tall ? "哪裡壞了、哪裡看不懂、想要什麼功能，寫在這裡就好。" : "接著寫"}
        value={draft}
        onChange={(e) => setDraft(ticket, e.target.value)}
        onKeyDown={onKeyDown}
        onPaste={onPaste}
      />
      {image && (
        <div className="support-picked">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={image.url} alt="要附上的截圖" />
          <button type="button" className="btn-icon btn-icon-sm" aria-label="拿掉這張圖" title="拿掉這張圖" onClick={() => removeImage(ticket)}>
            <Icon name="close" size={14} />
          </button>
        </div>
      )}
      <div className="support-composer-bar">
        <input
          ref={fileRef}
          type="file"
          accept="image/png,image/jpeg,image/webp,image/gif"
          className="hidden"
          onChange={(e) => {
            const file = e.target.files?.[0];
            e.target.value = "";
            if (file) void pickImage(ticket, file);
          }}
        />
        <button type="button" className="btn btn-ghost" onClick={() => fileRef.current?.click()}>
          <Icon name="image" size={16} />
          {image ? "換一張" : "附上截圖"}
        </button>
        <span className="support-hint is-paste">也可以直接貼上</span>
        <span className="flex-1" />
        {waiting ? (
          <span className="support-hint" role="status">上一則送到之後才能接著傳</span>
        ) : length > COUNT_FROM ? (
          <span className="support-hint tabular-nums" role="status" style={length > BODY_MAX ? { color: "var(--ap-danger)" } : undefined}>
            {length > BODY_MAX ? `超過 ${(length - BODY_MAX).toLocaleString()} 字，分兩則傳` : `${length.toLocaleString()}／${BODY_MAX.toLocaleString()}`}
          </span>
        ) : (
          <span className="support-hint is-key">{mod}+Enter</span>
        )}
        <button type="button" className="btn btn-ink" disabled={!canSend} onClick={() => send(ticket)}>傳送</button>
      </div>
    </div>
  );
}
