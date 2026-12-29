"use client";

import { useSyncExternalStore } from "react";
import { toast } from "@/lib/toast";
import { SupportError, supportApi, type Message, type Ticket } from "./api";
import { parseTime } from "./dates";

/**
 * 支援對話的狀態。放在模組裡、不放在頁面裡：切到別頁再回來，草稿、選好的圖、
 * 沒送出去的訊息都要還在，傳到一半的也要繼續傳完。
 *
 * 一個「格子」（key）是一張工單的 id、"new"（還沒送的新問題），
 * 或 "local:<client_id>"（新問題按了傳送、官網還沒回工單 id）。
 */
export const BODY_MAX = 4000;
const NEW = "new";
const LOCAL_KEY = "sunji-support-local";
const NOTIFIED_KEY = "sunji-support-notified";
const UNREAD_THROTTLE_MS = 60_000;

export const isLocal = (key: string) => key.startsWith("local:");
const isTicketId = (key: string | null): key is string => !!key && key !== NEW && !isLocal(key);

export interface PickedImage {
  blob: Blob;
  url: string;
}

export interface Outgoing {
  /** 建立時就定，重送用同一個，官網靠它認出同一則 */
  clientId: string;
  key: string;
  text: string;
  image?: PickedImage;
  /** 關掉 app 之後圖留不住，只留得住字 */
  imageLost?: boolean;
  createdAt: number;
  status: "sending" | "failed";
  error?: string;
}

export interface Thread {
  messages: Message[];
  /** 下次帶的 after：上次「拉到」的最後一則。不用自己剛送出的那則，不然會漏掉在它之前到的回覆 */
  cursor: string | null;
  loaded: boolean;
  error: string | null;
}

interface State {
  consented: boolean;
  tickets: Ticket[];
  listLoaded: boolean;
  listError: string | null;
  selected: string | null;
  threads: Record<string, Thread>;
  outgoing: Outgoing[];
  drafts: Record<string, string>;
  images: Record<string, PickedImage>;
  unread: Record<string, number>;
  /** 正在問同意的那一格 */
  asking: string | null;
  /** 這次打開之後送成功的，用來寫「剛剛・已送出」 */
  justSent: Record<string, true>;
}

const INITIAL: State = {
  consented: false,
  tickets: [],
  listLoaded: false,
  listError: null,
  selected: null,
  threads: {},
  outgoing: [],
  drafts: {},
  images: {},
  unread: {},
  asking: null,
  justSent: {},
};

let state = INITIAL;
const listeners = new Set<() => void>();

function set(patch: Partial<State>) {
  state = { ...state, ...patch };
  if (patch.drafts || patch.outgoing) persist();
  listeners.forEach((l) => l());
}

export function useSupport(): State {
  return useSyncExternalStore(
    (l) => { listeners.add(l); return () => { listeners.delete(l); }; },
    () => state,
    () => INITIAL,
  );
}

export function useSupportUnread(): number {
  return Object.values(useSupport().unread).reduce((a, b) => a + b, 0);
}

// ── 這台電腦上的草稿與沒送出去的訊息 ──────────────────────────────

let hydrated = false;

function hydrate() {
  if (hydrated) return;
  hydrated = true;
  try {
    const saved = JSON.parse(localStorage.getItem(LOCAL_KEY) ?? "null");
    if (!saved) return;
    set({
      drafts: saved.drafts ?? {},
      // 關掉時還在傳的，不知道有沒有送到。當成沒送出去，重送用同一個 client_id 不會重複
      outgoing: (saved.outgoing ?? []).map((o: Outgoing) => ({ ...o, status: "failed" as const })),
    });
  } catch { /* 讀不到就當沒有 */ }
}

function persist() {
  const drafts = Object.fromEntries(Object.entries(state.drafts).filter(([, v]) => v));
  const outgoing = state.outgoing
    .filter((o) => o.text)
    .map(({ image, ...o }) => ({ ...o, imageLost: o.imageLost || !!image }));
  try {
    localStorage.setItem(LOCAL_KEY, JSON.stringify({ drafts, outgoing }));
  } catch { /* 存不了就只留在記憶體 */ }
}

