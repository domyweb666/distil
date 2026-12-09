"use client";

import { useEffect, useRef, useState, type CSSProperties } from "react";
import { api } from "@/lib/api";
import { Icon, type IconName } from "@/components/ui/Icon";
import { useEscape } from "@/lib/escapeStack";
import { toast } from "@/lib/toast";

// 匯出格式（瀏覽器下載，使用者自行拖到雲端；docx 拖進 Google Drive 會自動轉 Google Docs）
export const EXPORT_FORMATS = [
  { fmt: "docx", label: "Word（.docx）" },
  { fmt: "md", label: "Markdown（.md）" },
  { fmt: "txt", label: "純文字（.txt）" },
  { fmt: "html", label: "網頁（.html）" },
] as const;

/** 匯出格式連結清單，右鍵選單用；itemClassName/itemStyle 讓呼叫端保留自己的樣式。 */
export function ExportMenuItems({ draftId, itemClassName, itemStyle, iconSize = 15, onPick }: {
  draftId: string;
  itemClassName: string;
  itemStyle?: CSSProperties;
  iconSize?: number;
  onPick?: () => void;
}) {
  return (
    <>
      {EXPORT_FORMATS.map(({ fmt, label }) => (
        <a
          key={fmt}
          role="menuitem"
          href={api.drafts.exportUrl(draftId, fmt)}
          download
          className={itemClassName}
          style={itemStyle}
          onClick={onPick}
        >
          <Icon name="download" size={iconSize} />{label}
        </a>
      ))}
    </>
  );
}

/**
 * PDF：後端沒有 PDF 匯出，拿現成的網頁匯出塞進看不見的 iframe 叫出列印視窗，
 * 在列印視窗選「另存為 PDF」。srcdoc 的 iframe 跟本頁同源，才叫得動 print()。
 */
export async function printDraftAsPdf(draftId: string): Promise<void> {
  const res = await fetch(api.drafts.exportUrl(draftId, "html"));
  if (!res.ok) throw new Error(`匯出失敗（${res.status}）`);
  const html = await res.text();
  const frame = document.createElement("iframe");
  frame.setAttribute("aria-hidden", "true");
  frame.tabIndex = -1;
  frame.style.cssText = "position:fixed;right:0;bottom:0;width:0;height:0;border:0;visibility:hidden";
  const cleanup = () => window.setTimeout(() => frame.remove(), 1000);
  frame.onload = () => {
    const w = frame.contentWindow;
    if (!w) { frame.remove(); return; }
    w.addEventListener("afterprint", cleanup, { once: true });
    w.focus();
    w.print();
    // 有些環境 print() 不會觸發 afterprint；一分鐘後保底清掉
    window.setTimeout(() => frame.remove(), 60_000);
  };
  frame.srcdoc = html;
  document.body.appendChild(frame);
}

const PRIMARY: { key: "md" | "docx" | "pdf"; label: string; icon: IconName }[] = [
  { key: "md", label: "Markdown", icon: "description" },
  { key: "docx", label: "Word", icon: "article" },
  { key: "pdf", label: "PDF", icon: "picture_as_pdf" },
];

/** 工具列上的「匯出」下拉：常用三種在上面，純文字與網頁放下面。 */
export function ExportButton({ draftId }: { draftId: string }) {
  const [open, setOpen] = useState(false);
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const btnRef = useRef<HTMLButtonElement | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) setOpen(false);
    };
    window.addEventListener("mousedown", onDown);
    // 開了就把焦點放到第一項，鍵盤可以直接上下選
    menuRef.current?.querySelector<HTMLElement>("[role='menuitem']")?.focus();
    return () => window.removeEventListener("mousedown", onDown);
  }, [open]);
  useEscape(open, () => { setOpen(false); btnRef.current?.focus(); });

  const onMenuKey = (e: React.KeyboardEvent) => {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    e.preventDefault();
    const items = Array.from(menuRef.current?.querySelectorAll<HTMLElement>("[role='menuitem']") ?? []);
    const i = items.indexOf(document.activeElement as HTMLElement);
    const next = e.key === "ArrowDown" ? (i + 1) % items.length : (i - 1 + items.length) % items.length;
    items[next]?.focus();
  };

  const printPdf = async () => {
    setOpen(false);
    try {
      await printDraftAsPdf(draftId);
    } catch (e) {
      toast(e instanceof Error ? e.message : "匯出失敗", { tone: "info", key: "drafts" });
    }
  };

  return (
    <div className="relative shrink-0" ref={wrapRef}>
      <button
        ref={btnRef}
        onClick={() => setOpen((v) => !v)}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label="匯出"
        className="btn btn-ghost"
        title="匯出這篇：Markdown、Word、PDF"
      >
        <Icon name="download" size={16} />
        <span className="art-tb-label">匯出</span>
        <Icon name="expand_more" size={14} />
      </button>
      {open && (
        <div className="absolute right-0 top-full pt-1" style={{ zIndex: "var(--z-dropdown)" }}>
          <div ref={menuRef} role="menu" aria-label="匯出格式" className="menu pop-in" style={{ width: 220, transformOrigin: "top right" }} onKeyDown={onMenuKey}>
            {PRIMARY.map(({ key, label, icon }) =>
              key === "pdf" ? (
                <button key={key} role="menuitem" className="menu-item" onClick={() => void printPdf()}>
                  <Icon name={icon} size={16} />
                  {label}
                  <span className="art-menu-hint">用列印存檔</span>
                </button>
              ) : (
                // 跟右鍵選單的匯出同一條路：瀏覽器直接下載
                <a
                  key={key}
                  role="menuitem"
                  href={api.drafts.exportUrl(draftId, key)}
                  download
                  className="menu-item"
                  onClick={() => setOpen(false)}
                >
                  <Icon name={icon} size={16} />{label}
                </a>
              )
            )}
            <div className="menu-divider" />
            <div className="menu-label">其他格式</div>
            {EXPORT_FORMATS.filter((f) => f.fmt === "txt" || f.fmt === "html").map(({ fmt, label }) => (
              <a
                key={fmt}
                role="menuitem"
                href={api.drafts.exportUrl(draftId, fmt)}
                download
                className="menu-item"
                onClick={() => setOpen(false)}
              >
                <Icon name="download" size={16} />{label}
              </a>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
