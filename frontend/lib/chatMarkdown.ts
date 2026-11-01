/**
 * 聊天（問知識庫）AI 回答的 Markdown 渲染。
 * GFM 開啟讓表格能渲染；[[筆記 N]]／【筆記 N】轉成帶 data-note-idx 的引用標記，
 * 點擊行為由訊息容器的 onClick 代理處理（N 為 1-based，對應 referenced_notes 順序）。
 */

import { marked } from "marked";

marked.setOptions({ async: false, gfm: true, breaks: true });

// 同一段文字只 parse 一次（審查 #57）：串流時整段對話跟著重畫，以前每則舊訊息每次都重跑 marked。
// 上限 200 則，滿了丟最早的。
const cache = new Map<string, string>();
const CACHE_MAX = 200;

/** useCache=false：串流中的那則（內容每 33 ms 變一次，存了只會把舊訊息擠掉） */
export function chatMarkdownToHtml(md: string, useCache = true): string {
  if (!md) return "";
  if (!useCache) return render(md);
  const hit = cache.get(md);
  if (hit !== undefined) return hit;
  const html = render(md);
  cache.set(md, html);
  if (cache.size > CACHE_MAX) cache.delete(cache.keys().next().value as string);
  return html;
}

function render(md: string): string {
  const html = marked.parse(md) as string;
  return html.replace(/\[\[筆記\s*(\d+)\]\]|【筆記\s*(\d+)】/g, (_m, a, b) => {
    const n = a ?? b;
    return `<a class="chat-note-ref" data-note-idx="${n}" title="點擊查看這則筆記">筆記 ${n}</a>`;
  });
}