const without = <T,>(rec: Record<string, T>, key: string): Record<string, T> => {
  const { [key]: _drop, ...rest } = rec;
  return rest;
};

const messageOf = (e: unknown) => (e instanceof SupportError ? e.message : "出了點問題，等一下再試一次。");
const codeOf = (e: unknown) => (e instanceof SupportError ? e.code : "");

// ── 未讀 ─────────────────────────────────────────────────────────

/** 支援對話那頁開著時正在看的工單；它的未讀由拉訊息處理，查到的數字不算 */
let viewing: string | null = null;
/** 每張最後讀到的時間：比它早發出的查詢，回來的數字已經舊了 */
const readAt: Record<string, number> = {};
let openSupportPage: (() => void) | null = null;

function readNotified(): Record<string, number> {
  try {
    return JSON.parse(localStorage.getItem(NOTIFIED_KEY) ?? "{}") ?? {};
  } catch {
    return {};
  }
}

function applyUnread(rows: { id: string; unread: number }[], askedAt: number, announce: boolean) {
  const unread: Record<string, number> = {};
  for (const { id, unread: n } of rows) {
    if (n > 0 && id !== viewing && (readAt[id] ?? -1) < askedAt) unread[id] = n;
  }
  // 同一批只跳一次，重開 app 也不再跳；同一張又多了新的才再跳
  const before = readNotified();
  const fresh = rows.find(({ id }) => (unread[id] ?? 0) > (before[id] ?? 0));
  try { localStorage.setItem(NOTIFIED_KEY, JSON.stringify(unread)); } catch { /* 下次可能多跳一次 */ }
  set({ unread });
  if (fresh && announce) {
    toast("多米回覆了你的回報", {
      key: "support-reply",
      duration: 8000,
      action: { label: "看回覆", run: () => { select(fresh.id); openSupportPage?.(); } },
    });
  }
}

let lastUnreadCheck = -Infinity;

/** 啟動、視窗回到前景時叫。沒傳過訊息的人，後端不會連網。失敗就安靜略過，下次再問 */
export async function checkUnread(goToSupport: () => void) {
  hydrate();
  openSupportPage = goToSupport;
  const askedAt = performance.now();
  if (askedAt - lastUnreadCheck < UNREAD_THROTTLE_MS) return;
  lastUnreadCheck = askedAt;
  try {
    const { conversations } = await supportApi.unread();
    applyUnread(conversations.map((c) => ({ id: c.conversation_id, unread: c.unread })), askedAt, true);
  } catch { /* 下次回到前景再問 */ }
}

function markRead(id: string) {
  readAt[id] = performance.now();
  if (!state.unread[id]) return;
  const unread = without(state.unread, id);
  try { localStorage.setItem(NOTIFIED_KEY, JSON.stringify(unread)); } catch { /* 同上 */ }
  set({ unread });
}

// ── 清單 ─────────────────────────────────────────────────────────

const byRecent = (a: Ticket, b: Ticket) =>
  parseTime(b.last_message_at ?? b.created_at) - parseTime(a.last_message_at ?? a.created_at);

export async function loadTickets() {
  const askedAt = performance.now();
  try {
    const { conversations } = await supportApi.conversations();
    // 查詢發出之後才開的那張，這份清單裡沒有，要留著
    const known = new Set(conversations.map((t) => t.id));
    const newer = state.tickets.filter((t) => !known.has(t.id) && (createdHere[t.id] ?? -1) > askedAt);
    const tickets = [...conversations, ...newer].sort(byRecent);
    // 原本就在清單上的，加上這台電腦存著草稿、沒送出去的字的：上次關掉之後才被刪的，只剩這些認得出來
    const listed = new Set(tickets.map((t) => t.id));
    const gone = Array.from(new Set([
      ...state.tickets.map((t) => t.id),
      ...Object.keys(state.drafts).filter((k) => state.drafts[k].trim()),
      ...Object.keys(state.images),
      ...state.outgoing.filter((o) => o.status === "failed").map((o) => o.key),
    ].filter((k) => isTicketId(k) && !listed.has(k))));
    set({ tickets, listLoaded: true, listError: null });
    if (gone.length) ticketsGone(gone);
    applyUnread(tickets, askedAt, false);
  } catch (e) {
    set({ listError: messageOf(e) });
  }
}

