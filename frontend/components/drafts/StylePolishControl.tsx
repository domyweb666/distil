"use client";

import { useState, useEffect, useRef } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";

const LAST_STYLE_KEY = "distil.lastStyleId";
const LAST_MODE_KEY = "distil.lastStyleMode";
export type StylePolishMode = "faithful" | "strong";

/** 依草稿字數估潤飾秒數：潤飾是整篇重寫，輸出越長、LLM 生成越久，所以隨字數線性成長。
 *  取保守偏高值，讓進度條不會太早卡在 95%。這只是 ETA 顯示用的估值，
 *  實際斷線時限在 api.ts 的 applyStyle timeout（依後端單次呼叫上限推算）。 */
export function estimatePolishSeconds(content: string | null | undefined): number {
  const chars = (content ?? "").trim().length;
  return Math.min(160, Math.max(20, Math.round(chars / 22) + 12));
}

/** 工具列上的「風格潤飾」控制：左側顯示當前風格（可下拉切換），右側按鈕直接用當前風格重寫。
 *  取代舊的「先開 dialog 才選風格」流程——多風格時隨時看得到、換得掉當前風格。 */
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
  onApply: (styleId: string, mode: StylePolishMode) => void;
}) {
  const [currentId, setCurrentId] = useState<string | null>(null);
  const [mode, setMode] = useState<StylePolishMode>("faithful");
  const [menuOpen, setMenuOpen] = useState(false);
  const [progress, setProgress] = useState(0);
  const [remainSec, setRemainSec] = useState(0);
  const initedRef = useRef(false);
  const effectiveEta = mode === "strong" ? etaSeconds * 2 : etaSeconds;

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
    const storedMode = typeof window !== "undefined" ? window.localStorage.getItem(LAST_MODE_KEY) : null;
    const pick = usable.find((s) => s.id === stored)?.id ?? usable[0]?.id ?? null;
    setCurrentId(pick);
    if (storedMode === "strong" || storedMode === "faithful") setMode(storedMode);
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

  const selectMode = (next: StylePolishMode) => {
    setMode(next);
    try { window.localStorage.setItem(LAST_MODE_KEY, next); } catch { /* 忽略 */ }
  };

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
        <div className="fixed inset-0 z-[19]" onClick={() => setMenuOpen(false)} />
      )}

      <div
        className="flex items-center rounded-md overflow-hidden"
        style={{ border: "1px solid var(--line-2)", background: "var(--canvas-dim)" }}
      >
        {/* 當前風格 + 下拉 */}
        <button
          onClick={() => setMenuOpen((v) => !v)}
          disabled={applying}
          className="flex items-center gap-1 pl-2.5 pr-1.5 py-1.5 transition-colors hover:bg-black/5"
          style={{ fontSize: 12, color: "var(--ink-3)", maxWidth: 150 }}
          title="切換要用的寫作風格"
        >
          <span className="material-symbols-outlined msf" style={{ fontSize: 14, color: "var(--accent)" }}>brush</span>
          <span className="truncate">{current ? current.name : "選風格"}</span>
          <span className="material-symbols-outlined" style={{ fontSize: 14 }}>expand_more</span>
        </button>

        <div className="w-px self-stretch my-1" style={{ background: "var(--line-2)" }} />

        {/* 直接用當前風格重寫 */}
        <button
          onClick={() => current && onApply(current.id, mode)}
          disabled={!canRun}
          className="px-2.5 py-1.5 font-medium transition-colors hover:bg-black/5 whitespace-nowrap"
          style={{ fontSize: 12, color: "var(--ink-2)", opacity: canRun ? 1 : 0.5 }}
          title={current ? `用「${current.name}」${mode === "strong" ? "大幅改寫＋聲音校對" : "保守調整說法與節奏"}` : "先選一個風格"}
        >
          {applying ? `潤飾中…約 ${remainSec}s` : mode === "strong" ? "強風格改寫" : "保守改寫"}
        </button>
      </div>

      {/* 進度條（潤飾中，貼在控制下方） */}
      {applying && (
        <div
          className="absolute left-0 right-0 -bottom-1.5 h-1 rounded-full overflow-hidden"
          style={{ background: "var(--canvas-dim)" }}
        >
          <div
            className="h-full rounded-full"
            style={{ width: `${progress}%`, background: "var(--accent)", transition: "width 0.3s linear" }}
          />
        </div>
      )}

      {/* 下拉選單 */}
      {menuOpen && (
        <div
          className="absolute right-0 top-full mt-1 paper rounded-xl py-1 z-20"
          style={{ width: 240, boxShadow: "0 8px 24px -4px rgba(0,0,0,.15)" }}
        >
          {usable.length === 0 ? (
            <div className="px-3 py-3 text-[12px] leading-relaxed" style={{ color: "var(--ink-3)" }}>
              還沒有可用的風格。先到{" "}
              <Link href="/writing-styles" className="underline" style={{ color: "var(--accent)" }}>
                寫作風格
              </Link>{" "}
              貼上文稿，完成訓練與命名。
            </div>
          ) : (
            <>
              <div className="px-3 py-1.5 text-[10.5px]" style={{ color: "var(--ink-4)" }}>
                用哪個風格重寫
              </div>
              {usable.map((s) => {
                const on = s.id === currentId;
                return (
                  <button
                    key={s.id}
                    onClick={() => selectStyle(s.id)}
                    className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-black/5"
                  >
                    <span
                      className="material-symbols-outlined"
                      style={{ fontSize: 16, color: on ? "var(--accent)" : "transparent" }}
                    >
                      check
                    </span>
                    <span className="flex-1 truncate" style={{ fontSize: 12.5, color: "var(--ink)" }}>
                      {s.name}
                    </span>
                    <span className="font-mono text-[10px]" style={{ color: "var(--ink-4)" }}>
                      {Math.round(s.readiness)}%
                    </span>
                  </button>
                );
              })}
              <div className="hairline-t mx-3 mt-1 pt-2 pb-2">
                {/* 「強風格」是改寫強度不是風格名——描述直接寫在選項裡，
                    用語對齊 my voice（保守改寫／強風格），避免跟上面的風格清單混淆 */}
                <div className="mb-1.5 text-[10.5px]" style={{ color: "var(--ink-4)" }}>改多大（兩種都會換成上面選的風格）</div>
                <div className="grid grid-cols-2 gap-1">
                  {([
                    ["faithful", "保守改寫", "段落不動，只調說法與節奏"],
                    ["strong", "強風格", "可重排段落，帶舊文再校一次"],
                  ] as const).map(([value, label, desc]) => (
                    <button
                      key={value}
                      onClick={() => selectMode(value)}
                      className="rounded-md px-2 py-1.5 text-left"
                      style={{
                        color: mode === value ? "var(--accent)" : "var(--ink-3)",
                        background: mode === value ? "var(--accent-soft)" : "var(--canvas-dim)",
                        border: `1px solid ${mode === value ? "var(--accent)" : "var(--line-2)"}`,
                      }}
                    >
                      <div className="text-[11.5px] font-medium">{label}</div>
                      <div className="text-[9.5px] leading-tight mt-0.5" style={{ color: "var(--ink-4)" }}>{desc}</div>
                    </button>
                  ))}
                </div>
              </div>
              <div className="hairline-t mt-1 pt-1">
                <Link
                  href="/writing-styles"
                  className="block px-3 py-2 text-[12px] hover:bg-black/5"
                  style={{ color: "var(--ink-3)" }}
                >
                  管理風格…
                </Link>
              </div>
            </>
          )}
        </div>
      )}
    </div>
  );
}
