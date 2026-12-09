"use client";

import { useState, useRef, useCallback } from "react";
import { useQueryClient, useQueries, useMutation } from "@tanstack/react-query";
import { api, type Note, type ImportResult } from "@/lib/api";
import JSZip from "jszip";
import { Icon } from "@/components/ui/Icon";

const ACCEPT = ".zip,.enex,.json,.txt,.md,.markdown,.html,.htm,.csv,.pdf,.docx,.rtf,.png,.jpg,.jpeg,.webp,.gif";

// .json / .csv（Readwise 匯出）也是多筆匯入，交給 /import；否則會被單檔上傳的 415 擋掉
const BULK_EXTS = new Set([".zip", ".enex", ".json", ".csv"]);
// /uploads 單檔端點只收這些（PDF 解析與 OCR 在 process_upload）；
// 其餘檔案（.md/.docx/.rtf/.html⋯）它一律回 415，必須打包 zip 走 /import
const SINGLE_UPLOAD_EXTS = new Set([".pdf", ".png", ".jpg", ".jpeg", ".webp", ".gif"]);

// 後端 /import 一次最多吃 200MB（整包讀進記憶體），大 vault 的附件很容易超過，
// 所以資料夾匯入按累計原始大小切批：每批壓到 150MB 以下，留壓縮率與 zip 開銷的餘裕
const BATCH_LIMIT = 150 * 1024 * 1024;

// 「只匯入文字」模式要略過的副檔名（vault 裡的圖片多半是截圖附件，OCR 進來是孤立雜訊）
const IMAGE_EXTS = new Set([".png", ".jpg", ".jpeg", ".webp", ".gif"]);

function extOf(name: string): string {
  const i = name.lastIndexOf(".");
  return i >= 0 ? name.slice(i).toLowerCase() : "";
}

type ResultEntry = { ok: boolean; message: string; label?: string; result?: ImportResult };

/** 一則明細：檔名、原因、補充說明 */
function DetailList({ items, more }: { items: ImportResult["details"]; more: number }) {
  return (
    <ul className="space-y-0.5 text-xs" style={{ color: "var(--ap-text-2)" }}>
      {items.map((d, i) => (
        <li key={i} className="truncate" title={d.detail || undefined}>
          · {d.name}：{d.label}{d.detail ? `（${d.detail}）` : ""}
        </li>
      ))}
      {more > 0 && <li style={{ color: "var(--ap-text-3)" }}>⋯還有 {more} 則</li>}
    </ul>
  );
}