const createdHere: Record<string, number> = {};

function patchTicket(id: string, patch: Partial<Ticket>) {
  set({ tickets: state.tickets.map((t) => (t.id === id ? { ...t, ...patch } : t)).sort(byRecent) });
}

/**
 * 站長刪掉的工單：拿掉、說一聲。還沒送出去的字搬到新的一張，不要跟著不見。
 * 還在傳的先不搬，不然可能送成兩份；傳失敗時 deliver 會再叫一次
 */
function ticketsGone(ids: string[]) {
  const orphans = state.outgoing.filter((o) => ids.includes(o.key) && o.status === "failed");
  const drafts = { ...state.drafts };
  const images = { ...state.images };
  const texts = [drafts[NEW] ?? ""];
  let image: PickedImage | undefined;
  for (const id of ids) {
    const mine = orphans.filter((o) => o.key === id);
    texts.push(...mine.map((o) => o.text), drafts[id] ?? "");
    image ??= images[id] ?? mine.find((o) => o.image)?.image;
    delete drafts[id];
    delete images[id];
  }
  const rescued = texts.slice(1).some((t) => t.trim());
  if (rescued) drafts[NEW] = texts.filter((t) => t.trim()).join("\n\n");
  if (image && !images[NEW]) images[NEW] = image;
  const rest = <T,>(rec: Record<string, T>) =>
    Object.fromEntries(Object.entries(rec).filter(([id]) => !ids.includes(id)));
  set({
    tickets: state.tickets.filter((t) => !ids.includes(t.id)),
    threads: rest(state.threads),
    unread: rest(state.unread),
    outgoing: state.outgoing.filter((o) => !orphans.includes(o)),
    drafts,
    images,
    selected: state.selected && ids.includes(state.selected) ? NEW : state.selected,
  });
  toast(rescued || image
    ? "這則回報已經被刪掉了。你還沒送出的內容搬到新的回報裡。"
    : "這則回報已經被刪掉了。", { key: "support-gone", duration: 8000 });
}

/** 打開支援對話那頁。wide：清單和對話並排，可以直接打開一張；窄的先看清單 */
export async function enterPage(wide: boolean) {
  hydrate();
  const chosen = pendingSelect;
  try {
    set({ consented: (await supportApi.state()).consented });
  } catch (e) {
    set({ listError: messageOf(e) });
    if (!state.selected && !picked) set({ selected: NEW });
    return;
  }
  await loadTickets();
  // 等的時候使用者自己選了：留在他選的那張
  const stay = chosen || pendingSelect || picked;
  if (viewingPage) pendingSelect = false;
  const { selected, drafts, images, outgoing, tickets } = state;
  if (stay) {
    // 他回到清單，但載回來一張都沒有：沒有清單可看，直接寫新的
    if (!selected && !state.listError && !tickets.length && !outgoing.some((o) => isLocal(o.key))) set({ selected: NEW });
    return;
  }
  // 上次寫到一半的那格，回來還停在那裡
  const unfinished = (k: string) => !!drafts[k] || !!images[k] || outgoing.some((o) => o.key === k);
  if (selected && unfinished(selected)) return;
  if (unfinished(NEW)) return set({ selected: NEW });
  if (!tickets.length) return set({ selected: outgoing[0]?.key ?? NEW });
  if (!wide) return set({ selected: null });
  const first = tickets.find((t) => state.unread[t.id])
    ?? tickets.find((t) => t.status !== "resolved") ?? tickets[0];
  set({ selected: first.id });
}

/** 從提示的「看回覆」進來的：進頁時不要換成別張 */
let pendingSelect = false;
/** 這次打開頁面之後，使用者自己選過（或在哪一張按了傳送） */
let picked = false;

export function select(key: string | null) {
  if (viewingPage) picked = true;
  else pendingSelect = key !== null;
  set({ selected: key });
}

