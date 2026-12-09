"use client";

import { useMemo } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { parseUTC } from "@/lib/time";
import { toast } from "@/lib/toast";
import { Icon } from "@/components/ui/Icon";

/**
 * 「自動長文章」開關與狀態（12/09 改版：開關從種下頁搬到設定頁「文章生成」分節）。
 * 種下頁只留一行狀態（AutoGenerationLine），設定頁放完整的卡（AutoGenerationCard）。
 * 兩邊共用同一組 React Query key，在一邊切換、另一邊馬上跟著變。
 * 後端預設值不在這裡動。
 */

export const AUTO_GEN_ANCHOR = "auto-generation";

/** 把後端的 UTC ISO（naive）轉成本地 HH:MM，給「下次掃描約 15:32」用 */
function formatClock(iso: string): string {
  try {
    return parseUTC(iso).toLocaleTimeString("zh-TW", { hour: "2-digit", minute: "2-digit" });
  } catch {
    return "";
  }
}

export function useAutoGeneration() {
  const qc = useQueryClient();

  const { data: autoGen, isLoading } = useQuery({
    queryKey: ["auto-generation"],
    queryFn: () => api.drafts.getAutoGeneration(),
    staleTime: 60_000,
  });
  const { mutate: toggle, isPending: toggling } = useMutation({
    mutationFn: (enabled: boolean) => api.drafts.setAutoGeneration(enabled),
    onSuccess: (r) => {
      qc.setQueryData(["auto-generation"], r);
      qc.invalidateQueries({ queryKey: ["auto-generation-status"] });
    },
    onError: (e: Error) => toast(`沒切換成功：${e.message}`, { tone: "error" }),
  });
  const on = autoGen?.enabled ?? false;

  // 開啟時輪詢，生成中加快到 5 秒。關閉後若後端還在收尾（running）要繼續輪詢到它停——
  // 否則快取凍結在 running:true，圈圈永遠轉不停（2026-07-11 實錄）。
  const { data: status } = useQuery({
    queryKey: ["auto-generation-status"],
    queryFn: () => api.drafts.getAutoGenerationStatus(),
    enabled: (query) => on || Boolean(query.state.data?.running),
    staleTime: 5_000,
    refetchInterval: (query) => (query.state.data?.running ? 5_000 : 30_000),
  });

  // 「現在檢查」：不等 30 分排程，當場掃描夠熟的主題並開始寫
  const { mutate: checkNow, isPending: checking } = useMutation({
    mutationFn: () => api.drafts.generateLeiden(5),
    onSuccess: (r) => {
      toast(
        r.queued > 0
          ? `找到 ${r.queued} 個夠熟的主題，開始寫了`
          : `目前沒有新的主題夠寫（之前已經寫了 ${r.already_done} 篇）`,
        { tone: "ok" },
      );
      qc.invalidateQueries({ queryKey: ["auto-generation-status"] });
      qc.invalidateQueries({ queryKey: ["drafts"] });
      // 生成在背景跑，8 秒後再刷一次，讓「寫作中→寫完」反映到狀態列
      setTimeout(() => qc.invalidateQueries({ queryKey: ["auto-generation-status"] }), 8000);
    },
    onError: (e: Error) => toast(`檢查失敗：${e.message}`, { tone: "error" }),
  });

  const line = useMemo<string>(() => {
    if (!on) {
      // 關閉只擋新一輪；已開跑的文章會寫完（中途砍掉＝白燒額度＋半成品）
      const now = status?.running ? (status.now_generating ?? []) : [];
      if (status?.running)
        return `先把已經開始的${now.length > 1 ? ` ${now.length} 篇` : ""}文章寫完，之後不再自己寫`;
      return "主題夠熟也不會自己寫";
    }
    if (!status) return "讀取狀態中⋯";
    if (status.running) {
      const now = status.now_generating ?? [];
      const done = `這次開機已寫 ${status.generated_session} 篇`;
      if (now.length === 1) return `正在寫〈${now[0]}〉（${done}）`;
      if (now.length > 1) return `正在寫〈${now[0]}〉等 ${now.length} 篇（${done}）`;
      return `寫作中⋯（${done}）`;
    }
    const when = status.next_run_at ? formatClock(status.next_run_at) : "";
    const mins = status.poll_seconds ? Math.round(status.poll_seconds / 60) : 0;
    if (status.pending > 0)
      return `${status.pending} 個主題排隊等寫${when ? `，下次約 ${when} 開始` : ""}`;
    return `夠熟的主題都寫過了${mins ? `，每 ${mins} 分鐘看一次有沒有新的` : ""}`;
  }, [on, status]);

  // 上一輪的失敗原因翻成白話。2026-07-08 教訓：額度用完時每篇都失敗，
  // 前台卻顯示一切正常，使用者只看到「開著卻永遠沒有新文章」
  const error = useMemo<string | null>(() => {
    if (on && status?.usage_paused) {
      const resetAt = status.usage?.resets_at;
      const when = resetAt
        ? `，約 ${new Date(resetAt * 1000).toLocaleString("zh-TW", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" })} 恢復`
        : "";
      return `Claude 額度快用完了，先停下來，把額度留給你的對話與分析${when}`;
    }
    const err = status?.last_error;
    if (!on || !err) return null;
    // 額度恢復到後端清掉讓路訊息之間有空窗；這是刻意的暫停，別翻成「失敗」嚇人
    if (err.includes("自動生成先讓路"))
      return "Claude 額度快用完了，先停下來，額度恢復後會自己接著寫";
    const s = err.toLowerCase();
    if (s.includes("用量已達上限") || s.includes("out of extra usage")
        || s.includes("usage limit") || s.includes("rate limit"))
      return `Claude 額度用完了，先停下來，額度重置後會自己接著寫（${err.slice(0, 90)}）`;
    if (err.includes("未完成，放棄本次"))
      return "上一輪寫太久沒寫完（可能額度受限或文章太長），等一下會自己再試";
    return `上一輪沒寫成：${err.slice(0, 120)}`;
  }, [on, status]);

  // 進度：已寫 vs（已寫＋排隊）
  const progress = useMemo(() => {
    if (!on || !status) return null;
    const done = status.already_done ?? 0;
    const pending = status.pending ?? 0;
    const total = done + pending;
    if (total <= 0) return null;
    return { done, pending, total, pct: Math.round((done / total) * 100), running: status.running };
  }, [on, status]);

  return { on, loaded: !isLoading, toggle, toggling, status, checkNow, checking, line, error, progress };
}

