"use client";

import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type EmbeddingProvider, type EmbeddingStatus } from "@/lib/api";
import { ask } from "@/lib/confirm";
import { toast } from "@/lib/toast";
import { Icon } from "@/components/ui/Icon";

/**
 * 語意引擎（找相關筆記、長主題、寫文章、一句話找筆記）：OpenAI 或本機模型二選一。
 * 按了就生效，不進設定頁的「儲存設定」表單。
 * 庫裡已有向量時，後端在背景重算，全部算好才換過去；這段期間 provider 仍是舊的。
 */

export const EMBEDDING_ANCHOR = "embedding-engine";
export const EMBEDDING_QUERY_KEY = ["embedding"] as const;

const NAMES: Record<EmbeddingProvider, string> = { local: "本機模型", openai: "OpenAI" };
const ORDER: EmbeddingProvider[] = ["local", "openai"];
const POLL_MS = 2_000;
/** 沒在下載也沒在重算時的慢速輪詢：模型檔損壞被刪掉，開著的設定頁也要變回可以下載 */
const IDLE_POLL_MS = 15_000;

const isSwitching = (s?: EmbeddingStatus) =>
  s?.switch.state === "running" || s?.switch.state === "finalizing";

/** 後端 400 回的是 {"detail":"中文說明"}，fetchAPI 會整段丟出來，這裡只取說明 */
function errorText(e: Error): string {
  try {
    const detail = (JSON.parse(e.message) as { detail?: unknown }).detail;
    if (typeof detail === "string") return detail;
  } catch {
    /* 不是 JSON，照原文 */
  }
  return e.message.slice(0, 200);
}

/** 設定頁與卡片共用同一份狀態 */
export function useEmbeddingStatus() {
  return useQuery({
    queryKey: EMBEDDING_QUERY_KEY,
    queryFn: () => api.embedding.get(),
    refetchInterval: (query) => {
      const s = query.state.data;
      return s?.local.download.state === "downloading" || isSwitching(s) ? POLL_MS : IDLE_POLL_MS;
    },
  });
}

function ProgressBar({ value, total, label }: { value: number; total: number; label: string }) {
  const pct = total > 0 ? Math.min(100, Math.round((value / total) * 100)) : 0;
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={pct}
      className="h-1 rounded-full overflow-hidden"
      style={{ background: "var(--ap-fill)" }}
    >
      <div
        className="h-full rounded-full transition-all duration-700"
        style={{ width: `${pct}%`, background: "var(--ap-accent)" }}
      />
    </div>
  );
}

function Warn({ children }: { children: React.ReactNode }) {
  return (
    <p className="text-sm flex items-start gap-1.5" style={{ color: "var(--ap-warning)" }}>
      <Icon name="warning" className="shrink-0" size={14} style={{ marginTop: 2 }} />
      <span className="min-w-0 break-words">{children}</span>
    </p>
  );
}

