"use client";

import { useEffect, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { toast } from "@/lib/toast";
import { Icon, type IconName } from "@/components/ui/Icon";

export type AutoGenStatus = Awaited<ReturnType<typeof api.drafts.getAutoGenerationStatus>>;

/**
 * 收成頁頁首下的「自動長文章」狀態卡。一次只講一件事：
 * 關著又有子題夠寫 → 問要不要打開；正在寫 → 寫哪幾篇、寫了多久；
 * 上一輪失敗 → 白話原因加重試；額度快用完 → 說先停、什麼時候再看。
 * 開著且閒著不出卡。後端不回報寫到哪一步，所以不畫步驟條。
 */

const SNOOZE_KEY = "sunji-autogen-nudge-snooze-until";
const SNOOZE_MS = 7 * 86_400_000;

function readSnoozed(): boolean {
  try {
    const v = Number(localStorage.getItem(SNOOZE_KEY) || 0);
    return v > Date.now();
  } catch {
    return false;
  }
}

function writeSnooze() {
  try {
    localStorage.setItem(SNOOZE_KEY, String(Date.now() + SNOOZE_MS));
  } catch { /* 存不了就只收這一次 */ }
}

// 第一次看到 running 的時間。放在模組層，換頁回來還記得；後端沒給開始時間，只能前端自己記
let runningSince: number | null = null;

function formatElapsed(ms: number): string {
  const s = Math.max(0, Math.floor(ms / 1000));
  if (s < 60) return `${s} 秒`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m} 分 ${s % 60} 秒`;
  return `${Math.floor(m / 60)} 小時 ${m % 60} 分`;
}

function formatWhen(d: Date): string {
  const now = new Date();
  const hm = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  const sameDay = d.toDateString() === now.toDateString();
  return sameDay ? `今天 ${hm}` : `${d.getMonth() + 1} 月 ${d.getDate()} 日 ${hm}`;
}

/** 後端的錯誤字串翻成一句白話 */
function plainError(err: string): string {
  const s = err.toLowerCase();
  if (s.includes("用量已達上限") || s.includes("out of extra usage") || s.includes("usage limit") || s.includes("rate limit"))
    return "Claude 額度用完了，這一輪沒寫成。額度重置後會自己接著寫，也可以等一下再按重試。";
  if (err.includes("未完成，放棄本次"))
    return "寫太久沒寫完，可能是額度受限或這篇的筆記太多。稍後會自己再試一次。";
  return `寫到一半出錯了：${err.slice(0, 120)}`;
}

function topicName(label: string): string {
  return label.replace(/（\d+\/\d+）$/, "");
}

type Tone = "neutral" | "writing" | "error" | "paused";

function Card({
  tone, icon, spin, title, children, actions,
}: {
  tone: Tone; icon: IconName; spin?: boolean; title: string;
  children: React.ReactNode; actions?: React.ReactNode;
}) {
  return (
    <section className={`paper autogen-card is-${tone}`} aria-live="polite">
      <Icon name={icon} size={20} className={`autogen-icon${spin ? " animate-spin" : ""}`} />
      <div className="flex flex-col gap-1 min-w-0" style={{ flex: "1 1 360px" }}>
        <h2 className="section-title">{title}</h2>
        <div className="text-base leading-relaxed" style={{ color: "var(--ap-text-body)" }}>{children}</div>
      </div>
      {actions && <div className="flex items-center gap-2 shrink-0">{actions}</div>}
    </section>
  );
}

export function AutoGenCard({ status, minNotes }: { status: AutoGenStatus | undefined; minNotes: number }) {
  const qc = useQueryClient();
  const [snoozed, setSnoozed] = useState(true); // 先當收起，讀完 localStorage 再決定，避免閃一下
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => { setSnoozed(readSnoozed()); }, []);

  const writing = status?.now_generating ?? [];
  // now_generating 有名字就是真的有文章在寫（「出個題目寫一篇」也會登記在這）
  const isWriting = writing.length > 0;

  // 已花時間：第一次看到在寫就起算，停了就歸零
  useEffect(() => {
    if (isWriting) {
      if (runningSince === null) runningSince = Date.now();
      setNow(Date.now());
      const t = setInterval(() => setNow(Date.now()), 1000);
      return () => clearInterval(t);
    }
    if (status) runningSince = null;
  }, [isWriting, status]);

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["auto-generation-status"] });
    // 生成在背景跑，過幾秒再看一次，讓卡片從「打開」換成「正在寫」
    setTimeout(() => qc.invalidateQueries({ queryKey: ["auto-generation-status"] }), 8000);
  };

  const { mutate: turnOn, isPending: turningOn } = useMutation({
    mutationFn: () => api.drafts.setAutoGeneration(true),
    onSuccess: (r) => {
      qc.setQueryData(["auto-generation"], r);
      toast("打開了，夠寫的子題會開始在背景寫", { tone: "ok" });
      refresh();
    },
    onError: (e: Error) => toast(e.message || "沒打開成功，再按一次試試", { tone: "error" }),
  });

  const { mutate: retry, isPending: retrying } = useMutation({
    mutationFn: () => api.drafts.generateLeiden(1),
    onSuccess: (r) => {
      toast(r.queued > 0 ? "重新開始寫了" : "現在沒有子題要寫，等筆記夠了會自己寫", { tone: "ok" });
      refresh();
      qc.invalidateQueries({ queryKey: ["drafts"] });
    },
    onError: (e: Error) => toast(e.message || "重試沒送出去，等一下再按", { tone: "error" }),
  });

  if (!status) return null;

  // 1. 額度快用完：刻意暫停（後端也會把讓路訊息塞在 last_error，一起歸到這裡）
  const yielding = status.enabled && (status.usage_paused || (status.last_error ?? "").includes("自動生成先讓路"));
  if (yielding && !isWriting) {
    const resetAt = status.usage?.resets_at;
    const when = resetAt
      ? `約 ${formatWhen(new Date(resetAt * 1000))} 額度重置後再看。`
      : status.next_run_at
        ? `${formatWhen(new Date(status.next_run_at))} 會再看一次。`
        : "額度恢復後會自己接著寫。";
    return (
      <Card tone="paused" icon="hourglass_top" title="Claude 額度快用完了，先停下來">
        自動長文章把額度讓給你的對話和分析，{when}
      </Card>
    );
  }

  // 2. 正在寫
  if (isWriting) {
    const names = writing.map(topicName);
    const shown = names.slice(0, 3).map((n) => `〈${n}〉`).join("");
    const more = names.length > 3 ? ` 等 ${names.length} 篇` : "";
    const elapsed = runningSince !== null ? formatElapsed(now - runningSince) : null;
    return (
      <Card tone="writing" icon="progress_activity" spin title={`正在寫 ${names.length} 篇：${shown}${more}`}>
        {elapsed ? `已經寫了 ${elapsed}，` : ""}寫好會出現在下面的文章區。
      </Card>
    );
  }

  // 3. 上一輪失敗
  if (status.enabled && status.last_error) {
    return (
      <Card
        tone="error"
        icon="error"
        title="上一輪沒寫成"
        actions={
          <button type="button" className="btn btn-soft" onClick={() => retry()} disabled={retrying}>
            <Icon name="refresh" size={16} />
            {retrying ? "送出中⋯" : "重試"}
          </button>
        }
      >
        {plainError(status.last_error)}
      </Card>
    );
  }

  // 4. 關著、又有子題夠寫（pending＝還沒寫進文章的筆記已滿門檻的子題）
  if (!status.enabled && status.pending > 0 && !snoozed) {
    return (
      <Card
        tone="neutral"
        icon="auto_mode"
        title="自動長文章現在是關的"
        actions={
          <>
            <button
              type="button"
              className="btn btn-ghost"
              onClick={() => { writeSnooze(); setSnoozed(true); }}
            >
              先不要
            </button>
            <button type="button" className="btn btn-ink" onClick={() => turnOn()} disabled={turningOn}>
              {turningOn ? "打開中⋯" : "打開"}
            </button>
          </>
        }
      >
        打開之後，子題裡還沒寫進文章的筆記滿 {minNotes} 則，就會在背景寫成一篇，每篇會用到你的 Claude 額度。現在有 {status.pending} 個子題已經夠寫。
      </Card>
    );
  }

  return null;
}