/** 批量匯入的結果摘要（12/09 改版）：新種下／重複略過／沒收進來 三格，後兩格點開看是哪幾則、為什麼 */
function ImportSummary({ label, result }: { label: string; result: ImportResult }) {
  const [open, setOpen] = useState<"dup" | "dropped" | null>(null);
  const notIn = result.skipped + result.dropped;
  const dupItems = result.details.filter((d) => d.reason === "duplicate");
  const dropItems = result.details.filter((d) => d.reason !== "duplicate");
  // 原因分組計數（不含重複）：用明細自帶的中文標籤，找不到就顯示代碼
  const labelMap: Record<string, string> = {};
  for (const d of [...result.details, ...(result.warnings ?? [])]) labelMap[d.reason] = d.label;
  const reasons = Object.entries(result.by_reason).filter(([r, c]) => c > 0 && r !== "duplicate");
  const warnings = result.warnings ?? [];
  const toggle = (k: "dup" | "dropped") => setOpen((v) => (v === k ? null : k));

  return (
    <div className="paper px-4 py-3">
      <div className="flex items-center gap-2 mb-2.5 text-sm">
        <Icon name={result.imported > 0 ? "check_circle" : "info"} size={16}
          style={{ color: result.imported > 0 ? "var(--ap-accent-text)" : "var(--ap-text-2)" }} />
        <span className="flex-1 min-w-0 truncate" style={{ color: "var(--ap-text)" }}>{label}</span>
        <span className="text-xs tabular-nums shrink-0" style={{ color: "var(--ap-text-2)" }}>
          共 {result.total_found.toLocaleString()} 則
          {result.attachments_saved > 0 ? `，附件 ${result.attachments_saved}` : ""}
        </span>
      </div>
      <div className="import-summary">
        <div className="import-summary-cell is-new">
          <span className="num">{result.imported.toLocaleString()}</span>
          <span className="lbl">新種下</span>
        </div>
        <button
          type="button"
          className="import-summary-cell"
          disabled={result.duplicates === 0}
          aria-expanded={open === "dup"}
          onClick={() => toggle("dup")}
        >
          <span className="num">{result.duplicates.toLocaleString()}</span>
          <span className="lbl">重複略過{result.duplicates > 0 ? (open === "dup" ? "・收起" : "・看是哪些") : ""}</span>
        </button>
        <button
          type="button"
          className={`import-summary-cell${notIn > 0 ? " is-dropped" : ""}`}
          disabled={notIn === 0}
          aria-expanded={open === "dropped"}
          onClick={() => toggle("dropped")}
        >
          <span className="num">{notIn.toLocaleString()}</span>
          <span className="lbl">沒收進來{notIn > 0 ? (open === "dropped" ? "・收起" : "・看原因") : ""}</span>
        </button>
      </div>

      {open === "dup" && (
        <div className="mt-2.5">
          <p className="text-xs mb-1.5" style={{ color: "var(--ap-text-2)" }}>筆記庫裡已經有一樣的內容或網址，這次沒有再種一次。</p>
          <DetailList items={dupItems.slice(0, 30)} more={Math.max(0, result.duplicates - Math.min(30, dupItems.length))} />
        </div>
      )}
      {open === "dropped" && (
        <div className="mt-2.5 space-y-2">
          <div className="flex flex-wrap gap-1.5">
            {reasons.map(([reason, count]) => (
              <span key={reason} className="chip">{labelMap[reason] ?? reason} · {count}</span>
            ))}
          </div>
          <DetailList items={dropItems.slice(0, 30)} more={Math.max(0, notIn - Math.min(30, dropItems.length))} />
        </div>
      )}
      {warnings.length > 0 && (
        <p className="text-xs mt-2.5" style={{ color: "var(--ap-warning)" }}>
          另有 {warnings.length} 則收進來了，但要你看一下：{Array.from(new Set(warnings.map((w) => w.label))).slice(0, 3).join("、")}
        </p>
      )}
    </div>
  );
}

function UploadResult({ result }: { result: ResultEntry }) {
  if (result.result) return <ImportSummary label={result.label ?? result.message} result={result.result} />;
  return (
    <div
      className="rounded-xl px-4 py-3 text-sm flex items-start gap-2.5"
      style={{
        background: result.ok ? "var(--ap-accent-bg)" : "var(--ap-danger-bg)",
        color: result.ok ? "var(--ap-accent-text)" : "var(--ap-danger)",
        border: `1px solid ${result.ok ? "var(--ap-accent)" : "var(--sj-danger-line)"}`,
      }}
    >
      <Icon name={result.ok ? "check_circle" : "error"} className="shrink-0" filled style={{ fontSize: 16, marginTop: 1 }} />
      <span className="flex-1">{result.message}</span>
    </div>
  );
}

// ─── ImportPreviewCard ────────────────────────────────────────────────────────

