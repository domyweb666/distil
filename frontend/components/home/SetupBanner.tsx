"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { API_PUBLIC_BASE } from "@/lib/api";
import { Icon } from "@/components/ui/Icon";
import { EMBEDDING_ANCHOR } from "@/app/settings/EmbeddingEngine";

/** 尚未完成必要設定時，首頁 Capture 上方的引導卡。設定完成後自動消失。
 *  沒有這張卡的話，筆記會靜默卡在佇列，新使用者唯一的線索只有狀態燈黃燈。
 *  三種缺件都要擋：缺 AI 引擎（筆記不會被分析）、語意引擎缺 OpenAI 金鑰或缺本機模型（不會有連結與草稿）。 */
const EMBEDDING_HREF = `/settings#${EMBEDDING_ANCHOR}`;
const SETUP_COPY: Record<string, { title: string; body: string; href: string }> = {
  no_ai_backend: {
    title: "還差一步：設定 AI 引擎",
    body: "現在丟進來的筆記會先排隊。到設定頁選好 AI 引擎（Claude Code、Codex 或自訂 API），佇列就會自動開始消化。",
    href: "/settings",
  },
  no_embedding_key: {
    title: "還差一步：填入 OpenAI API Key",
    body: "筆記會分析出標籤與摘要，但還不會接起來，也長不出主題和文章。金鑰到 platform.openai.com 申請，ChatGPT 或 Codex 的訂閱不含這項。不想申請的話，可以改用免金鑰的本機模型。",
    href: EMBEDDING_HREF,
  },
  no_embedding_model: {
    title: "還差一步：下載本機語意模型",
    body: "不需要金鑰，約 357 MB。下載完筆記就會自動接起來。也可以改用 OpenAI。",
    href: EMBEDDING_HREF,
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
          // AI 引擎優先：沒有它連分析都不會跑，語意引擎的事等它設好再說
          setMissingCode(
            ["no_ai_backend", "no_embedding_key", "no_embedding_model"].find((c) => codes.includes(c)) ?? null,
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
      className="paper px-4 py-3 flex items-center gap-3"
      style={{ background: "var(--ap-warning-bg)", borderColor: "var(--sj-warning-line)" }}
    >
      <Icon name={missingCode === "no_embedding_model" ? "download" : "key"} className="shrink-0" size={16} style={{ color: "var(--ap-warning)" }} />
      <div className="flex-1 min-w-0">
        <p className="text-base font-semibold" style={{ color: "var(--ap-text)" }}>
          {copy.title}
        </p>
        <p className="text-sm" style={{ color: "var(--ap-text-body)" }}>
          {copy.body}
        </p>
      </div>
      <Link href={copy.href} className="btn btn-ink shrink-0">
        <Icon name="settings" size={16} />
        去設定
      </Link>
    </div>
  );
}