export function EmbeddingEngineCard() {
  const qc = useQueryClient();
  const { data: s, isError, isFetching, refetch } = useEmbeddingStatus();
  const radios = useRef<Partial<Record<EmbeddingProvider, HTMLButtonElement | null>>>({});
  const picking = useRef(false);
  const [focused, setFocused] = useState<EmbeddingProvider | null>(null);

  const { mutate: run, isPending } = useMutation({
    mutationFn: (v: { call: () => Promise<EmbeddingStatus>; failed: string; done?: (r: EmbeddingStatus) => void }) =>
      v.call(),
    // 先停掉飛行中的輪詢，免得舊狀態蓋掉這次的結果
    onMutate: () => qc.cancelQueries({ queryKey: EMBEDDING_QUERY_KEY }),
    onSuccess: (r, v) => {
      qc.setQueryData(EMBEDDING_QUERY_KEY, r);
      v.done?.(r);
    },
    onError: (e: Error, v) => {
      toast(`${v.failed}：${errorText(e)}`, { tone: "error" });
      qc.invalidateQueries({ queryKey: EMBEDDING_QUERY_KEY });
    },
  });

  // 背景重算完、真的換過去了，說一聲
  const prev = useRef<EmbeddingStatus>();
  useEffect(() => {
    if (!s) return;
    const before = prev.current;
    prev.current = s;
    if (before && isSwitching(before) && s.switch.state === "idle" && before.provider !== s.provider)
      toast(`筆記都算好了，語意引擎換成${NAMES[s.provider]}`, { tone: "ok" });
  }, [s]);

  if (!s) {
    return (
      <div className="paper rounded-2xl px-5 py-4">
        <div className="text-sm font-medium" style={{ color: "var(--ap-text)" }}>語意引擎</div>
        {isError ? (
          <div className="mt-2 flex items-center gap-3">
            <div className="flex-1 min-w-0"><Warn>讀不到語意引擎的狀態。</Warn></div>
            <button type="button" onClick={() => refetch()} disabled={isFetching} className="btn btn-soft btn-sm shrink-0">
              再試一次
            </button>
          </div>
        ) : (
          <p className="text-sm mt-1" style={{ color: "var(--ap-text-2)" }}>讀取狀態中⋯</p>
        )}
      </div>
    );
  }

  const { local, switch: sw } = s;
  const dl = local.download;
  const switching = isSwitching(s);
  const downloading = dl.state === "downloading";
  const mb = (bytes: number) => Math.round(bytes / 1e6);

  /** 這個選項現在不能按的原因；null = 可以按 */
  const blocked = (target: EmbeddingProvider, st: EmbeddingStatus = s): string | null => {
    if (target === st.provider) return null;
    if (target === "local") {
      if (!st.local.supported) return st.local.unsupported_reason || "這台電腦跑不了本機模型。";
      if (st.library_vectors > 0 && !st.local.installed) return "要先下載模型，才能換過來。";
    } else if (st.library_vectors > 0 && !st.openai_key_set) {
      return "要先在下面填 OpenAI 金鑰並儲存，才能換過來。";
    }
    return null;
  };

  const startSwitch = (target: EmbeddingProvider) =>
    run({
      call: () => api.embedding.switchTo(target),
      failed: "沒換成功",
      done: (r) => {
        if (r.provider === target) toast(`語意引擎換成${NAMES[target]}了`, { tone: "ok" });
      },
    });

  const pick = async (target: EmbeddingProvider) => {
    if (target === s.provider || switching || isPending || blocked(target) || picking.current) return;
    picking.current = true;
    try {
      await confirmAndSwitch(target);
    } finally {
      picking.current = false;
    }
  };

  const confirmAndSwitch = async (target: EmbeddingProvider) => {
    // 畫面上的狀態可能是舊的（這段期間又加了筆記），先問後端再決定要不要確認重算
    let now: EmbeddingStatus | undefined;
    try {
      now = (await refetch({ throwOnError: true })).data;
    } catch (e) {
      toast(`沒換成功：${errorText(e as Error)}`, { tone: "error" });
      return;
    }
    if (!now || target === now.provider || isSwitching(now) || blocked(target, now)) return;
    if (now.library_vectors > 0) {
      const extra =
        target === "openai"
          ? "筆記內容會送到 OpenAI 計算，會產生少量費用。"
          : "一般桌機每 1,000 則約 2 分鐘，舊電腦會更久。";
      const yes = await ask({
        title: `把語意引擎換成${NAMES[target]}？`,
        body: `會在背景重算 ${now.library_vectors.toLocaleString()} 則筆記，期間可以照常使用。現有的連結和主題會保留。${extra}`,
        confirmLabel: "開始重算",
      });
      if (!yes) return;
    }
    startSwitch(target);
  };

  const onArrow = (e: React.KeyboardEvent, k: EmbeddingProvider) => {
    if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(e.key)) return;
    e.preventDefault();
    // 方向鍵只移動焦點，按空白鍵或 Enter 才切換：切換可能要重算整個筆記庫
    const next = ORDER[(ORDER.indexOf(k) + 1) % ORDER.length];
    setFocused(next);
    radios.current[next]?.focus();
  };

  const startDownload = () =>
    run({ call: () => api.embedding.download(), failed: "沒開始下載" });

  const options: Record<EmbeddingProvider, { label: string; lines: string[] }> = {
    local: {
      label: "本機模型（免金鑰）",
      lines: ["在自己的電腦上算，這一步不會把筆記送出去。", "第一次要下載約 357 MB，算的時候約用 0.9 GB 記憶體。"],
    },
    openai: {
      label: "OpenAI（要金鑰）",
      lines: ["筆記內容會送到 OpenAI 計算。", "照用量收費，費用很低。"],
    },
  };

  return (
    <div className="paper rounded-2xl px-5 py-4">
      <div className="text-sm font-medium" style={{ color: "var(--ap-text)" }}>語意引擎</div>
      <p className="text-sm mt-0.5 mb-3" style={{ color: "var(--ap-text-2)" }}>
        找相關筆記、長出主題、寫文章、用一句話找筆記，都要靠它。一個筆記庫只能用一種，換引擎要把所有筆記重算一次。
      </p>

      <div role="radiogroup" aria-label="語意引擎" className="flex flex-wrap gap-2">
        {ORDER.map((k) => {
          const on = s.provider === k;
          const reason = blocked(k);
          const off = !on && (!!reason || switching || isPending);
          return (
            <button
              key={k}
              ref={(el) => { radios.current[k] = el; }}
              type="button"
              role="radio"
              aria-checked={on}
              aria-disabled={off || undefined}
              tabIndex={(focused ?? s.provider) === k ? 0 : -1}
              onFocus={() => setFocused(k)}
              onKeyDown={(e) => onArrow(e, k)}
              onClick={() => void pick(k)}
              className={`flex-1 px-3 py-2.5 text-left rounded-lg ${off ? "cursor-not-allowed" : "cursor-pointer"}`}
              style={{
                minWidth: 220,
                background: on ? "var(--ap-accent-bg)" : "var(--ap-surface)",
                boxShadow: `inset 0 0 0 1.5px ${on ? "var(--ap-accent)" : "var(--ap-border)"}`,
              }}
            >
              <span className="flex items-center gap-2 mb-0.5" style={{ opacity: off ? 0.6 : 1 }}>
                <span
                  className="w-3.5 h-3.5 rounded-full border flex items-center justify-center shrink-0"
                  style={{
                    borderColor: on ? "var(--ap-accent)" : "var(--ap-border-strong)",
                    background: on ? "var(--ap-accent)" : "transparent",
                  }}
                >
                  {on && <span className="block w-1.5 h-1.5 rounded-full" style={{ background: "var(--ap-accent-on)" }} />}
                </span>
                <span className="text-sm font-medium" style={{ color: "var(--ap-text)" }}>{options[k].label}</span>
              </span>
              {options[k].lines.map((line) => (
                <span key={line} className="block text-xs pl-[22px]" style={{ color: "var(--ap-text-2)" }}>{line}</span>
              ))}
              {reason && (
                <span className="block text-xs pl-[22px] mt-1" style={{ color: "var(--ap-warning)" }}>{reason}</span>
              )}
            </button>
          );
        })}
      </div>

      {/* ── 本機模型下載 ── */}
      {local.supported && !local.installed && (
        <div className="mt-3 pt-3 hairline-t">
          {downloading ? (
            <div className="flex items-center gap-3">
              <div className="flex-1 min-w-0">
                <div className="text-sm mb-1.5 tabular-nums" style={{ color: "var(--ap-text-body)" }}>
                  正在下載模型：{mb(dl.done_bytes)}{dl.total_bytes > 0 ? ` / ${mb(dl.total_bytes)}` : ""} MB
                </div>
                <ProgressBar value={dl.done_bytes} total={dl.total_bytes} label="模型下載進度" />
              </div>
              <button
                type="button"
                disabled={isPending}
                onClick={() => run({ call: () => api.embedding.cancelDownload(), failed: "沒取消成功" })}
                className="btn btn-soft btn-sm shrink-0"
              >
                <Icon name="close" size={14} />
                取消
              </button>
            </div>
          ) : (
            <div className="flex items-center gap-3">
              <div className="flex-1 min-w-0">
                {dl.state === "error" ? (
                  <Warn>模型沒下載完：{dl.error || "原因不明"}</Warn>
                ) : (
                  <p className="text-sm" style={{ color: "var(--ap-text-body)" }}>
                    {s.provider === "local"
                      ? "還差下載模型。下載完，筆記就會自動接起來。"
                      : "想改用本機模型，先把它下載到這台電腦。"}
                  </p>
                )}
              </div>
              <button
                type="button"
                disabled={isPending}
                onClick={startDownload}
                className={`btn ${s.provider === "local" ? "btn-ink" : "btn-soft"} btn-sm shrink-0`}
              >
                <Icon name={dl.state === "error" ? "refresh" : "download"} size={14} />
                {dl.state === "error" ? "重試" : "下載模型（約 357 MB）"}
              </button>
            </div>
          )}
        </div>
      )}

      {/* ── 重算進度 ── */}
      {switching && (
        <div className="mt-3 pt-3 hairline-t flex items-center gap-3">
          <div className="flex-1 min-w-0">
            <div className="text-sm mb-1.5 tabular-nums" style={{ color: "var(--ap-text-body)" }}>
              {sw.state === "finalizing"
                ? "都算好了，正在換過去⋯"
                : sw.total > 0 && sw.done >= sw.total
                ? "都算好了，等手上的筆記分析做完就換過去⋯"
                : `正在換成${sw.target ? NAMES[sw.target] : "新引擎"}：已算 ${sw.done.toLocaleString()} / ${sw.total.toLocaleString()} 則`}
            </div>
            <ProgressBar value={sw.done} total={sw.total} label="筆記重算進度" />
            <p className="text-xs mt-1.5" style={{ color: "var(--ap-text-2)" }}>
              算完之前會繼續用{NAMES[s.provider]}，可以照常使用。
            </p>
          </div>
          {sw.state === "running" && (
            <button
              type="button"
              disabled={isPending}
              onClick={() =>
                run({
                  call: () => api.embedding.cancelSwitch(),
                  failed: "沒停下來",
                  done: () => toast("先停在這裡。算好的會留著，下次接著算"),
                })
              }
              className="btn btn-soft btn-sm shrink-0"
            >
              <Icon name="stop" size={14} />
              停止
            </button>
          )}
        </div>
      )}

      {sw.state === "error" && (
        <div className="mt-3 pt-3 hairline-t flex items-center gap-3">
          <div className="flex-1 min-w-0">
            <Warn>
              重算停在 {sw.done.toLocaleString()} / {sw.total.toLocaleString()} 則：{sw.error || "原因不明"}
            </Warn>
            <p className="text-xs mt-1" style={{ color: "var(--ap-text-2)" }}>
              目前還是用{NAMES[s.provider]}，算好的都留著。
            </p>
          </div>
          <button
            type="button"
            disabled={isPending}
            onClick={() => run({ call: () => api.embedding.cancelSwitch(), failed: "沒停下來" })}
            className="btn btn-soft btn-sm shrink-0"
          >
            放棄
          </button>
          {sw.target && (
            <button
              type="button"
              disabled={isPending}
              onClick={() => startSwitch(sw.target!)}
              className="btn btn-ink btn-sm shrink-0"
            >
              <Icon name="refresh" size={14} />
              接續
            </button>
          )}
        </div>
      )}
    </div>
  );
}