function ImportPreviewCard({
  note,
  onDelete,
}: {
  note: Note;
  onDelete: (id: string) => void;
}) {
  const qc = useQueryClient();
  const [confirming, setConfirming] = useState(false);

  const { mutate: del, isPending } = useMutation({
    mutationFn: () => api.notes.delete(note.id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["notes"] });
      qc.invalidateQueries({ queryKey: ["notes-stats"] });
      onDelete(note.id);
    },
  });

  const isJunk = note.status === "junk";
  const isError = note.status === "error";

  return (
    <div
      className="paper rounded-xl px-4 py-3"
      style={{
        borderLeft: `3px solid ${isJunk ? "var(--ap-text-3)" : isError ? "var(--ap-danger)" : "var(--ap-accent)"}`,
      }}
    >
      <div className="flex items-start gap-3">
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2 mb-1 flex-wrap">
            {isJunk && (
              <span className="chip text-xs" style={{ color: "var(--ap-text-2)" }}>已廢棄</span>
            )}
            {isError && (
              <span className="chip text-xs" style={{ color: "var(--ap-danger)" }}>分析失敗</span>
            )}
            {!isJunk && !isError && (
              <span className="chip chip-accent text-xs">已分析</span>
            )}
            <span className="chip text-xs">{note.source_type}</span>
          </div>
          <p className="text-sm font-medium leading-snug">
            {note.title ?? "(未命名)"}
          </p>
          {note.summary && !isJunk && (
            <p className="tabular-nums text-xs mt-1 line-clamp-2" style={{ color: "var(--ap-text-2)" }}>
              {note.summary}
            </p>
          )}
          {isError && note.error_message && (
            <p className="tabular-nums text-xs mt-1 line-clamp-1" style={{ color: "var(--ap-danger)" }}>
              {note.error_message}
            </p>
          )}
        </div>

        {confirming ? (
          <div className="flex items-center gap-1 shrink-0">
            <button
              onClick={() => del()}
              disabled={isPending}
              className="btn btn-danger btn-sm" >
              {isPending ? "刪除中⋯" : "確認刪除"}
            </button>
            <button
              onClick={() => setConfirming(false)}
              className="btn btn-ghost px-2 py-1"
            >
              取消
            </button>
          </div>
        ) : (
          <button
            onClick={() => setConfirming(true)}
            className="btn-icon btn-icon-sm"
            title="刪除此筆記" >
            <Icon name="delete_outline" style={{ fontSize: 16 }} />
          </button>
        )}
      </div>
    </div>
  );
}

// ─── ImportPanel ──────────────────────────────────────────────────────────────

