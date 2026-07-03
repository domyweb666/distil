import { parseUTC } from "./time";

/** 筆記標題或內文預覽（後端可能回傳 null／缺欄位，避免 .slice 拋錯導致整頁白屏） */
export function noteTitleOrPreview(
  note: { title?: string | null; raw_content?: string | null },
  maxLen = 80
): string {
  const t = note.title?.trim();
  if (t) return t;
  const raw = (note.raw_content ?? "").trim();
  if (!raw) return "（無標題）";
  return raw.length > maxLen ? raw.slice(0, maxLen) + "…" : raw;
}

export function formatRelative(iso: string): string {
  const d = parseUTC(iso);
  const diff = Date.now() - d.getTime();
  const sec = Math.floor(diff / 1000);
  if (sec < 60) return "剛剛";
  const min = Math.floor(sec / 60);
  if (min < 60) return `${min} 分鐘前`;
  const h = Math.floor(min / 60);
  if (h < 24) return `${h} 小時前`;
  const days = Math.floor(h / 24);
  if (days < 7) return `${days} 天前`;
  return d.toLocaleDateString("zh-TW");
}
