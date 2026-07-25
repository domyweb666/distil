"use client";

import { useRef, useState, useEffect, useCallback } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import JSZip from "jszip";
import { api } from "@/lib/api";

interface CaptureProps {
  onToast?: (msg: string, ok?: boolean) => void;
}

/** 首頁萬能輸入：打字、貼網址、拖檔案，全部同一個框。 */

const BULK_EXTS = new Set([".zip", ".enex", ".json", ".csv"]);
const TEXT_EXTS = new Set([".md", ".markdown", ".txt"]);
const SINGLE_UPLOAD_EXTS = new Set([".pdf", ".png", ".jpg", ".jpeg", ".webp", ".gif"]);

function extOf(name: string): string {
  const i = name.lastIndexOf(".");
  return i >= 0 ? name.slice(i).toLowerCase() : "";
}

/** 整段輸入就是一個網址（允許前後空白）才視為 URL 匯入 */
function asSingleUrl(text: string): string | null {
  const t = text.trim();
  if (!/^https?:\/\/\S+$/.test(t)) return null;
  return t;
}

function urlSourceType(url: string): string {
  return /(?:youtube\.com|youtu\.be)\//.test(url) ? "youtube" : "url";
}

export function Capture({ onToast }: CaptureProps) {
  const [val, setVal] = useState("");
  const [dragging, setDragging] = useState(false);
  const [importing, setImporting] = useState(false);
  const [expanded, setExpanded] = useState(false); // Google Keep 式：預設收合成一行，點開才展開
  const ref = useRef<HTMLTextAreaElement>(null);
  const qc = useQueryClient();

  // 收合條件：沒展開、沒內容、也沒在拖檔案時，縮成一行細條
  const collapsed = !expanded && !val.trim() && !dragging;

  const expand = () => {
    setExpanded(true);
    requestAnimationFrame(() => ref.current?.focus());
  };
  // 失焦時若沒打字就縮回去（有內容則保持展開，避免打到一半被收掉）
  const maybeCollapse = () => {
    if (!val.trim()) setExpanded(false);
  };

  // Auto-resize
  useEffect(() => {
    if (!ref.current) return;
    ref.current.style.height = "auto";
    ref.current.style.height =
      Math.max(96, Math.min(320, ref.current.scrollHeight)) + "px";
  }, [val]);

  const refreshNotes = useCallback(() => {
    qc.invalidateQueries({ queryKey: ["notes"] });
    qc.invalidateQueries({ queryKey: ["notes-stats"] });
  }, [qc]);

  const { mutate: createNote, isPending } = useMutation({
    mutationFn: (content: string) =>
      api.notes.create({ raw_content: content, source_type: "text" }),
    onSuccess: () => {
      setVal("");
      setExpanded(false);
      refreshNotes();
      onToast?.("已擷取，排入 AI 分析佇列", true);
    },
    onError: (e: Error) => onToast?.(e.message || "擷取失敗", false),
  });

  const { mutate: importUrl, isPending: urlPending } = useMutation({
    mutationFn: (url: string) => api.uploads.url(url, urlSourceType(url)),
    onSuccess: () => {
      setVal("");
      setExpanded(false);
      refreshNotes();
      onToast?.("網址已收下，AI 會抓取內容並分析", true);
    },
    onError: (e: Error) => onToast?.(e.message || "網址匯入失敗", false),
  });

  const submit = () => {
    const trimmed = val.trim();
    if (!trimmed || isPending || urlPending) return;
    const url = asSingleUrl(trimmed);
    if (url) importUrl(url);
    else createNote(trimmed);
  };

  /** 拖進來的檔案照類型分流：bulk 檔直送、純文字直接變筆記、PDF/圖片單檔上傳、其餘打包 zip 走批量 */
  const handleDroppedFiles = useCallback(
    async (files: FileList) => {
      setImporting(true);
      let okCount = 0;
      let failCount = 0;
      try {
        const leftovers: File[] = [];
        for (const file of Array.from(files)) {
          const ext = extOf(file.name);
          try {
            if (BULK_EXTS.has(ext)) {
              const res = await api.uploads.bulkImport(file, file.name);
              if (typeof res?.total_found === "number") okCount += res.imported;
              else failCount++;
            } else if (TEXT_EXTS.has(ext)) {
              const text = (await file.text()).trim();
              if (text) {
                await api.notes.create({ raw_content: text, source_type: "text" });
                okCount++;
              }
            } else if (SINGLE_UPLOAD_EXTS.has(ext)) {
              const res = await api.uploads.file(file);
              if (res?.id || res?.note_id) okCount++;
              else failCount++;
            } else {
              leftovers.push(file); // docx / rtf / html 等：打包 zip 交給批量匯入解析
            }
          } catch {
            failCount++;
          }
        }
        if (leftovers.length) {
          try {
            const zip = new JSZip();
            for (const f of leftovers) zip.file(f.name, f);
            const blob = await zip.generateAsync({ type: "blob" });
            const res = await api.uploads.bulkImport(blob, "capture-drop.zip");
            if (typeof res?.total_found === "number") okCount += res.imported;
            else failCount += leftovers.length;
          } catch {
            failCount += leftovers.length;
          }
        }
        refreshNotes();
        if (okCount > 0) onToast?.(`已匯入 ${okCount} 篇，排入 AI 分析佇列`, true);
        if (failCount > 0) onToast?.(`${failCount} 個檔案匯入失敗，可到「匯入」頁看明細`, false);
        if (okCount === 0 && failCount === 0) onToast?.("沒有找到可匯入的內容", false);
      } finally {
        setImporting(false);
      }
    },
    [onToast, refreshNotes]
  );

  const onKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
      e.preventDefault();
      submit();
    }
  };

  const busy = isPending || urlPending || importing;
  const isUrl = asSingleUrl(val) !== null;

  return (
    <div
      className="paper transition-[padding] duration-150"
      style={{
        padding: collapsed ? 0 : "24px 28px",
        outline: dragging ? "2px dashed var(--accent)" : "none",
        outlineOffset: -6,
      }}
      onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
      onDragLeave={() => setDragging(false)}
      onDrop={(e) => {
        e.preventDefault();
        setDragging(false);
        if (e.dataTransfer.files?.length) handleDroppedFiles(e.dataTransfer.files);
      }}
    >
      {collapsed ? (
        /* 收合狀態：一行細條，點一下才展開（Google Keep 式） */
        <button
          type="button"
          onClick={expand}
          className="w-full flex items-center gap-3 text-left"
          style={{ padding: "13px 20px", color: "var(--ink-4)" }}
        >
          <span className="material-symbols-outlined shrink-0" style={{ fontSize: 20 }}>edit_note</span>
          <span className="text-[14px] flex-1 truncate">放置想法、貼網址、拖檔案⋯</span>
          <span className="font-mono text-[11px] shrink-0">＋</span>
        </button>
      ) : (
        <>
          <textarea
            ref={ref}
            value={val}
            onChange={(e) => setVal(e.target.value)}
            onKeyDown={onKeyDown}
            onBlur={maybeCollapse}
            className="capture"
            placeholder={dragging ? "放開就匯入⋯" : "放置想法、貼網址、拖檔案⋯"}
            style={{ minHeight: 88 }}
          />
          <div className="flex items-center justify-between mt-4 pt-4 hairline-t">
            <span className="text-[12px] font-mono" style={{ color: "var(--ink-4)" }}>
              {importing ? "檔案匯入中⋯" : "文字、網址、PDF、Markdown、ZIP 都吃"}
            </span>
            <div className="flex items-center gap-3">
              <span className="font-mono text-[11px]" style={{ color: "var(--ink-4)" }}>
                ⌘ + ↵ 送出
              </span>
              <button
                type="button"
                onClick={submit}
                disabled={!val.trim() || busy}
                className="btn btn-ink"
                style={{ opacity: !val.trim() || busy ? 0.5 : 1 }}
              >
                <span className="material-symbols-outlined msf" style={{ fontSize: 16 }}>
                  {isUrl ? "link" : "auto_awesome"}
                </span>
                {busy ? "傳送中…" : isUrl ? "抓取網址" : "擷取並分析"}
              </button>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