let viewingPage = false;
export function setPageOpen(open: boolean) {
  viewingPage = open;
  picked = false;
}

// ── 對話 ─────────────────────────────────────────────────────────

const EMPTY_THREAD: Thread = { messages: [], cursor: null, loaded: false, error: null };
const threadOf = (id: string) => state.threads[id] ?? EMPTY_THREAD;

function mergeMessages(old: Message[], incoming: Message[]): Message[] {
  const known = new Set(old.map((m) => m.id));
  return [...old, ...incoming.filter((m) => !known.has(m.id))]
    .sort((a, b) => parseTime(a.created_at) - parseTime(b.created_at));
}

export function setViewing(id: string | null) {
  viewing = id;
}

const pulling = new Set<string>();

/** 拉這張的新訊息。官網會把它記成已讀，只在這張真的開在畫面上時叫 */
export async function pullMessages(id: string) {
  if (pulling.has(id)) return;
  pulling.add(id);
  try {
    const { conversation, messages } = await supportApi.messages(id, threadOf(id).cursor);
    const old = threadOf(id);
    // 標「沒送出去」的其實官網收到了：拿掉，免得出現兩則
    const delivered = new Set(messages.map((m) => m.client_id).filter(Boolean));
    if (state.outgoing.some((o) => delivered.has(o.clientId))) {
      set({ outgoing: state.outgoing.filter((o) => !delivered.has(o.clientId)) });
    }
    const last = messages[messages.length - 1];
    set({
      threads: {
        ...state.threads,
        [id]: {
          messages: mergeMessages(old.messages, messages),
          cursor: last?.created_at ?? old.cursor,
          loaded: true,
          error: null,
        },
      },
    });
    patchTicket(id, {
      status: conversation.status,
      ...(last && { last_message_at: last.created_at }),
    });
    markRead(id);
  } catch (e) {
    if (codeOf(e) === "not_found") ticketsGone([id]);
    else set({ threads: { ...state.threads, [id]: { ...threadOf(id), error: messageOf(e) } } });
  } finally {
    pulling.delete(id);
  }
}

// ── 寫與送 ───────────────────────────────────────────────────────

export function setDraft(key: string, text: string) {
  set({ drafts: { ...state.drafts, [key]: text } });
}

const IMAGE_TYPES = ["image/png", "image/jpeg", "image/webp", "image/gif"];

/** 選一張圖。縮小和去掉拍照位置在後端做；這裡只先確認讀得出來 */
export async function pickImage(key: string, file: Blob): Promise<void> {
  if (!IMAGE_TYPES.includes(file.type)) {
    toast("只能附 PNG、JPG、WebP 或 GIF 的圖。", { tone: "error" });
    return;
  }
  const url = URL.createObjectURL(file);
  try {
    const img = new Image();
    img.src = url;
    await img.decode();
  } catch {
    URL.revokeObjectURL(url);
    toast("這張圖讀不出來，換一張試試。", { tone: "error" });
    return;
  }
  removeImage(key);
  set({ images: { ...state.images, [key]: { blob: file, url } } });
}

export function removeImage(key: string) {
  const old = state.images[key];
  if (!old) return;
  URL.revokeObjectURL(old.url);
  set({ images: without(state.images, key) });
}

export function send(key: string) {
  const text = (state.drafts[key] ?? "").trim();
  const image = state.images[key];
  // 新工單的第一則還沒送成功，沒有工單 id 可以接著寫
  if ((!text && !image) || text.length > BODY_MAX || isLocal(key)) return;
  if (!state.consented) {
    set({ asking: key });
    return;
  }
  picked = true;
  const clientId = crypto.randomUUID();
  const to = key === NEW ? `local:${clientId}` : key;
  const item: Outgoing = { clientId, key: to, text, image, createdAt: Date.now(), status: "sending" };
  set({
    outgoing: [...state.outgoing, item],
    drafts: without(state.drafts, key),
    images: without(state.images, key),
    selected: state.selected === key ? to : state.selected,
  });
  void deliver(item);
}

