"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { API_PUBLIC_BASE } from "@/lib/api";

/** 尚未設定 AI 引擎時，首頁 Capture 上方的引導卡。設定完成後自動消失。
 *  沒有這張卡的話，筆記會靜默卡在佇列，新使用者唯一的線索只有狀態燈黃燈。 */
export function SetupBanner() {
  const [needsSetup, setNeedsSetup] = useState(false);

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
          setNeedsSetup(
            Array.isArray(data.reasons) &&
            data.reasons.some((r: { code: string }) => r.code === "no_ai_backend")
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

  if (!needsSetup) return null;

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
          還差一步：設定 AI 引擎
        </p>
        <p className="text-[12.5px]" style={{ color: "oklch(0.45 0.08 65)" }}>
          現在丟進來的筆記會先排隊。到設定頁選好 AI 引擎（Claude Code、Codex 或自訂 API），佇列就會自動開始消化。
        </p>
      </div>
      <Link href="/settings" className="btn btn-ink shrink-0">
        <span className="material-symbols-outlined msf" style={{ fontSize: 15 }}>settings</span>
        去設定
      </Link>
    </div>
  );
}
