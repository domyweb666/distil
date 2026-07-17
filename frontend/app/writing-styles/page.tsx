"use client";

import { useState, useEffect, useRef, useMemo } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api, type WritingStyle } from "@/lib/api";
import { formatAgo } from "@/lib/time";

function readinessColor(pct: number): string {
  if (pct >= 80) return "oklch(0.56 0.16 38)";
  if (pct >= 50) return "oklch(0.55 0.14 155)";
  return "var(--ink-3)";
}

function StyleListItem({
  s, active, onClick,
}: {
  s: WritingStyle;
  active: boolean;
  onClick: () => void;
}) {
  const pct = Math.round(s.readiness);
  return (
    <button
      onClick={onClick}
      className="w-full text-left px-3 py-3 rounded-xl transition-all"
      style={{
        background: active ? "var(--canvas-dim)" : "transparent",
        outline: active ? "1.5px solid var(--accent)" : "1.5px solid transparent",
        outlineOffset: -1.5,
      }}
    >
      <div className="flex items-center gap-1.5 mb-1">
        <span className="font-medium" style={{ fontSize: 13.5, color: "var(--ink)" }}>
          {s.name || "(未命名風格)"}
        </span>
        <span className="font-mono text-[10px] ml-auto font-semibold" style={{ color: readinessColor(pct) }}>
          {pct}%
        </span>
      </div>
      <div className="font-mono text-[10px]" style={{ color: "var(--ink-4)" }}>
        {s.sample_char_count} 字樣本
        {s.style_profile ? " · 已訓練" : " · 未訓練"}
        {" · "}{formatAgo(s.updated_at)}
      </div>
    </button>
  );
}

