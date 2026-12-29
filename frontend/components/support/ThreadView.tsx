"use client";

import { Fragment, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Icon } from "@/components/ui/Icon";
import { Dialog } from "@/components/ui/Dialog";
import type { Message } from "@/lib/support/api";
import { dayLabel, parseTime, timeLabel } from "@/lib/support/dates";
import {
  attachmentObjectUrl, isLocal, pullMessages, retry, setViewing, takeBack, useSupport, type Outgoing,
} from "@/lib/support/store";
import { Composer } from "./Composer";

const POLL_MS = 20_000;

/** 這張開在畫面上時：馬上拉一次，之後每 20 秒拉一次；視窗縮到最小就停，離開也停 */
function usePolling(ticketId: string | null) {
  useEffect(() => {
    if (!ticketId) return;
    const pull = () => {
      if (!document.hidden) void pullMessages(ticketId);
    };
    setViewing(ticketId);
    pull();
    const timer = window.setInterval(pull, POLL_MS);
    document.addEventListener("visibilitychange", pull);
    return () => {
      setViewing(null);
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", pull);
    };
  }, [ticketId]);
}

function Shot({ path, src, alt }: { path?: string; src?: string; alt: string }) {
  const [url, setUrl] = useState(src);
  const [failed, setFailed] = useState(false);
  const [open, setOpen] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!path) return;
    let live = true;
    setFailed(false);
    attachmentObjectUrl(path).then(
      (u) => { if (live) setUrl(u); },
      () => { if (live) setFailed(true); },
    );
    return () => { live = false; };
  }, [path, attempt]);

  if (!url) {
    return failed ? (
      <button type="button" className="support-shot is-empty" onClick={() => setAttempt((n) => n + 1)}>
        圖片讀不出來，點一下再試
      </button>
    ) : (
      <span className="support-shot is-empty">圖片載入中⋯</span>
    );
  }
  return (
    <>
      <button type="button" className="support-shot" aria-label={`${alt}，點開看大圖`} onClick={() => setOpen(true)}>
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={url} alt="" />
      </button>
      {open && (
        <Dialog label={alt} onClose={() => setOpen(false)} className="support-viewer pop-in">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={url} alt={alt} />
          <button type="button" className="btn btn-soft" onClick={() => setOpen(false)}>關閉</button>
        </Dialog>
      )}
    </>
  );
}

function SentRow({ message, fresh }: { message: Message; fresh: boolean }) {
  const mine = message.sender === "user";
  const time = timeLabel(parseTime(message.created_at));
  return (
    <div className={`support-msg${mine ? " is-mine" : ""}`}>
      {message.attachment_url && (
        <Shot path={message.attachment_url} alt={mine ? "附上的截圖" : "多米傳的圖"} />
      )}
      {message.body.trim() && <div className="support-bubble ui-select">{message.body}</div>}
      <span className="support-meta">{mine ? (fresh ? "剛剛・已送出" : time) : `多米・${time}`}</span>
    </div>
  );
}

function OutgoingRow({ item }: { item: Outgoing }) {
  return (
    <div className="support-msg is-mine">
      {item.image && <Shot src={item.image.url} alt="附上的截圖" />}
      {item.text && <div className="support-bubble ui-select">{item.text}</div>}
      {item.status === "sending" ? (
        <span className="support-meta" role="status">傳送中⋯</span>
      ) : (
        <div className="support-failed" role="alert">
          <span>
            沒送出去。{item.error}
            {item.imageLost && "附的圖沒有留下來，再傳一次只會送文字。"}
          </span>
          <span className="flex gap-3">
            <button type="button" className="btn-link" onClick={() => retry(item.clientId)}>再傳一次</button>
            <button type="button" className="btn-link" onClick={() => takeBack(item.clientId)}>放回輸入框</button>
          </span>
        </div>
      )}
    </div>
  );
}

const STATUS_LINE = {
  open: "等多米回覆。下次打開筍記有回覆會通知你。",
  answered: "多米回覆了",
  resolved: "已處理。有新的狀況，接著寫就好。",
} as const;

/** 一張工單的對話。ticket 是工單 id，或還沒拿到 id 的 local:… */
export function ThreadView({ ticket }: { ticket: string }) {
  const { tickets, threads, outgoing, justSent } = useSupport();
  const local = isLocal(ticket);
  usePolling(local ? null : ticket);

  const row = tickets.find((t) => t.id === ticket);
  const thread = threads[ticket];
  const pending = outgoing.filter((o) => o.key === ticket);
  const messages = thread?.messages ?? [];

  const title = row?.summary || pending[0]?.text || "［圖片］";
  const status = local
    ? (pending[0]?.status === "failed" ? "還沒送出去" : "傳送中⋯")
    : STATUS_LINE[row?.status ?? "open"] ?? STATUS_LINE.open;

  // 新訊息進來捲到底；正在往上翻舊訊息就不拉回來，自己剛送的一定捲
  const scrollRef = useRef<HTMLDivElement>(null);
  const atEnd = useRef(true);
  const lastPending = pending[pending.length - 1]?.clientId;
  useLayoutEffect(() => { atEnd.current = true; }, [ticket, lastPending]);
  useLayoutEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    const stick = () => { if (atEnd.current) el.scrollTop = el.scrollHeight; };
    stick();
    // 圖載完、輸入框長高、視窗改大小都會讓底部跑掉
    const ro = new ResizeObserver(stick);
    ro.observe(el);
    if (el.firstElementChild) ro.observe(el.firstElementChild);
    return () => ro.disconnect();
  }, [ticket, messages.length, pending.length]);

  let day = "";
  const divider = (t: number) => {
    const label = dayLabel(t);
    if (label === day) return null;
    day = label;
    return <span className="support-day">{label}</span>;
  };

  return (
    <>
      <header className="support-thread-head">
        <h2 className="section-title truncate" title={title}>{title}</h2>
        <span className="support-hint">{status}</span>
      </header>
      {thread?.error && (
        <div className="support-notice" role="status">
          <span className="flex-1">{thread.error}</span>
          <button type="button" className="btn-link" onClick={() => void pullMessages(ticket)}>再試一次</button>
        </div>
      )}
      <div
        ref={scrollRef}
        className="support-scroll"
        // 鍵盤也要能捲
        tabIndex={0}
        role="log"
        aria-label="對話內容"
        onScroll={(e) => {
          const el = e.currentTarget;
          atEnd.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
        }}
      >
        <div className="support-msgs">
          {!local && !thread?.loaded && !thread?.error && <span className="support-day">載入中⋯</span>}
          {messages.map((m) => {
            const t = parseTime(m.created_at);
            return (
              <Fragment key={m.id}>
                {divider(t)}
                <SentRow message={m} fresh={!!justSent[m.id] && Date.now() - t < 60_000} />
              </Fragment>
            );
          })}
          {pending.map((o) => (
            <Fragment key={o.clientId}>
              {divider(o.createdAt)}
              <OutgoingRow item={o} />
            </Fragment>
          ))}
        </div>
      </div>
      <div className="support-reply">
        <Composer ticket={ticket} autoFocus={local} />
      </div>
    </>
  );
}
