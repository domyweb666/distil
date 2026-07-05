"use client";

import { useState, useEffect } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";

export function StyleRefineDialog({
  open,
  onClose,
  onApply,
  applying,
}: {
  open: boolean;
  onClose: () => void;
  onApply: (styleId: string) => void;
  applying: boolean;
}) {
  const [selected, setSelected] = useState<string | null>(null);

  const { data: styles, isLoading } = useQuery({
    queryKey: ["writing-styles"],
    queryFn: () => api.writingStyles.list(),
    enabled: open,
    staleTime: 15_000,
  });

  // 開啟時自動選中唯一（或第一個）可用風格；只有一個風格還要手動點才能按，是多餘的一步
  useEffect(() => {
    if (!open || !styles) return;
    const usable = styles.filter((s) => s.name && s.style_profile);
    setSelected((prev) => (prev && usable.some((s) => s.id === prev)) ? prev : (usable[0]?.id ?? null));
  }, [open, styles]);

  if (!open) return null;

  // 只有「已命名且已訓練出畫像」的風格才能用來潤飾
  const usable = (styles ?? []).filter((s) => s.name && s.style_profile);
  const untrained = (styles ?? []).filter((s) => s.name && !s.style_profile);

  return (
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center p-4"
      style={{ background: "rgba(0,0,0,0.35)" }}
      onClick={applying ? undefined : onClose}
    >
      <div
        className="rounded-2xl w-full max-w-md flex flex-col"
        style={{ background: "var(--paper)", border: "1px solid var(--line)", maxHeight: "80vh" }}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="px-5 py-4 hairline-b flex items-center gap-2">
          <span className="material-symbols-outlined" style={{ fontSize: 20, color: "var(--accent)" }}>brush</span>
          <div className="font-medium" style={{ fontSize: 15, color: "var(--ink)" }}>風格潤飾</div>
          <div className="text-[11px] ml-auto" style={{ color: "var(--ink-4)" }}>
            用你的風格把整篇重寫一遍
          </div>
        </div>

        <div className="px-5 py-4 overflow-y-auto flex-1">
          {isLoading ? (
            <div className="text-[12.5px] py-8 text-center" style={{ color: "var(--ink-4)" }}>載入風格中⋯</div>
          ) : usable.length === 0 ? (
            <div className="text-[12.5px] py-6 text-center leading-relaxed" style={{ color: "var(--ink-3)" }}>
              還沒有可用的風格。
              <br />
              先到{" "}
              <Link href="/writing-styles" className="underline" style={{ color: "var(--accent)" }}>
                寫作風格
              </Link>{" "}
              貼上你的文稿並完成訓練與命名。
            </div>
          ) : (
            <div className="flex flex-col gap-2">
              {usable.map((s) => {
                const on = selected === s.id;
                return (
                  <button
                    key={s.id}
                    onClick={() => setSelected(s.id)}
                    className="w-full text-left px-3 py-2.5 rounded-xl transition-colors"
                    style={{
                      background: on ? "var(--accent-soft)" : "var(--canvas-dim)",
                      border: `1px solid ${on ? "var(--accent)" : "transparent"}`,
                    }}
                  >
                    <div className="flex items-center gap-2">
                      <span className="font-medium" style={{ fontSize: 13.5, color: "var(--ink)" }}>{s.name}</span>
                      <span className="font-mono text-[10px] ml-auto" style={{ color: "var(--ink-4)" }}>
                        抓到 {Math.round(s.readiness)}%
                      </span>
                    </div>
                    {s.style_profile?.tone && (
                      <div className="text-[11.5px] mt-1 leading-relaxed" style={{ color: "var(--ink-3)",
                        display: "-webkit-box", WebkitLineClamp: 2, WebkitBoxOrient: "vertical", overflow: "hidden" }}>
                        {s.style_profile.tone}
                      </div>
                    )}
                  </button>
                );
              })}
              {untrained.length > 0 && (
                <div className="text-[11px] mt-1" style={{ color: "var(--ink-4)" }}>
                  {untrained.map((s) => s.name).join("、")} 尚未訓練，無法使用。
                </div>
              )}
            </div>
          )}
        </div>

        <div className="px-5 py-3 hairline-t flex items-center gap-2">
          <Link
            href="/writing-styles"
            className="text-[12px]"
            style={{ color: "var(--ink-3)" }}
          >
            管理風格
          </Link>
          <div className="flex-1" />
          <button
            onClick={onClose}
            disabled={applying}
            className="btn shrink-0"
            style={{ fontSize: 12, background: "var(--canvas-dim)", color: "var(--ink-3)", border: "1px solid var(--line-2)" }}
          >
            取消
          </button>
          <button
            onClick={() => selected && onApply(selected)}
            disabled={!selected || applying}
            className="btn btn-ink shrink-0"
            style={{ fontSize: 12, opacity: !selected || applying ? 0.5 : 1 }}
          >
            {applying ? "潤飾中⋯約 30–60 秒" : "用此風格重寫"}
          </button>
        </div>
      </div>
    </div>
  );
}
