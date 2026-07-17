/**
 * 聊天（問知識庫）AI 回答的 Markdown 渲染。
 * GFM 開啟讓表格能渲染；[[筆記 N]]／【筆記 N】轉成帶 data-note-idx 的引用標記，
 * 點擊行為由訊息容器的 onClick 代理處理（N 為 1-based，對應 referenced_notes 順序）。
 */

import { marked } from "marked";

marked.setOptions({ async: false, gfm: true, breaks: true });

export function chatMarkdownToHtml(md: string): string {
  if (!md) return "";
  const html = marked.parse(md) as string;
  return html.replace(/\[\[筆記\s*(\d+)\]\]|【筆記\s*(\d+)】/g, (_m, a, b) => {
    const n = a ?? b;
    return `<a class="chat-note-ref" data-note-idx="${n}" title="點擊查看這則筆記">筆記 ${n}</a>`;
  });
}