export default function ImportPanel() {
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  // 資料夾匯入「只匯入文字」：略過圖片不打包、不 OCR。純文字 vault 是主要情境，預設開
  const [textOnly, setTextOnly] = useState(true);
  const [results, setResults] = useState<ResultEntry[]>([]);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const dirInputRef = useRef<HTMLInputElement>(null);
  const qc = useQueryClient();

  const [importedIds, setImportedIds] = useState<string[]>([]);
  const addImportedIds = (ids: string[]) =>
    setImportedIds((prev) => [...ids, ...prev.filter((x) => !ids.includes(x))].slice(0, 100));
  const removeImportedId = (id: string) =>
    setImportedIds((prev) => prev.filter((x) => x !== id));

  const noteQueries = useQueries({
    queries: importedIds.map((id) => ({
      queryKey: ["import-preview", id],
      queryFn: () => api.notes.get(id),
      refetchInterval: (query: { state: { data?: Note } }) => {
        const s = query.state.data?.status;
        if (s === "ready" || s === "linking_pending" || s === "error" || s === "junk" || s === "duplicate") return false;
        return 5_000;
      },
      staleTime: 0,
    })),
  });

  const previewNotes = noteQueries.map((q) => q.data).filter(Boolean) as Note[];
  const analyzingCount = importedIds.length - previewNotes.filter((n) =>
    n.status === "ready" || n.status === "linking_pending" || n.status === "error" || n.status === "junk" || n.status === "duplicate"
  ).length;
  const doneNotes = previewNotes.filter((n) =>
    n.status === "ready" || n.status === "linking_pending" || n.status === "error" || n.status === "junk" || n.status === "duplicate"
  );
  const junkCount = doneNotes.filter((n) => n.status === "junk").length;

  const addResult = (r: ResultEntry) =>
    setResults((prev) => [r, ...prev]);

  // Single-file upload (PDF, image, text, etc.)
  const uploadSingleFile = useCallback(
    async (file: File) => {
      setUploading(true);
      try {
        const res = await api.uploads.file(file);
        const noteId = res?.note_id ?? res?.id;
        if (noteId) {
          addResult({ ok: true, message: `${file.name} 種下了，正在分析` });
          addImportedIds([noteId]);
          qc.invalidateQueries({ queryKey: ["notes"] });
          qc.invalidateQueries({ queryKey: ["notes-stats"] });
        } else {
          addResult({ ok: false, message: res?.detail ?? `${file.name} 上傳失敗` });
        }
      } catch (e) {
        addResult({ ok: false, message: `${file.name}：${(e as Error).message}` });
      } finally {
        setUploading(false);
      }
    },
    [qc]
  );

  // Bulk import (ZIP / ENEX / packed directory)
  // uploadName 是實際送給 /import 的檔名（後端靠副檔名判斷格式），label 只管畫面顯示
  const uploadBulk = useCallback(
    async (blob: Blob, label: string, uploadName?: string) => {
      setUploading(true);
      try {
        const res = await api.uploads.bulkImport(blob, uploadName ?? label);
        if (res && typeof res.total_found === "number") {
          addResult({
            ok: res.imported > 0 || res.duplicates > 0,
            message: `${label}：新種下 ${res.imported}，重複略過 ${res.duplicates}，沒收進來 ${res.skipped + res.dropped}`,
            label,
            result: res,
          });
          if (res.note_ids.length) addImportedIds(res.note_ids);
          qc.invalidateQueries({ queryKey: ["notes"] });
          qc.invalidateQueries({ queryKey: ["notes-stats"] });
        } else if ((res as unknown as { detail?: string })?.detail) {
          addResult({ ok: false, message: (res as unknown as { detail: string }).detail });
        } else {
          addResult({ ok: false, message: `${label} 找不到可匯入的筆記` });
        }
      } catch (e) {
        addResult({ ok: false, message: `${label}：${(e as Error).message}` });
      } finally {
        setUploading(false);
      }
    },
    [qc]
  );

  const handleFiles = useCallback(
    async (files: FileList | null) => {
      if (!files?.length) return;
      const leftovers: File[] = [];
      for (const file of Array.from(files)) {
        const ext = extOf(file.name);
        if (BULK_EXTS.has(ext)) {
          await uploadBulk(file, file.name);
        } else if (SINGLE_UPLOAD_EXTS.has(ext)) {
          await uploadSingleFile(file);
        } else {
          leftovers.push(file);
        }
      }
      if (leftovers.length) {
        setUploading(true);
        try {
          const zip = new JSZip();
          for (const f of leftovers) zip.file(f.name, f);
          const blob = await zip.generateAsync({ type: "blob" });
          const label =
            leftovers.length === 1 ? leftovers[0].name : `${leftovers.length} 個檔案`;
          await uploadBulk(blob, label, "import-batch.zip");
        } catch (e) {
          addResult({ ok: false, message: `檔案打包失敗：${(e as Error).message}` });
        } finally {
          setUploading(false);
        }
      }
    },
    [uploadSingleFile, uploadBulk]
  );

  // Directory upload: pack all supported files into ZIPs and bulk import.
  const handleDirectory = useCallback(
    async (files: FileList | null) => {
      if (!files?.length) return;
      setUploading(true);
      try {
        const SUPPORTED = new Set([
          ".md", ".markdown", ".txt", ".html", ".htm", ".pdf", ".json", ".csv", ".docx", ".rtf",
          ".png", ".jpg", ".jpeg", ".webp", ".gif",
        ]);
        const accepted: { relPath: string; file: File }[] = [];
        const oversized: string[] = [];
        let skippedImages = 0;
        for (const file of Array.from(files)) {
          const relPath = file.webkitRelativePath || file.name;
          const segs = relPath.split("/");
          // 跳過隱藏資料夾（.obsidian/.git/.trash⋯）：Obsidian vault 的設定 json
          // 會被當成 Readwise 匯出解析，進來全是垃圾筆記
          if (segs.some((seg) => seg.startsWith("."))) continue;
          // Logseq 的設定資料夾叫 logseq/（沒有點），裡面 bak/ 放每頁的舊版備份 .md，
          // 不濾掉會整批匯成過期重複筆記。只看第一層以下，避免誤殺名叫 logseq 的 vault 根目錄
          if (segs.slice(1, -1).includes("logseq")) continue;
          const ext = extOf(file.name);
          if (!SUPPORTED.has(ext)) continue;
          if (textOnly && IMAGE_EXTS.has(ext)) {
            skippedImages++;
            continue;
          }
          // 單檔就超過上限的（通常是 PDF/圖片），單獨成批也塞不進後端，直接略過並回報
          if (file.size > BATCH_LIMIT) {
            oversized.push(relPath);
            continue;
          }
          accepted.push({ relPath, file });
        }
        if (skippedImages > 0) {
          addResult({ ok: true, message: `只匯入文字：略過了 ${skippedImages} 個圖片檔` });
        }
        if (oversized.length) {
          addResult({
            ok: false,
            message: `${oversized.length} 個檔案超過單檔上限（150MB）已略過：${oversized.slice(0, 3).join("、")}${oversized.length > 3 ? "⋯" : ""}`,
          });
        }
        if (accepted.length === 0) {
          if (!oversized.length) addResult({ ok: false, message: "資料夾中沒有找到可匯入的文字檔案" });
          return;
        }

        // 按累計原始大小切批
        const batches: { relPath: string; file: File }[][] = [];
        let cur: { relPath: string; file: File }[] = [];
        let curSize = 0;
        for (const item of accepted) {
          if (cur.length && curSize + item.file.size > BATCH_LIMIT) {
            batches.push(cur);
            cur = [];
            curSize = 0;
          }
          cur.push(item);
          curSize += item.file.size;
        }
        if (cur.length) batches.push(cur);

        const dirName = files[0].webkitRelativePath?.split("/")[0] || "folder";
        for (let i = 0; i < batches.length; i++) {
          const zip = new JSZip();
          for (const { relPath, file } of batches[i]) zip.file(relPath, file);
          const blob = await zip.generateAsync({ type: "blob" });
          const label =
            batches.length === 1
              ? `${dirName}（${batches[i].length} 個檔案）`
              : `${dirName}（第 ${i + 1}/${batches.length} 批，${batches[i].length} 個檔案）`;
          // 後端 /import 靠副檔名認格式，實際上傳檔名必須以 .zip 結尾（顯示名另計）
          await uploadBulk(blob, label, "import-folder.zip");
        }
      } catch (e) {
        addResult({ ok: false, message: `資料夾處理失敗：${(e as Error).message}` });
      } finally {
        setUploading(false);
      }
    },
    [uploadBulk, textOnly]
  );

  return (
    <div className="space-y-4">
      {/* File upload zone */}
      <div>
        <div
          onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
          // 游標滑過框裡的子元素也會觸發 dragleave；只有真的離開整個框才收虛線（審查 #50）
          onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDragging(false); }}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            handleFiles(e.dataTransfer.files);
          }}
          onClick={() => fileInputRef.current?.click()}
          className="paper rounded-2xl cursor-pointer transition-all flex flex-col items-center justify-center text-center"
          style={{
            height: 200,
            border: `2px dashed ${dragging ? "var(--ap-accent)" : "var(--ap-border)"}`,
            background: dragging ? "var(--ap-accent-bg)" : undefined,
          }}
        >
          <Icon name={uploading ? "hourglass_top" : "upload_file"} className="mb-3"
            style={{ fontSize: 40, color: dragging ? "var(--ap-accent-text)" : "var(--ap-text-3)" }} />
          <p className="" style={{ fontSize: "var(--fs-heading)", color: "var(--ap-text-body)" }}>
            {uploading ? "處理中⋯" : "拖曳或點擊選取檔案"}
          </p>
          <p className="text-sm mt-1" style={{ color: "var(--ap-text-2)" }}>
            ZIP · ENEX · JSON · MD · TXT · HTML · CSV · PDF · DOCX · RTF
          </p>
        </div>
        <input
          ref={fileInputRef}
          type="file"
          multiple
          accept={ACCEPT}
          className="hidden"
          onChange={(e) => handleFiles(e.target.files)}
        />

        {/* Directory upload button */}
        <button
          onClick={() => dirInputRef.current?.click()}
          disabled={uploading}
          className="btn btn-ghost mt-3 w-full rounded-xl py-2.5 flex items-center justify-center gap-2"
          style={{ border: "1px solid var(--ap-border)", color: "var(--ap-text-2)" }}
        >
          <Icon name="folder_open" style={{ fontSize: 18 }} />
          選取整個資料夾（Obsidian · Logseq vault）
        </button>
        <label
          className="flex items-center gap-2 mt-2 px-1 text-sm cursor-pointer select-none"
          style={{ color: "var(--ap-text-2)" }}
        >
          <input
            type="checkbox"
            checked={textOnly}
            onChange={(e) => setTextOnly(e.target.checked)}
            className="accent-[var(--ap-accent)]"
          />
          只匯入文字檔（略過圖片，不做 OCR）
        </label>
        <input
          ref={dirInputRef}
          type="file"
          multiple
          // @ts-expect-error webkitdirectory is not in standard TS types
          webkitdirectory=""
          className="hidden"
          onChange={(e) => handleDirectory(e.target.files)}
        />
      </div>

      {/* Source format hint */}
      <div
        className="rounded-xl px-4 py-3 text-sm leading-relaxed"
        style={{ background: "var(--ap-accent-bg)", color: "var(--ap-text-2)" }}
      >
        <span style={{ color: "var(--ap-text-body)", fontWeight: 500 }}>支援格式：</span>
        {" "}Evernote（.enex）· Notion ZIP · Google Keep JSON · Apple Notes HTML ·
        Obsidian/Logseq vault（選資料夾）· Markdown / 純文字 / PDF / Word（.docx）/ RTF ·
        巢狀 ZIP · 圖片（自動 OCR）
      </div>

      {/* Results */}
      {results.length > 0 && (
        <div className="space-y-2">
          <div
            className="tabular-nums text-xs mb-2"
            style={{ color: "var(--ap-text-2)" }}
          >
            匯入紀錄
          </div>
          {results.slice(0, 8).map((r, i) => (
            <UploadResult key={i} result={r} />
          ))}
        </div>
      )}

      {/* Import preview */}
      {importedIds.length > 0 && (
        <div className="pt-4">
          <div className="flex items-center justify-between mb-3">
            <div
              className="tabular-nums text-xs"
              style={{ color: "var(--ap-text-2)" }}
            >
              匯入預覽
            </div>
            <div className="flex items-center gap-2">
              {analyzingCount > 0 && (
                <span className="flex items-center gap-1 tabular-nums text-xs" style={{ color: "var(--ap-text-2)" }}>
                  <span className="live-dot inline-block w-1.5 h-1.5 rounded-full shrink-0" style={{ background: "var(--ap-accent)" }} />
                  {analyzingCount} 則分析中
                </span>
              )}
              {junkCount > 0 && (
                <button
                  onClick={() => {
                    const junkIds = doneNotes.filter((n) => n.status === "junk").map((n) => n.id);
                    api.notes.deleteBulk(junkIds).then(() => {
                      junkIds.forEach(removeImportedId);
                      qc.invalidateQueries({ queryKey: ["notes"] });
                      qc.invalidateQueries({ queryKey: ["notes-stats"] });
                    });
                  }}
                  className="btn btn-ghost px-2.5 py-1 rounded-lg"
                  style={{ color: "var(--ap-danger)" }}
                >
                  刪除 {junkCount} 則廢棄
                </button>
              )}
              <button
                onClick={() => setImportedIds([])}
                className="btn btn-ghost px-2.5 py-1 rounded-lg"
                style={{ color: "var(--ap-text-3)" }}
              >
                清除列表
              </button>
            </div>
          </div>

          <div className="space-y-2">
            {doneNotes.map((note) => (
              <ImportPreviewCard
                key={note.id}
                note={note}
                onDelete={removeImportedId}
              />
            ))}
            {analyzingCount > 0 && doneNotes.length === 0 && (
              <div
                className="paper rounded-xl px-4 py-4 text-center tabular-nums text-sm"
                style={{ color: "var(--ap-text-2)" }}
              >
                AI 分析中，完成後顯示預覽⋯
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
