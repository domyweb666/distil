"use client";

import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type Draft, type DraftVersionItem } from "@/lib/api";
import { formatAgo } from "@/lib/time";

const TYPE_LABEL: Record<string, string> = {
  ai_generated: "AI 生成",
  user_edit: "編輯存檔",
  before_style_polish: "潤飾前備份",
  before_restore: "還原前備份",
  style_polished: "風格改寫成品",
  before_rewrite_pipeline: "改稿前原文",
  rewrite_stage: "改稿中繼站",
  rewrite_pipeline: "三站改稿成品",
};

/** 潤飾「成品」直接以風格名命名（如「多米風格」）；「潤飾前備份」是原稿，
 *  兩者分開存、分開命名，成品不會再被誤認或誤還原（2026-07-16 真實踩坑）。
 *  三站改稿的中繼站與成品直接用後端寫入的站名 label（如「第 1 站：古典風格」）。 */
function badgeLabel(v: DraftVersionItem): string {
  if (v.version_type === "style_polished" && v.label) return v.label;
  if ((v.version_type === "rewrite_stage" || v.version_type === "rewrite_pipeline") && v.label) return v.label;
  return TYPE_LABEL[v.version_type] ?? v.version_type;
}

/** 版本歷史側欄：列出草稿的所有快照，可預覽任一版並一鍵還原。
 *  還原走後端 restore（會先把當前內容存成 before_restore，所以還原也可再還原）。 */
export function VersionHistoryDialog({
  open,
  draftId,
  onClose,
  onRestored,
}: {
  open: boolean;
  draftId: string | null;
  onClose: () => void;
  onRestored: (updated: Draft) => void;
}) {
  const qc = useQueryClient();
  const [previewId, setPreviewId] = useState<string | null>(null);
  const [restoringId, setRestoringId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const { data: versions, isLoading } = useQuery({
    queryKey: ["draft-versions", draftId],
    queryFn: () => api.drafts.versions.list(draftId!),
    enabled: open && !!draftId,
    staleTime: 5_000,
  });

  const { data: preview } = useQuery({
    queryKey: ["draft-version", draftId, previewId],
    queryFn: () => api.drafts.versions.get(draftId!, previewId!),
    enabled: open && !!draftId && !!previewId,
    staleTime: 30_000,
  });

  if (!open || !draftId) return null;

  const handleRestore = async (v: DraftVersionItem) => {
    if (restoringId) return;
    setRestoringId(v.id);
    setError(null);
    try {
      const updated = await api.drafts.versions.restore(draftId, v.id);
      qc.invalidateQueries({ queryKey: ["draft-versions", draftId] });
      onRestored(updated);
      onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : "還原失敗");
    } finally {
      setRestoringId(null);
    }
  };

  return (
    <div
      className="fixed inset-0 z-[60] flex justify-end"
      style={{ background: "rgba(0,0,0,0.35)" }}
      onClick={onClose}
    >
      <div
        className="h-full w-full max-w-md flex flex-col"
        style={{ background: "var(--paper)", borderLeft: "1px solid var(--line)" }}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="px-5 py-4 hairline-b flex items-center gap-2">
          <span className="material-symbols-outlined" style={{ fontSize: 20, color: "var(--accent)" }}>history</span>
          <div className="font-medium" style={{ fontSize: 15, color: "var(--ink)" }}>版本歷史</div>
          <div className="text-[11px] ml-auto" style={{ color: "var(--ink-4)" }}>還原前會自動備份，可放心試</div>
          <button
            onClick={onClose}
            className="ml-1 w-7 h-7 flex items-center justify-center rounded-md hover:bg-black/5"
            style={{ color: "var(--ink-3)" }}
            title="關閉"
          >
            <span className="material-symbols-outlined" style={{ fontSize: 18 }}>close</span>
          </button>
        </div>

        {error && (
          <div className="mx-5 mt-3 rounded-lg px-3 py-2 text-[11.5px]" style={{ background: "var(--warn-soft, #fdecec)", color: "oklch(0.5 0.18 25)" }}>
            {error}
          </div>
        )}

        <div className="flex-1 overflow-y-auto px-3 py-3">
          {isLoading ? (
            <div className="text-[12.5px] py-8 text-center" style={{ color: "var(--ink-4)" }}>載入版本中⋯</div>
          ) : !versions || versions.length === 0 ? (
            <div className="text-[12.5px] py-8 text-center leading-relaxed" style={{ color: "var(--ink-3)" }}>
              還沒有版本紀錄。
              <br />
              AI 生成、編輯、潤飾、還原時都會自動留下可還原的快照。
            </div>
          ) : (
            <div className="flex flex-col gap-2">
              {versions.map((v) => {
                const opened = previewId === v.id;
                return (
                  <div
                    key={v.id}
                    className="rounded-xl overflow-hidden"
                    style={{ border: `1px solid ${opened ? "var(--accent)" : "var(--line)"}`, background: "var(--canvas-dim)" }}
                  >
                    <div className="flex items-center gap-2 px-3 py-2.5">
                      <span
                        className="chip shrink-0"
                        style={{ fontSize: 10.5, background: "var(--accent-soft)", color: "var(--accent)" }}
                        title={
                          v.version_type === "style_polished" && v.label
                            ? `用「${v.label}」改寫後的成品`
                            : v.version_type === "before_style_polish" && v.label
                              ? `用「${v.label}」改寫前的原文`
                              : undefined
                        }
                      >
                        {badgeLabel(v)}
                      </span>
                      <span className="text-[11.5px] truncate" style={{ color: "var(--ink-3)" }}>
                        {v.title || "（無標題）"}
                      </span>
                      <span className="text-[10.5px] ml-auto shrink-0" style={{ color: "var(--ink-4)" }}>
                        {formatAgo(v.created_at)}
                      </span>
                    </div>
                    <div className="flex items-center gap-2 px-3 pb-2.5">
                      <button
                        onClick={() => setPreviewId(opened ? null : v.id)}
                        className="text-[11.5px] px-2 py-1 rounded-md hover:bg-black/5"
                        style={{ color: "var(--ink-3)" }}
                      >
                        {opened ? "收起預覽" : "預覽"}
                      </button>
                      <div className="flex-1" />
                      <button
                        onClick={() => handleRestore(v)}
                        disabled={!!restoringId}
                        className="btn btn-ink text-[11.5px] px-2.5 py-1"
                        style={{ opacity: restoringId ? 0.6 : 1 }}
                      >
                        {restoringId === v.id ? "還原中…" : "還原此版"}
                      </button>
                    </div>
                    {opened && (
                      <div
                        className="px-3 py-2.5 hairline-t text-[11.5px] leading-relaxed whitespace-pre-wrap"
                        style={{ color: "var(--ink-2)", maxHeight: 260, overflow: "auto", background: "var(--paper)" }}
                      >
                        {preview?.content ? preview.content.slice(0, 2000) : "載入內容中⋯"}
                        {preview?.content && preview.content.length > 2000 && "\n\n⋯（僅顯示前段）"}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
