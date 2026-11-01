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

function UploadResult({ result }: { result: { ok: boolean; message: string; result?: ImportResult } }) {
  const [open, setOpen] = useState(false);
  const detail = result.result;
  // reason 代碼 → 中文標籤（用回傳明細自帶的 label 建表，找不到就顯示代碼）
  const labelMap: Record<string, string> = {};
  for (const d of [...(detail?.details ?? []), ...(detail?.warnings ?? [])]) labelMap[d.reason] = d.label;
  const reasons = detail ? Object.entries(detail.by_reason).filter(([, c]) => c > 0) : [];
  const hasDetail = !!detail && (reasons.length > 0 || (detail.warnings?.length ?? 0) > 0);

  return (
    <div
      className="rounded-xl px-4 py-3 text-[13px]"
      style={{
        background: result.ok ? "var(--accent-soft)" : "var(--danger-soft)",
        color: result.ok ? "var(--accent)" : "var(--danger-ink)",
        border: `1px solid ${result.ok ? "var(--accent)" : "var(--danger-line)"}`,
      }}
    >
      <div className="flex items-start gap-2.5">
        <Icon name={result.ok ? "check_circle" : "error"} className="shrink-0" filled style={{ fontSize: 16, marginTop: 1 }} />
        <span className="flex-1">{result.message}</span>
        {hasDetail && (
          <button
            onClick={() => setOpen((v) => !v)}
            className="shrink-0 font-mono text-[11px] underline underline-offset-2"
            style={{ color: "var(--ink-3)" }}
          >
            {open ? "收合" : "看明細"}
          </button>
        )}
      </div>

      {hasDetail && open && (
        <div className="mt-2.5 pl-[26px] space-y-2">
          {/* 各理由計數 */}
          <div className="flex flex-wrap gap-1.5">
            {reasons.map(([reason, count]) => (
              <span
                key={reason}
                className="chip text-[10px] px-2 py-0.5 rounded-full"
                style={{ background: "rgba(0,0,0,.04)", color: "var(--ink-2)" }}
              >
                {(labelMap[reason] ?? reason)} · {count}
              </span>
            ))}
          </div>
          {/* 逐項明細（前 30 筆） */}
          {detail!.details.length > 0 && (
            <ul className="space-y-0.5 font-mono text-[11px]" style={{ color: "var(--ink-3)" }}>
              {detail!.details.slice(0, 30).map((d, i) => (
                <li key={i} className="truncate">
                  · {d.name} — {d.label}{d.detail ? `（${d.detail}）` : ""}
                </li>
              ))}
              {detail!.details.length > 30 && (
                <li style={{ color: "var(--ink-4)" }}>⋯還有 {detail!.details.length - 30} 筆</li>
              )}
            </ul>
          )}
          {/* 已匯入但有示警（編碼可疑、大幅清洗、附件失敗） */}
          {(detail!.warnings?.length ?? 0) > 0 && (
            <div className="text-[11px]" style={{ color: "var(--danger-ink)" }}>
              ⚠ {detail!.warnings.length} 筆已匯入但有示警（{detail!.warnings.slice(0, 3).map((w) => w.label).join("、")}）
            </div>
          )}
        </div>
      )}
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
        borderLeft: `3px solid ${isJunk ? "var(--ink-4)" : isError ? "var(--danger)" : "var(--accent)"}`,
      }}
    >
      <div className="flex items-start gap-3">
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2 mb-1 flex-wrap">
            {isJunk && (
              <span className="chip text-[10px]" style={{ color: "var(--ink-4)" }}>已廢棄</span>
            )}
            {isError && (
              <span className="chip text-[10px]" style={{ color: "var(--danger)" }}>分析失敗</span>
            )}
            {!isJunk && !isError && (
              <span className="chip chip-accent text-[10px]">已分析</span>
            )}
            <span className="chip text-[10px]">{note.source_type}</span>
          </div>
          <p className="font-serif text-[13px] font-medium leading-snug">
            {note.title ?? "(未命名)"}
          </p>
          {note.summary && !isJunk && (
            <p className="font-mono text-[11px] mt-1 line-clamp-2" style={{ color: "var(--ink-3)" }}>
              {note.summary}
            </p>
          )}
          {isError && note.error_message && (
            <p className="font-mono text-[11px] mt-1 line-clamp-1" style={{ color: "var(--danger)" }}>
              {note.error_message}
            </p>
          )}
        </div>

        {confirming ? (
          <div className="flex items-center gap-1 shrink-0">
            <button
              onClick={() => del()}
              disabled={isPending}
              className="btn text-[11px] px-2 py-1 rounded-lg"
              style={{ background: "var(--danger)", color: "var(--accent-contrast)" }}
            >
              {isPending ? "刪除中⋯" : "確認刪除"}
            </button>
            <button
              onClick={() => setConfirming(false)}
              className="btn btn-ghost text-[11px] px-2 py-1"
            >
              取消
            </button>
          </div>
        ) : (
          <button
            onClick={() => setConfirming(true)}
            className="shrink-0 w-7 h-7 rounded-lg flex items-center justify-center ui-hover transition-colors"
            title="刪除此筆記"
            style={{ color: "var(--ink-4)" }}
          >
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
  const [results, setResults] = useState<{ ok: boolean; message: string; result?: ImportResult }[]>([]);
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
        if (s === "ready" || s === "linking_pending" || s === "error" || s === "junk") return false;
        return 5_000;
      },
      staleTime: 0,
    })),
  });

  const previewNotes = noteQueries.map((q) => q.data).filter(Boolean) as Note[];
  const analyzingCount = importedIds.length - previewNotes.filter((n) =>
    n.status === "ready" || n.status === "linking_pending" || n.status === "error" || n.status === "junk"
  ).length;
  const doneNotes = previewNotes.filter((n) =>
    n.status === "ready" || n.status === "linking_pending" || n.status === "error" || n.status === "junk"
  );
  const junkCount = doneNotes.filter((n) => n.status === "junk").length;

  const addResult = (r: { ok: boolean; message: string; result?: ImportResult }) =>
    setResults((prev) => [r, ...prev]);

  // Single-file upload (PDF, image, text, etc.)
  const uploadSingleFile = useCallback(
    async (file: File) => {
      setUploading(true);
      try {
        const res = await api.uploads.file(file);
        const noteId = res?.note_id ?? res?.id;
        if (noteId) {
          addResult({ ok: true, message: `✓ ${file.name} 已匯入，正在分析中` });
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
          const parts = [`提交 ${res.total_found}`, `匯入 ${res.imported}`];
          if (res.duplicates) parts.push(`重複 ${res.duplicates}`);
          if (res.skipped) parts.push(`略過 ${res.skipped}`);
          if (res.dropped) parts.push(`丟棄 ${res.dropped}`);
          if (res.attachments_saved) parts.push(`附件 ${res.attachments_saved}`);
          addResult({
            ok: res.imported > 0 || res.duplicates > 0,
            message: `${res.imported > 0 ? "✓" : "•"} ${label}：${parts.join("，")}`,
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
          addResult({ ok: true, message: `• 只匯入文字模式：已略過 ${skippedImages} 個圖片檔` });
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
            border: `2px dashed ${dragging ? "var(--accent)" : "var(--line)"}`,
            background: dragging ? "var(--accent-soft)" : undefined,
          }}
        >
          <Icon name={uploading ? "hourglass_top" : "upload_file"} className="mb-3"
            style={{ fontSize: 40, color: dragging ? "var(--accent)" : "var(--ink-4)" }} />
          <p className="font-serif" style={{ fontSize: 16, color: "var(--ink-2)" }}>
            {uploading ? "處理中⋯" : "拖曳或點擊選取檔案"}
          </p>
          <p className="text-[12px] mt-1" style={{ color: "var(--ink-4)" }}>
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
          className="btn btn-ghost mt-3 w-full rounded-xl text-[13px] py-2.5 flex items-center justify-center gap-2"
          style={{ border: "1px solid var(--line)", color: "var(--ink-3)" }}
        >
          <Icon name="folder_open" style={{ fontSize: 18 }} />
          選取整個資料夾（Obsidian · Logseq vault）
        </button>
        <label
          className="flex items-center gap-2 mt-2 px-1 text-[12px] cursor-pointer select-none"
          style={{ color: "var(--ink-3)" }}
        >
          <input
            type="checkbox"
            checked={textOnly}
            onChange={(e) => setTextOnly(e.target.checked)}
            className="accent-[var(--accent)]"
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
        className="rounded-xl px-4 py-3 text-[12px] leading-relaxed"
        style={{ background: "var(--accent-soft)", color: "var(--ink-3)" }}
      >
        <span style={{ color: "var(--ink-2)", fontWeight: 500 }}>支援格式：</span>
        {" "}Evernote（.enex）· Notion ZIP · Google Keep JSON · Apple Notes HTML ·
        Obsidian/Logseq vault（選資料夾）· Markdown / 純文字 / PDF / Word（.docx）/ RTF ·
        巢狀 ZIP · 圖片（自動 OCR）
      </div>

      {/* Results */}
      {results.length > 0 && (
        <div className="space-y-2">
          <div
            className="font-mono text-[10px] uppercase tracking-[0.18em] mb-2"
            style={{ color: "var(--ink-3)" }}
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
              className="font-mono text-[10px] uppercase tracking-[0.18em]"
              style={{ color: "var(--ink-3)" }}
            >
              匯入預覽
            </div>
            <div className="flex items-center gap-2">
              {analyzingCount > 0 && (
                <span className="flex items-center gap-1 font-mono text-[11px]" style={{ color: "var(--ink-4)" }}>
                  <span className="live-dot inline-block w-1.5 h-1.5 rounded-full shrink-0" style={{ background: "var(--accent)" }} />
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
                  className="btn btn-ghost text-[11px] px-2.5 py-1 rounded-lg"
                  style={{ color: "var(--danger)" }}
                >
                  刪除 {junkCount} 則廢棄
                </button>
              )}
              <button
                onClick={() => setImportedIds([])}
                className="btn btn-ghost text-[11px] px-2.5 py-1 rounded-lg"
                style={{ color: "var(--ink-4)" }}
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
                className="paper rounded-xl px-4 py-4 text-center font-mono text-[12px]"
                style={{ color: "var(--ink-4)" }}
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
