"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { API_PUBLIC_BASE } from "@/lib/api";

/** 尚未完成必要設定時，首頁 Capture 上方的引導卡。設定完成後自動消失。
 *  沒有這張卡的話，筆記會靜默卡在佇列，新使用者唯一的線索只有狀態燈黃燈。
 *  兩種缺件都要擋：缺 AI 引擎（筆記不會被分析）、缺 OpenAI 金鑰（不會有連結與草稿）。 */
const SETUP_COPY: Record<string, { title: string; body: string }> = {
  no_ai_backend: {
    title: "還差一步：設定 AI 引擎",
    body: "現在丟進來的筆記會先排隊。到設定頁選好 AI 引擎（Claude Code、Codex 或自訂 API），佇列就會自動開始消化。",
  },
  no_embedding_key: {
    title: "還差一步：填入 OpenAI API Key",
    body: "筆記會被分析出標籤與摘要，但不會產生任何連結、主題叢集或草稿——這幾件事都要靠語意向量，而向量只能由 OpenAI 產生。這把金鑰在 platform.openai.com 申請，跟 ChatGPT／Codex 訂閱是兩回事。",
  },
};

export function SetupBanner() {
  const [missingCode, setMissingCode] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    const check = async () => {
      try {
        const ctrl = new AbortController();
        const tid = setTimeout(() => ctrl.abort(), 8_000);
        const res = await fetch(`${API_PUBLIC_BASE}/api/v1/system/status`, { signal: ctrl.signal });
        clearTimeout(tid);
        if (!res.ok) return;
        const data = await res.json();
        if (!cancelled) {
          const codes: string[] = Array.isArray(data.reasons)
            ? data.reasons.map((r: { code: string }) => r.code)
            : [];
          // AI 引擎優先：沒有它連分析都不會跑，金鑰的事等引擎設好再說
          setMissingCode(
            ["no_ai_backend", "no_embedding_key"].find((c) => codes.includes(c)) ?? null,
          );
        }
      } catch {
        /* 後端連不上時交給狀態燈報告，這裡不重複 */
      }
    };
    check();
    const t = setInterval(check, 30_000);
    return () => { cancelled = true; clearInterval(t); };
  }, []);

  const copy = missingCode ? SETUP_COPY[missingCode] : null;
  if (!copy) return null;

  return (
    <div
      className="paper rounded-2xl px-6 py-5 mb-6 flex items-center gap-4"
      style={{ background: "oklch(0.97 0.03 80)", border: "1px solid oklch(0.85 0.09 80)" }}
    >
      <span className="material-symbols-outlined shrink-0" style={{ fontSize: 26, color: "oklch(0.50 0.12 65)" }}>
        key
      </span>
      <div className="flex-1">
        <p className="text-[14px] font-medium mb-0.5" style={{ color: "oklch(0.35 0.10 65)" }}>
          {copy.title}
        </p>
        <p className="text-[12.5px]" style={{ color: "oklch(0.45 0.08 65)" }}>
          {copy.body}
        </p>
      </div>
      <Link href="/settings" className="btn btn-ink shrink-0">
        <span className="material-symbols-outlined msf" style={{ fontSize: 15 }}>settings</span>
        去設定
      </Link>
    </div>
  );
}
