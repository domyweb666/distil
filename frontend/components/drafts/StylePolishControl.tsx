"use client";

import { useState, useEffect, useRef } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { Icon } from "@/components/ui/Icon";
import { useEscape } from "@/lib/escapeStack";

const LAST_STYLE_KEY = "distil.lastStyleId";

/** 依草稿字數估潤飾秒數：潤飾是整篇重寫，輸出越長、LLM 生成越久，所以隨字數線性成長。
 *  取保守偏高值，讓進度條不會太早卡在 95%。這只是 ETA 顯示用的估值；
 *  改寫在後端背景跑（202 即回＋SSE 通知），沒有前端斷線時限。
 *  斜率照實測校準：2500 字草稿單次改寫呼叫 ~240s（2026-07-26）。 */
export function estimatePolishSeconds(content: string | null | undefined): number {
  const chars = (content ?? "").trim().length;
  return Math.min(300, Math.max(20, Math.round(chars / 10) + 12));
}

/** 工具列上的「風格改寫」控制：左側顯示當前風格（可下拉切換），右側按鈕直接用當前風格重寫。
 *  只有強風格一種力度（2026-07-17 使用者拍板拿掉保守改寫）：大幅改寫＋帶舊文聲音校對。 */
export function StylePolishControl({
  applying,
  hasContent,
  etaSeconds = 50,
  onApply,
}: {
  applying: boolean;
  hasContent: boolean;
  /** 預估潤飾秒數，進度條照這個時間漸近推進（由草稿字數估） */
  etaSeconds?: number;
  onApply: (styleId: string) => void;
}) {
  const [currentId, setCurrentId] = useState<string | null>(null);
  const [menuOpen, setMenuOpen] = useState(false);
  useEscape(menuOpen, () => setMenuOpen(false));
  const [progress, setProgress] = useState(0);
  const [remainSec, setRemainSec] = useState(0);
  const initedRef = useRef(false);
  const effectiveEta = etaSeconds * 2; // 強風格固定兩段（改寫＋聲音校對）

  const { data: styles } = useQuery({
    queryKey: ["writing-styles"],
    queryFn: () => api.writingStyles.list(),
    staleTime: 15_000,
  });

  // 只有「已命名且已訓練出畫像」的風格能用來潤飾
  const usable = (styles ?? []).filter((s) => s.name && s.style_profile);

  // 載入後決定當前風格：優先沿用上次選的（localStorage），否則第一個可用風格
  useEffect(() => {
    if (!styles || initedRef.current) return;
    const stored = typeof window !== "undefined" ? window.localStorage.getItem(LAST_STYLE_KEY) : null;
    const pick = usable.find((s) => s.id === stored)?.id ?? usable[0]?.id ?? null;
    setCurrentId(pick);
    initedRef.current = true;
  }, [styles, usable]);

  // 當前風格若被刪除，回退到第一個可用的
  useEffect(() => {
    if (!currentId) return;
    if (usable.length && !usable.some((s) => s.id === currentId)) {
      setCurrentId(usable[0].id);
    }
  }, [usable, currentId]);

  // 潤飾是單次阻塞 LLM 呼叫、後端不回進度；用「依字數估的時間」漸近逼近 95%，不謊報完成
  useEffect(() => {
    if (!applying) { setProgress(0); setRemainSec(0); return; }
    const EST_MS = Math.max(8, effectiveEta) * 1000;
    setProgress(6);
    setRemainSec(effectiveEta);
    const startedAt = performance.now();
    const id = window.setInterval(() => {
      const elapsed = performance.now() - startedAt;
      setProgress(Math.min(95, 6 + (elapsed / EST_MS) * 89));
      setRemainSec(Math.max(0, Math.ceil((EST_MS - elapsed) / 1000)));
    }, 300);
    return () => window.clearInterval(id);
  }, [applying, effectiveEta]);

  const selectStyle = (id: string) => {
    setCurrentId(id);
    setMenuOpen(false);
    try { window.localStorage.setItem(LAST_STYLE_KEY, id); } catch { /* localStorage 不可用時忽略 */ }
  };

  const current = usable.find((s) => s.id === currentId) ?? null;
  const canRun = hasContent && !applying && !!current;

  return (
    <div className="relative shrink-0 flex items-center">
      {menuOpen && (
        // 點外面關：透明一層墊在選單底下，走 z 階梯的下拉那級，不再自己挑 19／20（審查 C6）
        <div className="fixed inset-0" style={{ zIndex: "calc(var(--z-dropdown) - 1)" }} onClick={() => setMenuOpen(false)} />
      )}

      <div
        className="flex items-center rounded-md overflow-hidden"
        style={{ border: "1px solid var(--ap-sep-soft)", background: "var(--ap-fill)" }}
      >
        {/* 當前風格 + 下拉 */}
        <button
          onClick={() => setMenuOpen((v) => !v)}
          disabled={applying}
          className="flex items-center gap-1 pl-2.5 pr-1.5 py-1.5 transition-colors ui-hover"
          style={{ fontSize: "var(--fs-small)", color: "var(--ap-text-2)", maxWidth: 150 }}
          title="切換要用的寫作風格"
        >
          <Icon name="brush" filled style={{ fontSize: 14, color: "var(--ap-accent-text)" }} />
          <span className="truncate">{current ? current.name : "選風格"}</span>
          <Icon name="expand_more" style={{ fontSize: 14 }} />
        </button>

        <div className="w-px self-stretch my-1" style={{ background: "var(--ap-sep-soft)" }} />

        {/* 直接用當前風格重寫 */}
        <button
          onClick={() => current && onApply(current.id)}
          disabled={!canRun}
          className="px-2.5 py-1.5 font-medium transition-colors ui-hover whitespace-nowrap"
          title={current ? `用「${current.name}」大幅改寫＋聲音校對，原稿與成品都會存進版本歷史` : "先選一個風格"}
          style={{ fontSize: "var(--fs-small)", color: "var(--ap-text-body)", opacity: canRun ? 1 : 0.5 }}
        >
          {applying ? `改寫中⋯約 ${remainSec}s` : "改寫成我的風格"}
        </button>
      </div>

      {/* 進度條（潤飾中，貼在控制下方） */}
      {applying && (
        <div
          className="absolute left-0 right-0 -bottom-1.5 h-1 rounded-full overflow-hidden"
          style={{ background: "var(--ap-fill)" }}
        >
          <div
            className="h-full rounded-full"
            style={{ width: `${progress}%`, background: "var(--ap-accent)", transition: "width 0.3s linear" }}
          />
        </div>
      )}

      {/* 下拉選單 */}
      {menuOpen && (
        <div
          className="absolute right-0 top-full mt-1 paper rounded-xl py-1"
          style={{ zIndex: "var(--z-dropdown)", width: 240, boxShadow: "0 8px 24px -4px rgba(0,0,0,.15)" }}
        >
          {usable.length === 0 ? (
            <div className="px-3 py-3 text-sm leading-relaxed" style={{ color: "var(--ap-text-2)" }}>
              還沒有可用的風格。先到{" "}
              <Link href="/writing-styles" className="underline" style={{ color: "var(--ap-accent-text)" }}>
                寫作風格
              </Link>{" "}
              貼上文稿，完成訓練與命名。
            </div>
          ) : (
            <>
              <div className="px-3 py-1.5 text-xs" style={{ color: "var(--ap-text-3)" }}>
                用哪個風格改寫
              </div>
              {usable.map((s) => {
                const on = s.id === currentId;
                return (
                  <button
                    key={s.id}
                    onClick={() => selectStyle(s.id)}
                    className="w-full flex items-center gap-2 px-3 py-2 text-left ui-hover"
                  >
                    <Icon name="check"
                      style={{ fontSize: 16, color: on ? "var(--ap-accent-text)" : "transparent" }} />
                    <span className="flex-1 truncate" style={{ fontSize: "var(--fs-small)", color: "var(--ap-text)" }}>
                      {s.name}
                    </span>
                    <span className="tabular-nums text-xs" style={{ color: "var(--ap-text-3)" }}>
                      {Math.round(s.readiness)}%
                    </span>
                  </button>
                );
              })}
              <div className="hairline-t mt-1 pt-1">
                <Link
                  href="/writing-styles"
                  className="block px-3 py-2 text-sm ui-hover"
                  style={{ color: "var(--ap-text-2)" }}
                >
                  管理風格⋯
                </Link>
              </div>
            </>
          )}
        </div>
      )}
    </div>
  );
}
