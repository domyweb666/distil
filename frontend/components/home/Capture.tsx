"use client";

import { useRef, useState, useEffect, useLayoutEffect, useCallback } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import JSZip from "jszip";
import { api } from "@/lib/api";
import { Icon } from "@/components/ui/Icon";
import { useModKey } from "@/lib/kbd";

interface CaptureProps {
  onToast?: (msg: string, ok?: boolean) => void;
  /** 格子裡有沒有字。有字時「種下」換成實心綠，頁上其他實心綠按鈕要讓開 */
  onFilledChange?: (filled: boolean) => void;
}

/**
 * 首頁萬能輸入：打字、貼網址、拖檔案、選檔案，全部同一個框。
 * 12/09 改版：平常收成一行 44px，點進去或打到多行才長高；進頁游標就在格子裡但不撐開，
 * Ctrl+N 從別頁跳來也直接落進格子。
 * textarea 上的 data-capture-input 是給別的頁面找這個框用的，不要拿掉。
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

export function Capture({ onToast, onFilledChange }: CaptureProps) {
  const [val, setVal] = useState("");
  const [dragging, setDragging] = useState(false);
  const [importing, setImporting] = useState(false);
  // 長高：使用者點進來、Ctrl+N 叫進來時才撐開；進頁時程式自己放的游標不算
  const [open, setOpen] = useState(false);
  const quietFocus = useRef(false);
  const ref = useRef<HTMLTextAreaElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const qc = useQueryClient();
  const mod = useModKey();

  // 進頁：撿回上次沒送出的字、游標直接進格子
  useEffect(() => {
    try {
      const saved = sessionStorage.getItem(DRAFT_KEY);
      if (saved) setVal(saved);
    } catch { /* 沒有 sessionStorage 就從空的開始 */ }
    quietFocus.current = true;
    ref.current?.focus();
    quietFocus.current = false;
  }, []);

  // 每打一個字就存；送出後清掉
  useEffect(() => {
    try {
      if (val) sessionStorage.setItem(DRAFT_KEY, val);
      else sessionStorage.removeItem(DRAFT_KEY);
    } catch { /* 存不了就只活在這一頁 */ }
  }, [val]);

  const filled = val.trim().length > 0;
  useEffect(() => { onFilledChange?.(filled); }, [filled, onFilledChange]);
  // 離開頁面時把「有字」收回，免得別的元件以為還要讓位
  useEffect(() => () => onFilledChange?.(false), [onFilledChange]);

  // Ctrl+N（AppShell 發出）：已經在收成頁時把游標放回格子；從別頁跳來的靠上面的 mount 聚焦
  useEffect(() => {
    const h = () => { ref.current?.focus(); setOpen(true); };
    window.addEventListener("sunji:capture", h);
    return () => window.removeEventListener("sunji:capture", h);
  }, []);

  // 自動長高：一行時剛好 44px 的框；撐開時至少三行，最多 320 再捲
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    const h = el.scrollHeight;
    el.style.height = Math.min(320, open ? Math.max(h, 88) : h) + "px";
  }, [val, open]);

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

  const onPickFiles = (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files;
    if (files?.length) handleDroppedFiles(files).finally(() => { e.target.value = ""; });
  };

  const onKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
      e.preventDefault();
      submit();
      return;
    }
    // Ctrl+N 由 AppShell 接手，它對已經有游標的格子呼叫 focus() 不會再觸發 onFocus，
    // 所以進頁時安靜放進來的游標要在這裡撐開。不擋事件，讓 AppShell 照常處理
    if ((e.metaKey || e.ctrlKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "n") {
      setOpen(true);
    }
  };

  const busy = isPending || urlPending || importing;
  const isUrl = asSingleUrl(val) !== null;

  return (
    <div
      className={`paper field harvest-capture${open ? " is-open" : ""}`}
      style={dragging ? { outline: "2px dashed var(--ap-accent)", outlineOffset: -4 } : undefined}
      // 拖檔時換虛線框；平常不寫 outline，讓 .field:focus-within 畫鍵盤／點擊焦點框
      // 焦點移到框裡的按鈕不算離開，不然按下去的瞬間框縮回去、按鈕跟著跑掉
      onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setOpen(false); }}
      onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
      // 游標滑過框裡的子元素也會觸發 dragleave；只有真的離開整個框才收虛線（審查 #50）
      onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDragging(false); }}
      onDrop={(e) => {
        e.preventDefault();
        setDragging(false);
        if (e.dataTransfer.files?.length) handleDroppedFiles(e.dataTransfer.files);
      }}
    >
      <Icon name="sprout" size={16} className="harvest-capture-icon" />
      <textarea
        ref={ref}
        data-capture-input
        rows={1}
        value={val}
        onChange={(e) => setVal(e.target.value)}
        onKeyDown={onKeyDown}
        onFocus={() => { if (!quietFocus.current) setOpen(true); }}
        onPointerDown={() => setOpen(true)}
        className="capture"
        aria-label="種下一則筆記"
        placeholder={dragging ? "放開就匯入⋯" : importing ? "檔案匯入中⋯" : "種一則新的：文字、網址、檔案都可以"}
      />
      <div
        className="harvest-capture-actions"
        // Mac 版（WKWebView）與 Safari 點按鈕不會把焦點交給按鈕，textarea 失焦時 relatedTarget 是 null，
        // 框會在放開滑鼠前縮回去、按鈕跟著跑掉而按不到。按下時不搶焦點，游標留在格子裡，click 照常觸發
        onMouseDown={(e) => e.preventDefault()}
      >
        <input
          ref={fileRef}
          type="file"
          multiple
          hidden
          onChange={onPickFiles}
          accept=".md,.markdown,.txt,.pdf,.png,.jpg,.jpeg,.webp,.gif,.zip,.enex,.json,.csv,.docx,.rtf,.html,.htm"
        />
        <button
          type="button"
          className="btn-icon"
          aria-label="選檔案匯入（PDF、Markdown、ZIP 等）"
          title="選檔案匯入"
          onClick={() => fileRef.current?.click()}
          disabled={busy}
        >
          <Icon name="upload_file" size={16} />
        </button>
        <span className="kbd harvest-capture-kbd">{mod}+Enter</span>
        <button
          type="button"
          onClick={submit}
          disabled={!val.trim() || busy}
          // 有字才是這一刻的主要動作，空的時候用淡綠，把實心綠讓給頁上別的主動作
          className={`btn ${val.trim() ? "btn-ink" : "btn-soft"}`}
        >
          <Icon name={isUrl ? "link" : "sprout"} size={16} />
          {busy ? "種下中⋯" : isUrl ? "種下網址" : "種下"}
        </button>
      </div>
    </div>
  );
}
