/**
 * 草稿正文與「來源筆記」區塊拆分／合併（來源區塊移出編輯器時使用）。
 */

import { marked } from "marked";

marked.setOptions({ async: false, gfm: true, breaks: true });

export type DraftSourceItem = {
  refIndex: number;
  noteId: string;
  title: string;
  preview: string;
};

/** 將正文內的 [n] 轉成可點擊的錨點連結（對 Markdown 轉成的 HTML 或已儲存的 HTML 皆可） */
export function applyFootnoteLinks(html: string): string {
  if (!html) return "";
  return html.replace(
    /\[(\d+)\](?![(\]])/g,
    '<a href="#source-ref-$1" class="footnote-ref" data-footnote="$1" title="跳到來源筆記 $1">[$1]</a>'
  );
}

export function markdownToHtmlBody(md: string): string {
  if (!md) return "";
  if (md.trimStart().startsWith("<")) return applyFootnoteLinks(md);
  const html = marked.parse(md) as string;
  return applyFootnoteLinks(html);
}

/** 從完整草稿內容拆出正文與來源區（來源區以 --- + ## 來源筆記 或 HTML h2 為界） */
export function splitDraftContent(raw: string): { body: string; sourcesBlock: string } {
  if (!raw) return { body: "", sourcesBlock: "" };

  const mdParts = raw.split(/\n---\s*\n+\s*##\s*來源筆記\s*\n/i);
  if (mdParts.length >= 2) {
    return {
      body: mdParts[0].trimEnd(),
      sourcesBlock: `---\n\n## 來源筆記\n\n${mdParts.slice(1).join("").trimStart()}`,
    };
  }

  const h2Match = raw.match(/<h2[^>]*>\s*來源筆記\s*<\/h2>/i);
  if (h2Match && h2Match.index != null) {
    const idx = h2Match.index;
    return {
      body: raw.slice(0, idx).trimEnd(),
      sourcesBlock: raw.slice(idx).trimStart(),
    };
  }

  return { body: raw, sourcesBlock: "" };
}

export function joinDraftContent(bodyHtml: string, sourcesBlock: string): string {
  const b = (bodyHtml || "").trimEnd();
  const s = (sourcesBlock || "").trim();
  if (!s) return b;
  if (!b) return s;
  return `${b}\n\n${s}`;
}

/** 解析來源區 HTML，產生卡片資料 */
export function parseDraftSourceItems(sourcesBlock: string): DraftSourceItem[] {
  if (!sourcesBlock.trim()) return [];

  const afterHeading = sourcesBlock.replace(/^[\s\S]*?##\s*來源筆記\s*\n*/i, "").trim();
  if (!afterHeading) return [];

  const doc = new DOMParser().parseFromString(`<div id="draft-src-root">${afterHeading}</div>`, "text/html");
  const root = doc.getElementById("draft-src-root");
  if (!root) return [];

  const items: DraftSourceItem[] = [];
  root.querySelectorAll(".source-note-item, [id^='source-ref-']").forEach((el) => {
    const idAttr = el.getAttribute("id") || "";
    const m = idAttr.match(/^source-ref-(\d+)$/);
    const refIndex = m ? parseInt(m[1], 10) : items.length + 1;
    const noteId = el.getAttribute("data-note-id") || "";

    const head = el.querySelector(".source-note-head, p:first-of-type");
    const bq = el.querySelector("blockquote.source-note-preview, blockquote");
    const strong = el.querySelector("strong");

    let title = "";
    if (head?.textContent) {
      const t = head.textContent.replace(/\s+/g, " ").trim();
      const pipe = t.split(/[｜|]/);
      title = (pipe[1] || pipe[0] || "").replace(/^來源\s*\d+\s*/, "").trim() || `筆記 ${refIndex}`;
    } else if (strong?.textContent) {
      const line = (strong.parentElement?.textContent || el.textContent || "")
        .replace(/\s+/g, " ")
        .trim();
      const pipe = line.split(/[｜|]/);
      title = (pipe[1] || "").trim() || `筆記 ${refIndex}`;
    }

    let preview = (bq?.textContent || "").replace(/\s+/g, " ").trim();
    if (!preview) {
      const full = (el.textContent || "").replace(/\s+/g, " ").trim();
      preview = full.slice(0, 200);
    }

    items.push({ refIndex, noteId, title: title || `筆記 ${refIndex}`, preview });
  });

  return items.sort((a, b) => a.refIndex - b.refIndex);
}
