/**
 * 問問回答裡的引用：lib/chatMarkdown 先把 [[筆記 N]] 轉成 <a class="chat-note-ref" data-note-idx="N">，
 * 這裡再換成帶筆記標題的小膠囊（標題截斷，完整標題放 aria-label）。
 */

export type RefNote = { id: string; title: string | null };

const CITE_TITLE_MAX = 12;

function escapeHtml(s: string): string {
  return s
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

export function truncateTitle(title: string, max = CITE_TITLE_MAX): string {
  const chars = Array.from(title.trim());
  return chars.length > max ? chars.slice(0, max).join("") + "…" : chars.join("");
}

export function noteLabel(n: RefNote | undefined, idx: number): string {
  return n?.title?.trim() || `筆記 ${idx}`;
}

const REF_RE = /<a class="chat-note-ref" data-note-idx="(\d+)"[^>]*>[^<]*<\/a>/g;

export function decorateCitations(html: string, notes: RefNote[] | undefined): string {
  return html.replace(REF_RE, (_m, raw: string) => {
    const idx = parseInt(raw, 10);
    const note = notes?.[idx - 1];
    const full = noteLabel(note, idx);
    return (
      `<a class="chat-note-ref" data-note-idx="${idx}" role="button" tabindex="0"` +
      ` aria-label="打開筆記：${escapeHtml(full)}">${escapeHtml(truncateTitle(full))}</a>`
    );
  });
}

/** 複製回答時把 [[筆記 N]] 標記拿掉，貼到別處才不會留一堆看不懂的記號 */
export function stripCitationMarks(md: string): string {
  return md.replace(/\s*(\[\[筆記\s*\d+\]\]|【筆記\s*\d+】)/g, "").trim();
}
