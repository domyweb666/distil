import { API_PUBLIC_BASE } from "@/lib/api";

/**
 * 支援對話的本機端點（backend/app/api/v1/support.py）。前端不直接連官網，也拿不到裝置代碼。
 * 每個請求都帶 X-Sunji-Support：別的網站帶不了這個標頭，後端靠它認出是筍記自己的畫面。
 */
const BASE = `${API_PUBLIC_BASE}/api/v1/support`;
const HEADERS = { "X-Sunji-Support": "1" };

export type TicketStatus = "open" | "answered" | "resolved";

export interface Ticket {
  id: string;
  ticket_no: number;
  summary: string;
  status: TicketStatus;
  created_at: string;
  last_message_at: string | null;
  unread: number;
}

export interface Message {
  id: string;
  sender: "user" | "admin";
  body: string;
  attachment_url: string | null;
  client_id?: string | null;
  /** 原字串留著：當 after 帶回去要一字不差，重新格式化會截掉微秒 */
  created_at: string;
}

interface TicketRef {
  id: string;
  ticket_no: number;
  status: TicketStatus;
}

/** message 是寫給人看的中文，直接顯示 */
export class SupportError extends Error {
  constructor(readonly code: string, message: string) {
    super(message);
  }
}

async function call(path: string, init: RequestInit = {}, timeoutMs = 30_000): Promise<Response> {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  let res: Response;
  try {
    res = await fetch(BASE + path, { ...init, headers: HEADERS, cache: "no-store", signal: ctrl.signal });
  } catch {
    // 這裡連的是這台電腦上的背景程式，連不到跟網路無關。沒網路是後端回的 offline
    throw new SupportError("backend_down", "筍記的背景程式沒有回應。把筍記關掉重開，再試一次。");
  } finally {
    clearTimeout(timer);
  }
  if (res.ok) return res;
  const err = (await res.json().catch(() => null)) as { code?: string; message?: string } | null;
  throw new SupportError(err?.code ?? "unexpected", err?.message ?? "出了點問題，等一下再試一次。");
}

const getJson = async <T>(path: string): Promise<T> => (await call(path)).json();

export const supportApi = {
  state: () => getJson<{ started: boolean; consented: boolean }>("/state"),
  consent: () => call("/consent", { method: "POST" }),
  unread: () => getJson<{ conversations: { conversation_id: string; unread: number }[] }>("/unread"),
  conversations: () => getJson<{ conversations: Ticket[] }>("/conversations"),
  messages: (conversationId: string, after: string | null) => {
    const q = new URLSearchParams({ conversation_id: conversationId });
    if (after) q.set("after", after);
    return getJson<{ conversation: TicketRef; messages: Message[] }>(`/messages?${q}`);
  },
  send: async (m: { body: string; clientId: string; conversationId?: string; image?: Blob }) => {
    const form = new FormData();
    form.set("body", m.body);
    form.set("client_id", m.clientId);
    if (m.conversationId) form.set("conversation_id", m.conversationId);
    if (m.image) form.set("attachment", m.image, "image");
    // 比後端連官網的上限（附圖 60 秒）長，逾時由後端說
    const res = await call("/messages", { method: "POST", body: form }, 90_000);
    return (await res.json()) as { message: Message; conversation: TicketRef };
  },
  /** attachment_url 是官網的路徑 /api/support/attachment/<工單>/<檔名>/，只取後兩段問本機後端 */
  attachment: async (attachmentUrl: string): Promise<Blob> => {
    const m = /^\/api\/support\/attachment\/([^/]+)\/([^/]+)\/$/.exec(attachmentUrl);
    if (!m) throw new SupportError("bad_attachment", "圖片讀不出來。");
    return (await call(`/attachment/${encodeURIComponent(m[1])}/${encodeURIComponent(m[2])}`)).blob();
  },
};