export async function answerConsent(yes: boolean) {
  const key = state.asking;
  if (!yes || !key) {
    set({ asking: null });
    return;
  }
  try {
    await supportApi.consent();
  } catch (e) {
    set({ asking: null });
    toast(messageOf(e), { tone: "error", duration: 8000 });
    return;
  }
  set({ consented: true, asking: null });
  send(key);
}

export function retry(clientId: string) {
  const item = state.outgoing.find((o) => o.clientId === clientId);
  if (!item || item.status === "sending") return;
  picked = true;
  const again: Outgoing = { ...item, status: "sending", error: undefined };
  set({ outgoing: state.outgoing.map((o) => (o.clientId === clientId ? again : o)) });
  void deliver(again);
}

/** 不送了：字和圖放回輸入框 */
export function takeBack(clientId: string) {
  const item = state.outgoing.find((o) => o.clientId === clientId);
  if (!item || item.status === "sending") return;
  const to = isLocal(item.key) ? NEW : item.key;
  set({
    outgoing: state.outgoing.filter((o) => o.clientId !== clientId),
    drafts: { ...state.drafts, [to]: [item.text, state.drafts[to]].filter(Boolean).join("\n\n") },
    images: item.image && !state.images[to] ? { ...state.images, [to]: item.image } : state.images,
    selected: state.selected === item.key ? to : state.selected,
  });
}

async function deliver(item: Outgoing) {
  try {
    const { message, conversation } = await supportApi.send({
      body: item.text,
      clientId: item.clientId,
      conversationId: isLocal(item.key) ? undefined : item.key,
      image: item.image?.blob,
    });
    const id = conversation.id;
    // 剛送的圖不用再下載一次
    if (message.attachment_url && item.image) imageUrls.set(message.attachment_url, Promise.resolve(item.image.url));
    const thread = threadOf(id);
    if (!state.tickets.some((t) => t.id === id)) createdHere[id] = performance.now();
    set({
      outgoing: state.outgoing.filter((o) => o.clientId !== item.clientId),
      threads: {
        ...state.threads,
        [id]: { ...thread, loaded: true, error: null, messages: mergeMessages(thread.messages, [message]) },
      },
      tickets: state.tickets.some((t) => t.id === id)
        ? state.tickets
        : [{
          id,
          ticket_no: conversation.ticket_no,
          summary: item.text.replace(/\s+/g, " ") || "［圖片］",
          status: conversation.status,
          created_at: message.created_at,
          last_message_at: message.created_at,
          unread: 0,
        }, ...state.tickets],
      // 等官網回的時候接著打的字，跟著搬到這張工單
      drafts: state.drafts[item.key] && item.key !== id
        ? { ...without(state.drafts, item.key), [id]: state.drafts[item.key] }
        : state.drafts,
      images: state.images[item.key] && item.key !== id
        ? { ...without(state.images, item.key), [id]: state.images[item.key] }
        : state.images,
      selected: state.selected === item.key ? id : state.selected,
      justSent: { ...state.justSent, [message.id]: true },
    });
    patchTicket(id, { status: conversation.status, last_message_at: message.created_at });
  } catch (e) {
    if (codeOf(e) === "consent_required") set({ consented: false });
    set({
      outgoing: state.outgoing.map((o) =>
        o.clientId === item.clientId ? { ...o, status: "failed", error: messageOf(e) } : o),
    });
    // 官網說沒有這張，或傳的時候清單上已經沒有它了
    const missing = state.listLoaded && !state.tickets.some((t) => t.id === item.key);
    if (isTicketId(item.key) && (codeOf(e) === "not_found" || missing)) ticketsGone([item.key]);
  }
}

// ── 附圖 ─────────────────────────────────────────────────────────

/** 讀過的留著，捲來捲去、切頁回來不用重抓；讀失敗的不留，下次再試 */
const imageUrls = new Map<string, Promise<string>>();

export function attachmentObjectUrl(path: string): Promise<string> {
  let url = imageUrls.get(path);
  if (!url) {
    url = supportApi.attachment(path).then((b) => URL.createObjectURL(b));
    url.catch(() => imageUrls.delete(path));
    imageUrls.set(path, url);
  }
  return url;
}
