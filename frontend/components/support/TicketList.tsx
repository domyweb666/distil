"use client";

import { parseTime, rowLabel } from "@/lib/support/dates";
import { isLocal, select, useSupport } from "@/lib/support/store";

interface Row {
  key: string;
  title: string;
  last: string;
  date: string;
  unread: number;
}

/** 官網的清單沒有最後一則的內容；這次打開過的那張看得到，其他的寫狀態 */
function lastLine(status: string, lastBody?: string): string {
  if (status === "open") return "等多米回覆";
  if (lastBody) return `多米：${lastBody}`;
  return status === "resolved" ? "已處理" : "多米回覆了";
}

export function TicketList({ onRetry }: { onRetry: () => void }) {
  const { tickets, threads, outgoing, unread, selected, listError } = useSupport();

  const rows = tickets.map((t) => {
    const last = threads[t.id]?.messages.at(-1);
    return {
      key: t.id,
      title: t.summary || "［圖片］",
      last: outgoing.some((o) => o.key === t.id && o.status === "failed")
        ? "有一則沒送出去"
        : lastLine(t.status, last?.sender === "admin" ? last.body.trim() || "［圖片］" : undefined),
      date: rowLabel(parseTime(t.last_message_at ?? t.created_at)),
      unread: unread[t.id] ?? 0,
      done: t.status === "resolved",
    };
  });
  const local: Row[] = outgoing.filter((o) => isLocal(o.key)).map((o) => ({
    key: o.key,
    title: o.text || "［圖片］",
    last: o.status === "failed" ? "還沒送出去" : "傳送中⋯",
    date: rowLabel(o.createdAt),
    unread: 0,
  }));

  const group = (label: string, items: Row[]) => items.length > 0 && (
    <>
      <h2 className="support-group">{label}</h2>
      {items.map((r) => (
        <button
          key={r.key}
          type="button"
          className="support-row"
          aria-current={selected === r.key ? "true" : undefined}
          onClick={() => select(r.key)}
        >
          <span className="support-row-main">
            <span className="support-row-title">{r.title}</span>
            <span className="support-row-last">{r.last}</span>
          </span>
          <span className="support-row-side">
            <span>{r.date}</span>
            {r.unread > 0 && <span className="support-row-unread">{r.unread} 則新回覆</span>}
          </span>
        </button>
      ))}
    </>
  );

  return (
    <nav aria-label="回報清單" className="support-list">
      {listError && (
        <div className="support-notice" role="status">
          <span className="flex-1">{listError}</span>
          <button type="button" className="btn-link" onClick={onRetry}>再試一次</button>
        </div>
      )}
      {group("處理中", [...local, ...rows.filter((r) => !r.done)])}
      {group("已處理", rows.filter((r) => r.done))}
      <span className="flex-1" />
      <p className="support-privacy">{PRIVACY_NOTE}</p>
    </nav>
  );
}

export const PRIVACY_NOTE = "會送出的只有你寫的訊息、附的圖和版本資訊。筆記和文章留在這台電腦。沒傳過訊息，這裡不會連網。";
