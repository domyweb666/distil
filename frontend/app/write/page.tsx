"use client";

import { useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery } from "@tanstack/react-query";
import {
  api,
  type TopicWritingAngle,
  type TopicWritingExploreResult,
  type TopicWritingNote,
} from "@/lib/api";

// 後端 MAX_NOTES_IN_ARTICLE / MAX_SOURCE_CHARS 的前端鏡像：超過就先在這裡擋，
// 不讓使用者按下生成才吃 422 或被靜默截斷
const MAX_ARTICLE_NOTES = 20;
const MAX_SOURCE_CHARS = 10_000;

function Step({ number, label, active, done }: {
  number: number;
  label: string;
  active: boolean;
  done: boolean;
}) {
  return (
    <div className="flex items-center gap-2">
      <span
        className="w-6 h-6 rounded-full flex items-center justify-center font-mono text-[11px]"
        style={{
          background: active || done ? "var(--ink)" : "var(--canvas-dim)",
          color: active || done ? "var(--paper)" : "var(--ink-4)",
        }}
      >
        {done ? <span className="material-symbols-outlined msf" style={{ fontSize: 13 }}>check</span> : number}
      </span>
      <span className="text-[12.5px]" style={{ color: active ? "var(--ink)" : "var(--ink-4)" }}>
        {label}
      </span>
    </div>
  );
}

function NoteCard({ note, selected, recommended, disabled, onToggle }: {
  note: TopicWritingNote;
  selected: boolean;
  recommended: boolean;
  disabled: boolean;
  onToggle: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onToggle}
      disabled={disabled}
      className="w-full text-left rounded-xl p-3.5 transition-colors disabled:opacity-45"
      style={{
        background: selected ? "var(--accent-soft)" : "var(--canvas)",
        border: `1px solid ${selected ? "var(--accent)" : "var(--line)"}`,
      }}
    >
      <div className="flex items-start gap-2.5">
        <span
          className="material-symbols-outlined msf mt-0.5"
          style={{ fontSize: 17, color: selected ? "var(--accent)" : "var(--ink-4)" }}
        >
          {selected ? "check_box" : "check_box_outline_blank"}
        </span>
        <div className="min-w-0 flex-1">
          <div className="text-[13.5px] font-medium truncate" style={{ color: "var(--ink)" }}>
            {note.title}
          </div>
          <p className="text-[12px] mt-1 line-clamp-3" style={{ color: "var(--ink-3)", lineHeight: 1.65 }}>
            {note.summary || note.preview}
          </p>
          <div className="flex items-center gap-2 font-mono text-[10px] mt-2" style={{ color: "var(--ink-4)" }}>
            {recommended && (
              <span style={{ color: "var(--accent)" }}>這個角度的推薦</span>
            )}
            <span>命中 {note.matched_queries} 個搜尋方向</span>
          </div>
        </div>
      </div>
    </button>
  );
}

