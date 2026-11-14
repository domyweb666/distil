"use client";

import { useRef, useState, useEffect, useCallback } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import JSZip from "jszip";
import { api } from "@/lib/api";
import { Icon } from "@/components/ui/Icon";
import { useModKey } from "@/lib/kbd";

interface CaptureProps {
  onToast?: (msg: string, ok?: boolean) => void;
}

/**
 * 首頁萬能輸入：打字、貼網址、拖檔案，全部同一個框。
 * 格子是收成頁的主角（02-流程 方案 A）：預設展開、進頁即聚焦、Ctrl+N 從別頁跳來也直接落進格子。
 * 打到一半的字存 sessionStorage，換頁、F5、關掉重開（同一個視窗）都還在（審查 #24、#26）。
 */
const DRAFT_KEY = "sunji-capture-draft";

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
  const ref = useRef<HTMLTextAreaElement>(null);
  const qc = useQueryClient();
  const mod = useModKey();

  // 進頁：撿回上次沒送出的字、游標直接進格子
  useEffect(() => {
    try {
      const saved = sessionStorage.getItem(DRAFT_KEY);
      if (saved) setVal(saved);
    } catch { /* 沒有 sessionStorage 就從空的開始 */ }
    ref.current?.focus();
  }, []);

  // 每打一個字就存；送出後清掉
  useEffect(() => {
    try {
      if (val) sessionStorage.setItem(DRAFT_KEY, val);
      else sessionStorage.removeItem(DRAFT_KEY);
    } catch { /* 存不了就只活在這一頁 */ }
  }, [val]);

  // Ctrl+N（AppShell 發出）：已經在收成頁時把游標放回格子；從別頁跳來的靠上面的 mount 聚焦
  useEffect(() => {
    const h = () => ref.current?.focus();
    window.addEventListener("sunji:capture", h);
    return () => window.removeEventListener("sunji:capture", h);
  }, []);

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
      refreshNotes();
      onToast?.("種下了。分析好會自己長進主題", true);
    },
    onError: (e: Error) => onToast?.(e.message || "沒種成功，再按一次試試", false),
  });

  const { mutate: importUrl, isPending: urlPending } = useMutation({
    mutationFn: (url: string) => api.uploads.url(url, urlSourceType(url)),
    onSuccess: () => {
      setVal("");
      refreshNotes();
      onToast?.("網址種下了。讀完內容會自己長進主題", true);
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
        if (okCount > 0) onToast?.(`種下 ${okCount} 篇。分析好會自己長進主題`, true);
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
      className="paper field"
      style={{
        padding: "24px 28px",
        // 拖檔時換虛線框；平常不寫 outline，讓 .field:focus-within 畫鍵盤／點擊焦點框
        ...(dragging ? { outline: "2px dashed var(--ap-accent)", outlineOffset: -6 } : {}),
      }}
      onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
      // 游標滑過框裡的子元素也會觸發 dragleave；只有真的離開整個框才收虛線（審查 #50）
      onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDragging(false); }}
      onDrop={(e) => {
        e.preventDefault();
        setDragging(false);
        if (e.dataTransfer.files?.length) handleDroppedFiles(e.dataTransfer.files);
      }}
    >
          <textarea
            ref={ref}
            value={val}
            onChange={(e) => setVal(e.target.value)}
            onKeyDown={onKeyDown}
            className="capture"
            placeholder={dragging ? "放開就匯入⋯" : "放置想法、貼網址、拖檔案⋯"}
            style={{ minHeight: 88 }}
          />
          <div className="flex items-center justify-between mt-4 pt-4 hairline-t">
            <span className="text-sm tabular-nums" style={{ color: "var(--ap-text-3)" }}>
              {importing ? "檔案匯入中⋯" : "文字、網址、PDF、Markdown、ZIP 都吃"}
            </span>
            <div className="flex items-center gap-3">
              <span className="tabular-nums text-xs" style={{ color: "var(--ap-text-3)" }}>
                {mod}+Enter 送出
              </span>
              <button
                type="button"
                onClick={submit}
                disabled={!val.trim() || busy}
                className="btn btn-ink"
                style={{ opacity: !val.trim() || busy ? 0.5 : 1 }}
              >
                <Icon name={isUrl ? "link" : "auto_awesome"} filled style={{ fontSize: 16 }} />
                {busy ? "種下中⋯" : isUrl ? "種下網址" : "種下"}
              </button>
            </div>
          </div>
    </div>
  );
}