/** 種下頁那一行：開著／關著＋目前在做什麼＋「到設定調整」 */
export function AutoGenerationLine() {
  const g = useAutoGeneration();
  if (!g.loaded) return null;
  const running = !!g.status?.running;
  return (
    <div className={`autogen-line${g.error ? " is-warn" : ""}`} role="status">
      <Icon
        name={running ? "progress_activity" : "auto_awesome"}
        size={14}
        className={running ? "animate-spin" : ""}
        style={{ color: g.on ? "var(--ap-accent-text)" : "var(--ap-text-3)" }}
      />
      <span className="autogen-line-text" title={g.error ?? g.line}>
        <span style={{ color: "var(--ap-text)", fontWeight: 500 }}>
          自動長文章{g.on ? "開著" : "關著"}
        </span>
        <span>　{g.error ?? g.line}</span>
      </span>
      <Link href={`/settings#${AUTO_GEN_ANCHOR}`} className="btn-link shrink-0">
        到設定調整
      </Link>
    </div>
  );
}

/** 設定頁「文章生成」分節的卡：開關、說明、狀態、進度、現在檢查 */
export function AutoGenerationCard() {
  const g = useAutoGeneration();
  const running = !!g.status?.running;
  return (
    <div className="paper px-5 py-4">
      <div className="flex items-start gap-3">
        <div className="flex-1 min-w-0">
          <div className="text-base font-medium" style={{ color: "var(--ap-text)" }}>自動長文章</div>
          <p className="text-sm mt-0.5" style={{ color: "var(--ap-text-2)" }}>
            主題的筆記夠多了，就自己寫成一篇文章，放進「收成」。每寫一篇都會用到 Claude 額度。
          </p>
        </div>
        <button
          onClick={() => g.toggle(!g.on)}
          disabled={g.toggling || !g.loaded}
          role="switch"
          aria-checked={g.on}
          aria-label="自動長文章"
          title={g.on ? "關掉自動長文章" : "打開自動長文章"}
          className="switch shrink-0 mt-0.5"
        />
      </div>

      <div className="mt-3 pt-3 hairline-t flex items-center gap-3">
        <Icon
          name={running ? "progress_activity" : "auto_awesome"}
          size={16}
          className={running ? "animate-spin" : ""}
          style={{ color: g.on ? "var(--ap-accent-text)" : "var(--ap-text-3)" }}
        />
        <div className="flex-1 min-w-0 flex flex-col gap-0.5">
          <div className="text-sm" style={{ color: "var(--ap-text-body)" }}>
            {g.on ? "開著：" : "關著："}{g.line}
          </div>
          {g.error && (
            <div className="text-sm flex items-start gap-1" style={{ color: "var(--ap-warning)" }}>
              <Icon name="warning" size={13} style={{ marginTop: 2 }} />
              <span className="min-w-0">{g.error}</span>
            </div>
          )}
          {g.progress && (
            <div className="mt-1 flex items-center gap-2">
              <div className="flex-1 h-1 rounded-full overflow-hidden" style={{ background: "var(--ap-fill)" }}>
                <div
                  className="h-full rounded-full transition-all duration-700"
                  style={{ width: `${g.progress.pct}%`, background: "var(--ap-accent)", opacity: g.progress.running ? 1 : 0.65 }}
                />
              </div>
              <span
                className="text-xs tabular-nums shrink-0"
                style={{ color: "var(--ap-text-2)" }}
                title={`已寫 ${g.progress.done} 篇，還有 ${g.progress.pending} 個主題排隊`}
              >
                {g.progress.done}/{g.progress.total}
              </span>
            </div>
          )}
        </div>
        {g.on && (
          <button
            onClick={() => g.checkNow()}
            disabled={g.checking}
            className="btn btn-soft btn-sm shrink-0"
            title="現在就看一次有沒有夠熟的主題，不等排程"
          >
            <Icon name={g.checking ? "hourglass_top" : "bolt"} size={14} />
            {g.checking ? "檢查中⋯" : "現在檢查"}
          </button>
        )}
      </div>
    </div>
  );
}