export default function WritingStylesPage() {
  const qc = useQueryClient();
  const { data: styles } = useQuery({
    queryKey: ["writing-styles"],
    queryFn: () => api.writingStyles.list(),
    staleTime: 15_000,
  });

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const selected = useMemo(
    () => (styles ?? []).find((s) => s.id === selectedId) ?? null,
    [styles, selectedId],
  );

  // 未選時預設選第一個
  useEffect(() => {
    if (!selectedId && styles && styles.length > 0) setSelectedId(styles[0].id);
  }, [styles, selectedId]);

  // 本地編輯緩衝：name / sample / 使用者固定規則
  const [nameInput, setNameInput] = useState("");
  const [sampleInput, setSampleInput] = useState("");
  const [rulesInput, setRulesInput] = useState("");
  const loadedIdRef = useRef<string | null>(null);
  useEffect(() => {
    if (selected && loadedIdRef.current !== selected.id) {
      setNameInput(selected.name ?? "");
      setSampleInput(selected.sample_text ?? "");
      setRulesInput((selected.user_rules ?? []).join("\n"));
      loadedIdRef.current = selected.id;
    }
  }, [selected]);
  // 選中風格被 refetch（例如訓練完）時，若使用者沒改樣本，同步最新樣本
  const dirtySample = selected ? sampleInput !== (selected.sample_text ?? "") : false;

  const fileRef = useRef<HTMLInputElement>(null);
  const [toast, setToast] = useState<string | null>(null);
  const flash = (m: string) => { setToast(m); setTimeout(() => setToast(null), 4000); };

  const { mutate: createStyle } = useMutation({
    mutationFn: () => api.writingStyles.create({}),
    onSuccess: (s) => {
      qc.invalidateQueries({ queryKey: ["writing-styles"] });
      setSelectedId(s.id);
      loadedIdRef.current = null;
    },
  });

  const { mutate: saveName } = useMutation({
    mutationFn: (name: string) => api.writingStyles.update(selected!.id, { name }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["writing-styles"] }),
  });

  const { mutate: saveRules } = useMutation({
    mutationFn: (value: string) => api.writingStyles.update(selected!.id, {
      user_rules: value.split("\n").map((rule) => rule.trim()).filter(Boolean),
    }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["writing-styles"] });
      flash("固定規則已儲存");
    },
  });

  // 訓練改背景 job（一次要跑 2–3 分鐘）：入列即回，SSE 通知結果、輪詢兜底
  const [trainJobId, setTrainJobId] = useState<string | null>(null);

  // 儲存樣本 + 訓練（train 讀後端已存樣本，所以先存再訓練）
  const { mutate: saveAndTrain, isPending: enqueuing } = useMutation({
    mutationFn: async () => {
      await api.writingStyles.update(selected!.id, {
        name: nameInput.trim() || null,
        sample_text: sampleInput,
        user_rules: rulesInput.split("\n").map((rule) => rule.trim()).filter(Boolean),
      });
      return api.writingStyles.train(selected!.id);
    },
    onSuccess: (job) => {
      qc.invalidateQueries({ queryKey: ["writing-styles"] });
      setTrainJobId(job.job_id);
    },
    onError: (e) => flash(e instanceof Error ? e.message : "訓練失敗"),
  });
  const training = enqueuing || trainJobId !== null;

  // 訓練結果：SSE 即時通知（AppShell 全域連線轉發成 window 事件）
  useEffect(() => {
    if (!trainJobId) return;
    const onSse = (e: Event) => {
      const ev = (e as CustomEvent).detail as Record<string, unknown> & { type: string };
      if (ev.job_id !== trainJobId) return;
      if (ev.type === "style_train_done") {
        setTrainJobId(null);
        qc.invalidateQueries({ queryKey: ["writing-styles"] });
        flash(`訓練完成，抓到 ${Math.round(Number(ev.readiness) || 0)}%`);
      } else if (ev.type === "style_train_failed") {
        setTrainJobId(null);
        flash((ev.message as string) || "風格訓練失敗");
      }
    };
    window.addEventListener("ainote:sse", onSse);
    return () => window.removeEventListener("ainote:sse", onSse);
  }, [trainJobId, qc]);

  // SSE 漏接的兜底：每 5 秒輪詢一次 job 狀態
  useEffect(() => {
    if (!trainJobId) return;
    const timer = setInterval(async () => {
      try {
        const job = await api.writingStyles.trainJobStatus(trainJobId);
        if (job.status === "done") {
          setTrainJobId(null);
          qc.invalidateQueries({ queryKey: ["writing-styles"] });
          flash(`訓練完成，抓到 ${Math.round(job.readiness ?? 0)}%`);
        } else if (job.status === "failed") {
          setTrainJobId(null);
          flash(job.error || "風格訓練失敗");
        }
      } catch {
        // 404＝後端重啟、job 註冊表歸零；別讓按鈕永遠卡在訓練中
        setTrainJobId(null);
        flash("訓練任務中斷（後端可能重啟過），請再按一次");
      }
    }, 5000);
    return () => clearInterval(timer);
  }, [trainJobId, qc]);

  const { mutate: deleteStyle } = useMutation({
    mutationFn: (id: string) => api.writingStyles.delete(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["writing-styles"] });
      setSelectedId(null);
      loadedIdRef.current = null;
    },
  });

  async function onPickFile(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    const text = await file.text();
    setSampleInput((prev) => (prev.trim() ? `${prev}\n\n---\n\n${text}` : text));
  }

  const list = styles ?? [];
  const profile = selected?.style_profile ?? null;
  const readinessPct = Math.round(selected?.readiness ?? 0);

  return (
    <div className="min-h-screen" style={{ background: "var(--canvas)" }}>
      {/* Header */}
      <div className="px-10 pt-8 pb-5 flex items-end gap-4">
        <div>
          <div className="font-mono text-[10.5px] uppercase tracking-[0.18em] mb-1.5" style={{ color: "var(--ink-3)" }}>
            訓練你的聲音 · {list.length} 個風格
          </div>
          <h1 className="font-serif" style={{ fontSize: 32, letterSpacing: "-0.01em" }}>寫作風格</h1>
        </div>
        <div className="flex-1" />
        <button onClick={() => createStyle()} className="btn btn-ink shrink-0" style={{ fontSize: 12.5 }}>
          <span className="material-symbols-outlined msf" style={{ fontSize: 15 }}>add</span>
          新增風格
        </button>
      </div>

      {toast && (
        <div className="mx-10 mb-3 px-4 py-2 rounded-xl text-[12.5px]"
          style={{ background: "var(--accent-soft)", color: "var(--accent)" }}>
          {toast}
        </div>
      )}

      {list.length === 0 ? (
        <div className="mx-10 paper p-14 text-center rounded-2xl" style={{ color: "var(--ink-3)" }}>
          <span className="material-symbols-outlined mb-4 block" style={{ fontSize: 40, color: "var(--accent)" }}>brush</span>
          <div className="font-serif" style={{ fontSize: 20 }}>還沒有任何風格</div>
          <div className="text-[13px] mt-2 leading-relaxed">
            貼上你自己寫的幾篇文稿，AI 會抓出你的用詞、句式與語氣，<br />
            之後就能在草稿一鍵改寫成你的聲音。
          </div>
          <button onClick={() => createStyle()} className="btn btn-ink mt-5" style={{ fontSize: 12.5 }}>
            <span className="material-symbols-outlined msf" style={{ fontSize: 15 }}>add</span>建立第一個風格
          </button>
        </div>
      ) : (
        <div className="flex gap-0" style={{ alignItems: "flex-start" }}>
          {/* Left list */}
          <div className="shrink-0 px-4 pb-10 overflow-y-auto"
            style={{ width: 280, maxHeight: "calc(100vh - 160px)", position: "sticky", top: 72 }}>
            <div className="space-y-1">
              {list.map((s) => (
                <StyleListItem key={s.id} s={s} active={s.id === selectedId} onClick={() => setSelectedId(s.id)} />
              ))}
            </div>
          </div>

          {/* Right detail */}
          <div className="flex-1 px-6 pb-16" style={{ maxWidth: 760 }}>
            {!selected ? (
              <div className="paper p-10 rounded-2xl text-center text-[13px]" style={{ color: "var(--ink-3)" }}>
                選一個風格，或新增一個。
              </div>
            ) : (
              <div className="space-y-5">
                {/* 名稱 */}
                <div className="paper rounded-2xl px-6 py-5">
                  <label className="font-mono text-[10.5px] uppercase tracking-[0.14em] block mb-2" style={{ color: "var(--ink-3)" }}>
                    風格名稱
                  </label>
                  <input
                    value={nameInput}
                    onChange={(e) => setNameInput(e.target.value)}
                    onBlur={() => { if (selected && nameInput.trim() !== (selected.name ?? "")) saveName(nameInput.trim()); }}
                    placeholder="例如：我的部落格聲音、Threads 短文口吻"
                    className="w-full bg-transparent outline-none font-serif"
                    style={{ fontSize: 20, color: "var(--ink)", borderBottom: "1px solid var(--line-2)", paddingBottom: 6 }}
                  />
                  <div className="text-[11px] mt-2" style={{ color: "var(--ink-4)" }}>
                    命名後這個風格才會出現在草稿的「風格潤飾」選單。
                  </div>
                </div>

                {/* 使用者明訂的規則不交給 AI 猜，改寫時優先套用 */}
                <div className="paper rounded-2xl px-6 py-5">
                  <label className="font-mono text-[10.5px] uppercase tracking-[0.14em] block mb-2" style={{ color: "var(--ink-3)" }}>
                    固定規則
                  </label>
                  <textarea
                    value={rulesInput}
                    onChange={(e) => setRulesInput(e.target.value)}
                    // 只在內容真的變了才存，避免點進點出就發 PATCH
                    onBlur={() => {
                      if (selected && rulesInput.trim() !== (selected.user_rules ?? []).join("\n")) saveRules(rulesInput);
                    }}
                    placeholder={"每行一條，例如：\n不用破折號\n不要用「值得注意的是」\n結尾不要硬下金句"}
                    className="w-full bg-transparent outline-none resize-y leading-relaxed"
                    style={{ minHeight: 88, fontSize: 13, color: "var(--ink-2)" }}
                  />
                  <div className="text-[11px] mt-1" style={{ color: "var(--ink-4)" }}>
                    這些規則由你決定，重新訓練風格也會保留。
                  </div>
                </div>

                {/* 進度 */}
                <div className="paper rounded-2xl px-6 py-5">
                  <div className="flex items-center gap-2 mb-2">
                    <span className="font-mono text-[10.5px] uppercase tracking-[0.14em]" style={{ color: "var(--ink-3)" }}>
                      抓到幾成
                    </span>
                    <span className="font-mono text-[13px] font-semibold ml-auto" style={{ color: readinessColor(readinessPct) }}>
                      {readinessPct}%
                    </span>
                  </div>
                  <div className="w-full h-2 rounded-full overflow-hidden" style={{ background: "var(--canvas-dim)" }}>
                    <div className="h-full rounded-full transition-all"
                      style={{ width: `${readinessPct}%`, background: readinessColor(readinessPct) }} />
                  </div>
                  <div className="text-[12px] mt-2.5 leading-relaxed" style={{ color: "var(--ink-3)" }}>
                    {selected.style_profile
                      ? (selected.readiness_note || "樣本已足夠。")
                      : "尚未訓練。貼上樣本後按下方「儲存並訓練」。"}
                  </div>
                </div>

                {/* 樣本 */}
                <div className="paper rounded-2xl px-6 py-5">
                  <div className="flex items-center gap-2 mb-2">
                    <label className="font-mono text-[10.5px] uppercase tracking-[0.14em]" style={{ color: "var(--ink-3)" }}>
                      你的文稿樣本
                    </label>
                    <span className="font-mono text-[10px] ml-auto" style={{ color: "var(--ink-4)" }}>
                      {sampleInput.length} 字{dirtySample ? " · 未儲存" : ""}
                    </span>
                  </div>
                  <textarea
                    value={sampleInput}
                    onChange={(e) => setSampleInput(e.target.value)}
                    placeholder="貼上幾篇你自己寫的文章、貼文或段落。體裁越多樣、量越足，抓到的風格越準（建議 3000 字以上）。"
                    className="w-full bg-transparent outline-none resize-y leading-relaxed"
                    style={{ minHeight: 260, fontSize: 13.5, color: "var(--ink-2)" }}
                  />
                  <div className="flex items-center gap-2 mt-3">
                    <input ref={fileRef} type="file" accept=".md,.txt,text/markdown,text/plain" hidden onChange={onPickFile} />
                    <button onClick={() => fileRef.current?.click()} className="btn shrink-0"
                      style={{ fontSize: 12, background: "var(--canvas-dim)", color: "var(--ink-3)", border: "1px solid var(--line-2)" }}>
                      <span className="material-symbols-outlined" style={{ fontSize: 15 }}>upload_file</span>
                      上傳 .md / .txt
                    </button>
                    <div className="flex-1" />
                    <button
                      onClick={() => saveAndTrain()}
                      disabled={training || sampleInput.trim().length < 50}
                      className="btn btn-ink shrink-0"
                      style={{ fontSize: 12.5 }}
                      title={sampleInput.trim().length < 50 ? "樣本至少 50 字" : undefined}
                    >
                      <span className="material-symbols-outlined msf" style={{ fontSize: 15 }}>
                        {training ? "hourglass_top" : "neurology"}
                      </span>
                      {training ? "訓練中…約 2–3 分鐘，可先離開此頁" : selected.style_profile ? "重新訓練" : "儲存並訓練"}
                    </button>
                  </div>
                </div>

                {/* 風格畫像 */}
                {profile && (
                  <div className="paper rounded-2xl px-6 py-5">
                    <div className="font-mono text-[10.5px] uppercase tracking-[0.14em] mb-3" style={{ color: "var(--ink-3)" }}>
                      AI 抓到的風格畫像
                    </div>
                    <div className="space-y-2.5 text-[13px]" style={{ color: "var(--ink-2)" }}>
                      {profile.tone && <ProfileRow label="語氣" value={profile.tone} />}
                      {profile.sentence_style && <ProfileRow label="句式" value={profile.sentence_style} />}
                      {profile.reasoning_cadence && <ProfileRow label="推演節奏" value={profile.reasoning_cadence} />}
                      {profile.opening_habits && <ProfileRow label="開頭" value={profile.opening_habits} />}
                      {profile.ending_habits && <ProfileRow label="收尾" value={profile.ending_habits} />}
                      {profile.punctuation_habits && <ProfileRow label="標點" value={profile.punctuation_habits} />}
                      {profile.person_and_stance && <ProfileRow label="人稱立場" value={profile.person_and_stance} />}
                      {profile.vocabulary && profile.vocabulary.length > 0 && (
                        <div className="flex gap-2">
                          <div className="shrink-0 w-16 font-mono text-[11px] pt-0.5" style={{ color: "var(--ink-4)" }}>招牌用詞</div>
                          <div className="flex flex-wrap gap-1.5">
                            {profile.vocabulary.map((v, i) => (
                              <span key={i} className="chip" style={{ fontSize: 11 }}>{v}</span>
                            ))}
                          </div>
                        </div>
                      )}
                      {profile.signature_moves && profile.signature_moves.length > 0 && (
                        <div className="flex gap-2">
                          <div className="shrink-0 w-16 font-mono text-[11px] pt-0.5" style={{ color: "var(--ink-4)" }}>招牌手法</div>
                          <div className="flex-1 leading-relaxed">{profile.signature_moves.join("、")}</div>
                        </div>
                      )}
                      {profile.unlike_author && profile.unlike_author.length > 0 && (
                        <ProfileRow label="避免寫法" value={profile.unlike_author.join("、")} />
                      )}
                      {profile.verbatim_anchors && profile.verbatim_anchors.length > 0 && (
                        <ProfileRow label="逐字錨點" value={profile.verbatim_anchors.join("、")} />
                      )}
                    </div>
                  </div>
                )}

                {/* 刪除 */}
                <div className="flex">
                  <button
                    onClick={() => { if (confirm(`刪除風格「${selected.name || "未命名"}」？`)) deleteStyle(selected.id); }}
                    className="btn shrink-0"
                    style={{ fontSize: 12, background: "transparent", color: "oklch(0.5 0.18 25)", border: "1px solid var(--line-2)" }}
                  >
                    <span className="material-symbols-outlined" style={{ fontSize: 15 }}>delete</span>刪除此風格
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function ProfileRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex gap-2">
      <div className="shrink-0 w-16 font-mono text-[11px] pt-0.5" style={{ color: "var(--ink-4)" }}>{label}</div>
      <div className="flex-1 leading-relaxed">{value}</div>
    </div>
  );
}
