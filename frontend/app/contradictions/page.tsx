"use client";

import { useState, useEffect } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { api, type DraftListItem } from "@/lib/api";
import { formatAgo } from "@/lib/time";
import { markdownToHtmlBody, splitDraftContent } from "@/lib/draftContent";
import { AnalysisDiagnostic } from "@/components/ui/AnalysisDiagnostic";

function confidenceColor(score: number) {
  if (score >= 0.75) return "oklch(0.56 0.16 38)";
  if (score >= 0.5) return "oklch(0.55 0.14 155)";
  return "var(--ink-3)";
}

/** Extract the "AI 推薦的直覺" section from body markdown (lines after a heading containing 建議/推薦/直覺/調和) */
function extractInsight(body: string): string {
  const lines = body.split("\n");
  let insightStart = -1;
  for (let i = 0; i < lines.length; i++) {
    if (/^#+\s.*(建議|推薦|直覺|調和|reconcil)/i.test(lines[i])) {
      insightStart = i + 1;
      break;
    }
  }
  if (insightStart < 0) return "";
  const insightLines: string[] = [];
  for (let i = insightStart; i < lines.length; i++) {
    if (/^#+/.test(lines[i])) break;
    insightLines.push(lines[i]);
  }
  return insightLines.join("\n").trim();
}

/** Extract the two conflicting viewpoint sections (before insight heading) */
function extractViewpoints(body: string): { a: string; b: string } {
  const lines = body.split("\n");
  let insightStart = lines.length;
  for (let i = 0; i < lines.length; i++) {
    if (/^#+\s.*(建議|推薦|直覺|調和|reconcil)/i.test(lines[i])) {
      insightStart = i;
      break;
    }
  }
  const viewBody = lines.slice(0, insightStart).join("\n");
  // Split at second h2/h3 heading
  const h2Matches = Array.from(viewBody.matchAll(/^#{2,3} .+/gm));
  if (h2Matches.length >= 2) {
    const cut = h2Matches[1].index!;
    return {
      a: viewBody.slice(0, cut).trim(),
      b: viewBody.slice(cut).trim(),
    };
  }
  return { a: viewBody, b: "" };
}

function ContraCard({
  draft,
  active,
  onClick,
}: {
  draft: DraftListItem;
  active: boolean;
  onClick: () => void;
}) {
  const pct = Math.round((draft.threshold_progress ?? 0) * 100);
  return (
    <button
      onClick={onClick}
      className="w-full text-left px-4 py-3.5 rounded-xl transition-all hover-lift"
      style={{
        background: active ? "var(--canvas-dim)" : "transparent",
        outline: active ? "1.5px solid var(--warn)" : "1.5px solid transparent",
        outlineOffset: -1.5,
      }}
    >
      <div className="flex items-center gap-1.5 mb-1.5 flex-wrap">
        <span className="chip chip-warn flex items-center gap-1" style={{ fontSize: 10 }}>
          <span className="material-symbols-outlined" style={{ fontSize: 11 }}>compare_arrows</span>
          矛盾
        </span>
        {draft.cluster_id && (
          <span className="chip" style={{ fontSize: 10 }}>{draft.cluster_id}</span>
        )}
        <span
          className="ml-auto font-mono text-[10px] font-semibold"
          style={{ color: confidenceColor(draft.threshold_progress ?? 0) }}
        >
          {pct}%
        </span>
      </div>
      <p className="font-serif font-medium text-[14px] leading-snug text-left line-clamp-2">
        {draft.title ?? "(未命名矛盾)"}
      </p>
      {draft.note_count > 0 && (
        <p className="font-mono text-[10px] mt-1" style={{ color: "var(--ink-4)" }}>
          筆記 {draft.note_count} 則 · {formatAgo(draft.updated_at)}
        </p>
      )}
    </button>
  );
}

export default function ContradictionsPage() {
  const [activeId, setActiveId] = useState<string | null>(null);
  const [showDeleteConfirm, setShowDeleteConfirm] = useState(false);
  const router = useRouter();
  const qc = useQueryClient();

  const { data: contras, isFetching } = useQuery({
    queryKey: ["drafts", "contradiction"],
    queryFn: () => api.drafts.listAll("contradiction"),
    staleTime: 30_000,
  });

  // Lazy-generate contradiction drafts when user opens this page (fire-and-forget)
  useEffect(() => {
    api.drafts.generateAnalysis().then(() => {
      qc.invalidateQueries({ queryKey: ["drafts", "contradiction"] });
    }).catch(() => { /* silently ignore */ });
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const { mutate: archiveDraft, isPending: isArchiving } = useMutation({
    mutationFn: (id: string) => api.drafts.update(id, { status: "archived" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["drafts", "contradiction"] });
      setActiveId(null);
    },
  });

  const { mutate: deleteDraft, isPending: isDeleting } = useMutation({
    mutationFn: (id: string) => api.drafts.delete(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["drafts", "contradiction"] });
      setActiveId(null);
      setShowDeleteConfirm(false);
    },
  });

  const list = (contras ?? []).filter((d) => d.status !== "archived");
  const active = list.find((d) => d.id === activeId) ?? list[0] ?? null;

  // 清單只帶 preview，全文從詳情端點抓
  const { data: activeDetail } = useQuery({
    queryKey: ["draft", active?.id ?? null],
    queryFn: () => api.drafts.get(active!.id),
    enabled: !!active,
    staleTime: 30_000,
  });

  const { bodyHtml, insightHtml, viewA, viewB } = (() => {
    if (!activeDetail?.content || activeDetail.id !== active?.id) {
      return { bodyHtml: "", insightHtml: "", viewA: "", viewB: "" };
    }
    const { body } = splitDraftContent(activeDetail.content);
    const insight = extractInsight(body);
    const { a, b } = extractViewpoints(body);
    return {
      bodyHtml: markdownToHtmlBody(body),
      insightHtml: insight ? markdownToHtmlBody(insight) : "",
      viewA: a ? markdownToHtmlBody(a) : "",
      viewB: b ? markdownToHtmlBody(b) : "",
    };
  })();

  const hasViewpoints = viewA && viewB;
  const pct = Math.round((active?.threshold_progress ?? 0) * 100);

  return (
    <div className="min-h-screen" style={{ background: "var(--canvas)" }}>
      {/* Header */}
      <div className="px-10 pt-8 pb-5">
        <div
          className="font-mono text-[10.5px] uppercase tracking-[0.18em] mb-1.5"
          style={{ color: "var(--ink-3)" }}
        >
          AI 偵測 · {list.length} 個矛盾觀點
        </div>
        <h1 className="font-serif" style={{ fontSize: 32, letterSpacing: "-0.01em" }}>
          筆記矛盾
        </h1>
      </div>

      {/* Analysis diagnostic */}
      <AnalysisDiagnostic scope="contradiction" />

      {/* Body */}
      {isFetching && list.length === 0 ? (
        <div className="px-10 grid grid-cols-3 gap-4">
          {Array.from({ length: 4 }).map((_, i) => (
            <div key={i} className="paper shimmer rounded-xl" style={{ height: 100 }} />
          ))}
        </div>
      ) : list.length === 0 ? (
        <div className="mx-10 paper p-14 text-center rounded-2xl" style={{ color: "var(--ink-3)" }}>
          <span
            className="material-symbols-outlined mb-4 block"
            style={{ fontSize: 40, color: "var(--warn)" }}
          >
            compare_arrows
          </span>
          <div className="font-serif" style={{ fontSize: 20 }}>尚未偵測到觀點矛盾</div>
          <div className="text-[13px] mt-2">AI 會在你的筆記中尋找對同一主題持相反觀點的段落。</div>
        </div>
      ) : (
        <div className="flex gap-0" style={{ alignItems: "flex-start" }}>
          {/* Left narrow list */}
          <div
            className="shrink-0 px-4 pb-10 overflow-y-auto"
            style={{ width: 300, maxHeight: "calc(100vh - 140px)", position: "sticky", top: 72 }}
          >
            <div className="space-y-1">
              {list.map((d) => (
                <ContraCard
                  key={d.id}
                  draft={d}
                  active={d.id === (active?.id ?? null)}
                  onClick={() => { setActiveId(d.id); setShowDeleteConfirm(false); }}
                />
              ))}
            </div>
          </div>

          {/* Right detail */}
          <div className="flex-1 px-6 pb-10">
            {active ? (
              <div
                className="paper rounded-2xl px-8 py-6 sticky top-[72px]"
                style={{ maxHeight: "calc(100vh - 100px)", overflowY: "auto" }}
              >
                {/* Meta row */}
                <div className="flex items-center gap-2 mb-4 flex-wrap">
                  <span className="chip chip-warn flex items-center gap-1">
                    <span className="material-symbols-outlined" style={{ fontSize: 11 }}>compare_arrows</span>
                    矛盾
                  </span>
                  {active.cluster_id && (
                    <span className="chip">{active.cluster_id}</span>
                  )}
                  <span
                    className="font-mono text-[11px] font-semibold"
                    style={{ color: confidenceColor(active.threshold_progress ?? 0) }}
                  >
                    可信度 {pct}%
                  </span>
                  <div
                    className="flex-1 rounded-full"
                    style={{ height: 4, background: "var(--canvas-dim)", minWidth: 60 }}
                  >
                    <div
                      className="rounded-full h-full transition-all"
                      style={{
                        width: `${pct}%`,
                        background: confidenceColor(active.threshold_progress ?? 0),
                      }}
                    />
                  </div>
                  <span className="font-mono text-[10px]" style={{ color: "var(--ink-4)" }}>
                    {formatAgo(active.updated_at)}
                  </span>
                </div>

                {/* Title */}
                <h2 className="font-serif font-medium mb-5" style={{ fontSize: 22, lineHeight: 1.3 }}>
                  {active.title ?? "(未命名矛盾)"}
                </h2>

                {/* Two-column conflicting viewpoints */}
                {hasViewpoints ? (
                  <div className="grid grid-cols-2 gap-4 mb-5">
                    <div
                      className="rounded-xl px-4 py-3"
                      style={{ background: "oklch(0.97 0.015 38)", border: "1px solid oklch(0.88 0.04 38)" }}
                    >
                      <div
                        className="font-mono text-[9.5px] uppercase tracking-widest mb-2"
                        style={{ color: "oklch(0.56 0.12 38)" }}
                      >
                        觀點 A
                      </div>
                      <article
                        className="font-serif text-[13px] leading-relaxed"
                        style={{ color: "var(--ink-2)" }}
                        dangerouslySetInnerHTML={{ __html: viewA }}
                      />
                    </div>
                    <div
                      className="rounded-xl px-4 py-3"
                      style={{ background: "oklch(0.97 0.015 270)", border: "1px solid oklch(0.88 0.04 270)" }}
                    >
                      <div
                        className="font-mono text-[9.5px] uppercase tracking-widest mb-2"
                        style={{ color: "oklch(0.5 0.12 270)" }}
                      >
                        觀點 B
                      </div>
                      <article
                        className="font-serif text-[13px] leading-relaxed"
                        style={{ color: "var(--ink-2)" }}
                        dangerouslySetInnerHTML={{ __html: viewB }}
                      />
                    </div>
                  </div>
                ) : (
                  /* Fallback: show full body */
                  <article
                    className="font-serif mb-5"
                    style={{ fontSize: 14.5, lineHeight: 1.85, color: "var(--ink-2)" }}
                    dangerouslySetInnerHTML={{ __html: bodyHtml }}
                  />
                )}

                {/* AI insight section */}
                {insightHtml && (
                  <div
                    className="rounded-xl px-5 py-4 mb-5"
                    style={{ background: "oklch(0.96 0.03 155)", border: "1px solid oklch(0.86 0.06 155)" }}
                  >
                    <div className="flex items-center gap-1.5 mb-2">
                      <span
                        className="material-symbols-outlined msf"
                        style={{ fontSize: 14, color: "oklch(0.45 0.14 155)" }}
                      >
                        auto_awesome
                      </span>
                      <span
                        className="font-mono text-[10px] uppercase tracking-widest font-semibold"
                        style={{ color: "oklch(0.45 0.14 155)" }}
                      >
                        AI 推薦的直覺
                      </span>
                    </div>
                    <article
                      className="font-serif text-[13.5px] leading-relaxed"
                      style={{ color: "oklch(0.35 0.08 155)" }}
                      dangerouslySetInnerHTML={{ __html: insightHtml }}
                    />
                  </div>
                )}

                {/* CTA buttons */}
                <div className="mt-6 pt-5 hairline-t space-y-2">
                  <a
                    href={`/chat?q=${encodeURIComponent(
                      `請幫我針對以下矛盾觀點生成一篇對照分析筆記，包含兩種觀點的優缺點與可能的調和方式：\n\n${active.title ?? ""}`
                    )}`}
                    className="btn btn-ink w-full justify-center"
                  >
                    <span className="material-symbols-outlined msf" style={{ fontSize: 15 }}>edit_note</span>
                    生成對照筆記
                  </a>
                  <button
                    onClick={() => archiveDraft(active.id)}
                    disabled={isArchiving}
                    className="btn btn-ghost w-full justify-center"
                  >
                    <span className="material-symbols-outlined" style={{ fontSize: 15 }}>check_circle</span>
                    {isArchiving ? "處理中…" : "標記為已解決"}
                  </button>
                  <a
                    href={`/chat?q=${encodeURIComponent(
                      `請幫我釐清以下矛盾觀點，給出深入分析與可能的調和方式：\n\n${active.title ?? ""}`
                    )}`}
                    className="btn btn-ghost w-full justify-center"
                    style={{ color: "var(--ink-3)" }}
                  >
                    <span className="material-symbols-outlined msf" style={{ fontSize: 15 }}>auto_awesome</span>
                    問 AI 釐清
                  </a>

                  {/* Delete */}
                  {showDeleteConfirm ? (
                    <div
                      className="rounded-xl px-4 py-3 flex items-center gap-3"
                      style={{ background: "oklch(0.97 0.02 25)" }}
                    >
                      <span className="text-[12.5px] flex-1" style={{ color: "oklch(0.45 0.18 25)" }}>
                        確定刪除此矛盾？
                      </span>
                      <button
                        onClick={() => deleteDraft(active.id)}
                        disabled={isDeleting}
                        className="btn"
                        style={{ background: "oklch(0.55 0.18 25)", color: "#fff", fontSize: 12 }}
                      >
                        {isDeleting ? "刪除中…" : "確定刪除"}
                      </button>
                      <button
                        onClick={() => setShowDeleteConfirm(false)}
                        className="btn btn-ghost"
                        style={{ fontSize: 12 }}
                      >
                        取消
                      </button>
                    </div>
                  ) : (
                    <button
                      onClick={() => setShowDeleteConfirm(true)}
                      className="w-full text-[11px] font-mono mt-1 py-1 rounded-lg hover:bg-black/5 transition-colors"
                      style={{ color: "var(--ink-4)" }}
                    >
                      刪除此矛盾
                    </button>
                  )}
                </div>
              </div>
            ) : null}
          </div>
        </div>
      )}
    </div>
  );
}