export default function TopicWritingPage() {
  const router = useRouter();
  const [topic, setTopic] = useState("");
  const [sourceText, setSourceText] = useState("");
  const [instructions, setInstructions] = useState("");
  const [result, setResult] = useState<TopicWritingExploreResult | null>(null);
  const [selectedAngle, setSelectedAngle] = useState<TopicWritingAngle | null>(null);
  const [selectedNoteIds, setSelectedNoteIds] = useState<Set<string>>(new Set());
  const [thesis, setThesis] = useState("");
  const [jobId, setJobId] = useState<string | null>(null);
  const [genError, setGenError] = useState<string | null>(null);

  const exploreMutation = useMutation({
    mutationFn: () => api.topicWriting.explore({ topic: topic.trim(), source_text: sourceText.trim() }),
    onSuccess: (data) => {
      setResult(data);
      setSelectedAngle(null);
      setSelectedNoteIds(new Set());
      setThesis("");
    },
  });

  // 入列即回：拿到 job_id 後靠 SSE + 輪詢等結果，HTTP 請求不再等整篇文章寫完
  const generateMutation = useMutation({
    mutationFn: () => api.topicWriting.generate({
      topic: topic.trim(),
      source_text: sourceText.trim(),
      angle_title: selectedAngle?.title ?? "",
      angle_thesis: thesis.trim(),
      note_ids: Array.from(selectedNoteIds),
      instructions: instructions.trim(),
    }),
    onSuccess: (data) => {
      setGenError(null);
      setJobId(data.job_id);
    },
  });

  // 主要通知路徑：全域 SSE 扇出的 window 事件（AppShell 唯一連線）
  useEffect(() => {
    if (!jobId) return;
    const onSse = (e: Event) => {
      const data = (e as CustomEvent).detail as Record<string, unknown> & { type: string };
      if (data.job_id !== jobId) return;
      if (data.type === "article_ready" && data.draft_id) {
        router.push(`/drafts#${data.draft_id}`);
      } else if (data.type === "topic_draft_failed") {
        setGenError(String(data.message || "文章生成失敗，請稍後再試"));
        setJobId(null);
      }
    };
    window.addEventListener("ainote:sse", onSse);
    return () => window.removeEventListener("ainote:sse", onSse);
  }, [jobId, router]);

  // 兜底路徑：SSE 斷線時每 15 秒輪詢一次 job 狀態
  useEffect(() => {
    if (!jobId) return;
    const timer = setInterval(async () => {
      try {
        const job = await api.topicWriting.jobStatus(jobId);
        if (job.status === "done" && job.draft_id) {
          router.push(`/drafts#${job.draft_id}`);
        } else if (job.status === "failed") {
          setGenError(job.error || "文章生成失敗，請稍後再試");
          setJobId(null);
        }
      } catch (err) {
        // 404 = 後端重啟、job 註冊表歸零；再輪詢也不會有結果
        if (err instanceof Error && err.message.includes("找不到這個生成任務")) {
          setGenError("後端已重啟，生成狀態遺失。請到草稿頁確認文章是否已生成。");
          setJobId(null);
        }
      }
    }, 15_000);
    return () => clearInterval(timer);
  }, [jobId, router]);

  const selectedNotes = useMemo(
    () => result?.notes.filter((note) => selectedNoteIds.has(note.id)) ?? [],
    [result, selectedNoteIds]
  );

  // 生成篇幅跟著設定頁的字數帶走（後端 prompt 用同一組數字），拿來估字數與等待時間
  const settingsQuery = useQuery({ queryKey: ["settings", "word-target"], queryFn: api.settings.get, staleTime: Infinity });
  const wordMin = settingsQuery.data?.draft_word_target_min ?? 3000;
  const wordMax = settingsQuery.data?.draft_word_target_max ?? 5000;
  // 粗估：生成速度大約每分鐘 1000–2000 字（claude CLI 實測），取保守區間
  const estMinLow = Math.max(1, Math.round(wordMin / 2000));
  const estMinHigh = Math.max(estMinLow + 1, Math.ceil(wordMax / 1000));

  const chooseAngle = (angle: TopicWritingAngle) => {
    setSelectedAngle(angle);
    // 用角度的推薦筆記預選；萬一 AI 沒回推薦（罕見），退而預選相關度最高的 8 則
    const preset = angle.note_ids.length > 0
      ? angle.note_ids
      : (result?.notes ?? []).slice(0, 8).map((note) => note.id);
    setSelectedNoteIds(new Set(preset.slice(0, MAX_ARTICLE_NOTES)));
    setThesis(angle.thesis);
  };

  const toggleNote = (id: string) => {
    setSelectedNoteIds((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else if (next.size < MAX_ARTICLE_NOTES) next.add(id);
      return next;
    });
  };

  const reset = () => {
    setResult(null);
    setSelectedAngle(null);
    setSelectedNoteIds(new Set());
    setThesis("");
    setInstructions("");
    setGenError(null);
    // 已入列的 job 不取消（後端會寫完並以全域 toast 通知），只停掉本頁追蹤，
    // 避免使用者換題目寫到一半被舊 job 完成強制跳轉
    setJobId(null);
  };

  // 候選池是「題目層級」共用的；推薦排最前，其餘照相關度原序
  const recommendedIds = useMemo(
    () => new Set(selectedAngle?.note_ids ?? []),
    [selectedAngle]
  );
  const orderedNotes = useMemo(() => {
    if (!result) return [];
    return [...result.notes].sort(
      (a, b) => Number(recommendedIds.has(b.id)) - Number(recommendedIds.has(a.id))
    );
  }, [result, recommendedIds]);

  const isGenerating = generateMutation.isPending || jobId !== null;

  const phase = !result ? 1 : selectedAngle ? 3 : 2;

  return (
    <div className="min-h-[calc(100vh-80px)] px-8 pb-16" style={{ background: "var(--canvas)" }}>
      <div className="max-w-[1040px] mx-auto">
        <header className="pt-7 pb-6 flex items-start justify-between gap-6">
          <div>
            <div className="font-mono text-[10.5px] uppercase tracking-[0.2em] mb-2" style={{ color: "var(--accent)" }}>
              Topic writing
            </div>
            <h1 className="font-serif text-[32px]" style={{ color: "var(--ink)", letterSpacing: "-0.02em" }}>
              主題寫作
            </h1>
            <p className="text-[13.5px] mt-2" style={{ color: "var(--ink-3)" }}>
              先提出你想寫的事，再從筆記庫裡找出真正能發展的角度。
            </p>
          </div>
          {result && (
            <button
              onClick={reset}
              className="flex items-center gap-1.5 px-3 py-2 rounded-xl text-[12px]"
              style={{ color: "var(--ink-3)", border: "1px solid var(--line)", background: "var(--paper)" }}
            >
              <span className="material-symbols-outlined" style={{ fontSize: 15 }}>restart_alt</span>
              換一個題目
            </button>
          )}
        </header>

        <div className="flex items-center gap-5 mb-6">
          <Step number={1} label="提出題目" active={phase === 1} done={phase > 1} />
          <div className="h-px w-10" style={{ background: "var(--line)" }} />
          <Step number={2} label="選擇角度" active={phase === 2} done={phase > 2} />
          <div className="h-px w-10" style={{ background: "var(--line)" }} />
          <Step number={3} label="整理素材" active={phase === 3} done={false} />
        </div>

        {!result && (
          <section className="rounded-2xl p-6" style={{ background: "var(--paper)", border: "1px solid var(--line)" }}>
            <label className="block text-[12px] font-medium mb-2" style={{ color: "var(--ink-2)" }}>
              你想寫什麼？
            </label>
            <textarea
              value={topic}
              onChange={(event) => setTopic(event.target.value)}
              rows={3}
              autoFocus
              placeholder="例如：AI 普及之後，真正稀缺的可能不是知識，而是判斷力"
              className="w-full rounded-xl px-4 py-3 resize-none outline-none text-[15px]"
              style={{ background: "var(--canvas-dim)", color: "var(--ink)", border: "1px solid var(--line)", lineHeight: 1.7 }}
            />

            <div className="mt-5 flex items-center gap-2 mb-2">
              <label className="text-[12px] font-medium" style={{ color: "var(--ink-2)" }}>外部材料</label>
              <span className="font-mono text-[10px]" style={{ color: "var(--ink-4)" }}>選填 · 不會自動存成筆記</span>
            </div>
            <textarea
              value={sourceText}
              onChange={(event) => setSourceText(event.target.value)}
              rows={7}
              maxLength={30_000}
              placeholder="可以貼新聞、文章片段、事件背景，或你剛看到的一段話……"
              className="w-full rounded-xl px-4 py-3 resize-y outline-none text-[13.5px]"
              style={{ background: "var(--canvas)", color: "var(--ink)", border: "1px solid var(--line)", lineHeight: 1.75 }}
            />
            {sourceText.length > MAX_SOURCE_CHARS && (
              <p className="mt-1.5 font-mono text-[10.5px]" style={{ color: "var(--ink-4)" }}>
                目前 {sourceText.length.toLocaleString()} 字，AI 只會使用前 {MAX_SOURCE_CHARS.toLocaleString()} 字。
              </p>
            )}

            {exploreMutation.error && (
              <p className="mt-3 text-[12px]" style={{ color: "oklch(0.52 0.18 25)" }}>
                {(exploreMutation.error as Error).message}
              </p>
            )}
            <div className="flex justify-end mt-5">
              <button
                disabled={!topic.trim() || exploreMutation.isPending}
                onClick={() => exploreMutation.mutate()}
                className="flex items-center gap-2 px-5 py-2.5 rounded-xl text-[13px] font-medium disabled:opacity-40"
                style={{ background: "var(--ink)", color: "var(--paper)" }}
              >
                <span className={`material-symbols-outlined ${exploreMutation.isPending ? "animate-spin" : ""}`} style={{ fontSize: 17 }}>
                  {exploreMutation.isPending ? "progress_activity" : "travel_explore"}
                </span>
                {exploreMutation.isPending ? "正在翻找筆記……" : "找出寫作角度"}
              </button>
            </div>
          </section>
        )}

        {result && !selectedAngle && (
          <section>
            <div className="flex items-end justify-between gap-5 mb-4">
              <div>
                <h2 className="font-serif text-[23px]" style={{ color: "var(--ink)" }}>可以從這幾個方向切入</h2>
                <p className="text-[12.5px] mt-1" style={{ color: "var(--ink-4)" }}>
                  搜尋到 {result.notes.length} 則相關筆記，整理成 {result.angles.length} 個角度。
                </p>
              </div>
              <div className="hidden md:flex flex-wrap justify-end gap-1.5 max-w-[480px]">
                {result.queries.map((query) => (
                  <span key={query} className="chip chip-accent" style={{ fontSize: 10 }}>{query}</span>
                ))}
              </div>
            </div>

            {result.angles.length === 0 ? (
              <div className="rounded-2xl p-8 text-center" style={{ background: "var(--paper)", border: "1px solid var(--line)" }}>
                <span className="material-symbols-outlined mb-2" style={{ fontSize: 28, color: "var(--ink-4)" }}>content_paste_search</span>
                <p className="text-[14px]" style={{ color: "var(--ink-2)" }}>這個題目暫時找不到足夠的相關筆記。</p>
                <p className="text-[12px] mt-1" style={{ color: "var(--ink-4)" }}>可以換個說法，或先補幾則相關材料。</p>
              </div>
            ) : (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                {result.angles.map((angle, index) => (
                  <button
                    key={angle.id}
                    onClick={() => chooseAngle(angle)}
                    className="text-left rounded-2xl p-5 transition-transform hover:-translate-y-0.5"
                    style={{ background: "var(--paper)", border: "1px solid var(--line)" }}
                  >
                    <div className="flex items-center justify-between mb-3">
                      <span className="font-mono text-[10px] uppercase tracking-[0.15em]" style={{ color: "var(--accent)" }}>Angle {index + 1}</span>
                      <span className="font-mono text-[10px]" style={{ color: "var(--ink-4)" }}>{angle.note_ids.length} 則筆記</span>
                    </div>
                    <h3 className="font-serif text-[19px]" style={{ color: "var(--ink)", lineHeight: 1.45 }}>{angle.title}</h3>
                    <p className="text-[13px] mt-2" style={{ color: "var(--ink-2)", lineHeight: 1.7 }}>{angle.thesis}</p>
                    {angle.rationale && (
                      <p className="text-[11.5px] mt-3 pt-3" style={{ color: "var(--ink-4)", lineHeight: 1.65, borderTop: "1px solid var(--line)" }}>
                        {angle.rationale}
                      </p>
                    )}
                    <div className="flex items-center gap-1 mt-4 text-[11px]" style={{ color: "var(--accent)" }}>
                      查看素材 <span className="material-symbols-outlined" style={{ fontSize: 14 }}>arrow_forward</span>
                    </div>
                  </button>
                ))}
              </div>
            )}
          </section>
        )}

        {result && selectedAngle && (
          <section className="grid grid-cols-1 lg:grid-cols-[360px_1fr] gap-5 items-start">
            <div className="rounded-2xl p-5 lg:sticky lg:top-[96px]" style={{ background: "var(--paper)", border: "1px solid var(--line)" }}>
              <button onClick={() => setSelectedAngle(null)} className="flex items-center gap-1 text-[11px] mb-4" style={{ color: "var(--ink-4)" }}>
                <span className="material-symbols-outlined" style={{ fontSize: 14 }}>arrow_back</span>重選角度
              </button>
              <h2 className="font-serif text-[22px]" style={{ color: "var(--ink)", lineHeight: 1.45 }}>{selectedAngle.title}</h2>

              <label className="block text-[11px] font-medium mt-5 mb-1.5" style={{ color: "var(--ink-3)" }}>核心主張</label>
              <textarea
                value={thesis}
                onChange={(event) => setThesis(event.target.value)}
                rows={5}
                className="w-full rounded-xl px-3 py-2.5 resize-y outline-none text-[12.5px]"
                style={{ background: "var(--canvas)", color: "var(--ink)", border: "1px solid var(--line)", lineHeight: 1.7 }}
              />
              <label className="block text-[11px] font-medium mt-4 mb-1.5" style={{ color: "var(--ink-3)" }}>補充要求</label>
              <textarea
                value={instructions}
                onChange={(event) => setInstructions(event.target.value)}
                rows={3}
                placeholder="例如：寫給一般讀者、不要太樂觀、從個人經驗開場……"
                className="w-full rounded-xl px-3 py-2.5 resize-y outline-none text-[12px]"
                style={{ background: "var(--canvas)", color: "var(--ink)", border: "1px solid var(--line)", lineHeight: 1.65 }}
              />

              {selectedAngle.gaps.length > 0 && (
                <div className="mt-4 rounded-xl p-3" style={{ background: "var(--canvas-dim)" }}>
                  <div className="font-mono text-[9.5px] uppercase tracking-[0.14em] mb-1.5" style={{ color: "var(--ink-4)" }}>材料缺口</div>
                  {selectedAngle.gaps.map((gap) => (
                    <div key={gap} className="text-[11px] flex gap-1.5 mt-1" style={{ color: "var(--ink-3)" }}><span>—</span><span>{gap}</span></div>
                  ))}
                </div>
              )}

              {(genError || generateMutation.error) && (
                <p className="mt-3 text-[11.5px]" style={{ color: "oklch(0.52 0.18 25)" }}>
                  {genError || (generateMutation.error as Error).message}
                </p>
              )}
              <button
                disabled={!thesis.trim() || selectedNoteIds.size === 0 || isGenerating}
                onClick={() => generateMutation.mutate()}
                className="w-full mt-5 flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl text-[13px] font-medium disabled:opacity-40"
                style={{ background: "var(--ink)", color: "var(--paper)" }}
              >
                <span className={`material-symbols-outlined ${isGenerating ? "animate-spin" : ""}`} style={{ fontSize: 16 }}>
                  {isGenerating ? "progress_activity" : "edit_note"}
                </span>
                {isGenerating ? "正在寫成文章……" : `用 ${selectedNoteIds.size} 則筆記寫成文章`}
              </button>
              <p className="mt-2.5 text-[11px]" style={{ color: "var(--ink-4)", lineHeight: 1.6 }}>
                成品約 {wordMin.toLocaleString()}–{wordMax.toLocaleString()} 字，通常需要 {estMinLow}–{estMinHigh} 分鐘。
                {isGenerating && "寫完會自動帶你到草稿；先去做別的事也行，完成時會跳通知。"}
              </p>
            </div>

            <div>
              <div className="mb-3">
                <h3 className="font-serif text-[20px]" style={{ color: "var(--ink)" }}>這篇文章的素材</h3>
                <p className="text-[11.5px] mt-1" style={{ color: "var(--ink-4)" }}>
                  這個角度的推薦筆記已先勾好、排在最前面；其餘是同題目搜到的候選，點卡片可加入或排除。
                  已選 {selectedNotes.length} / {MAX_ARTICLE_NOTES} 則。
                  {selectedNotes.length >= MAX_ARTICLE_NOTES && "（已達上限，先移除再加入其他筆記）"}
                </p>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
                {orderedNotes.map((note) => (
                  <NoteCard
                    key={note.id}
                    note={note}
                    selected={selectedNoteIds.has(note.id)}
                    recommended={recommendedIds.has(note.id)}
                    disabled={!selectedNoteIds.has(note.id) && selectedNoteIds.size >= MAX_ARTICLE_NOTES}
                    onToggle={() => toggleNote(note.id)}
                  />
                ))}
              </div>
            </div>
          </section>
        )}
      </div>
    </div>
  );
}
