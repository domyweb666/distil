"use client";

import { useRef, useState, useEffect } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";

interface CaptureProps {
  onToast?: (msg: string, ok?: boolean) => void;
}

export function Capture({ onToast }: CaptureProps) {
  const [val, setVal] = useState("");
  const ref = useRef<HTMLTextAreaElement>(null);
  const qc = useQueryClient();

  // Auto-resize
  useEffect(() => {
    if (!ref.current) return;
    ref.current.style.height = "auto";
    ref.current.style.height =
      Math.max(96, Math.min(320, ref.current.scrollHeight)) + "px";
  }, [val]);

  const { mutate: createNote, isPending } = useMutation({
    mutationFn: (content: string) =>
      api.notes.create({ raw_content: content, source_type: "text" }),
    onSuccess: () => {
      setVal("");
      qc.invalidateQueries({ queryKey: ["notes"] });
      qc.invalidateQueries({ queryKey: ["notes-stats"] });
      onToast?.("已擷取，排入 AI 分析佇列", true);
    },
    onError: (e: Error) => onToast?.(e.message || "擷取失敗", false),
  });

  const submit = () => {
    const trimmed = val.trim();
    if (!trimmed || isPending) return;
    createNote(trimmed);
  };

  const onKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
      e.preventDefault();
      submit();
    }
  };

  return (
    <div className="paper" style={{ padding: "28px 32px" }}>
      <textarea
        ref={ref}
        value={val}
        onChange={(e) => setVal(e.target.value)}
        onKeyDown={onKeyDown}
        className="capture"
        placeholder="放置想法⋯"
        style={{ minHeight: 96 }}
      />
      <div className="flex items-center justify-between mt-4 pt-4 hairline-t">
        <span className="text-[12px] font-mono" style={{ color: "var(--ink-4)" }}>
          標記 #tag
        </span>
        <div className="flex items-center gap-3">
          <span className="font-mono text-[11px]" style={{ color: "var(--ink-4)" }}>
            ⌘ + ↵ 送出
          </span>
          <button
            type="button"
            onClick={submit}
            disabled={!val.trim() || isPending}
            className="btn btn-ink"
            style={{ opacity: !val.trim() || isPending ? 0.5 : 1 }}
          >
            <span className="material-symbols-outlined msf" style={{ fontSize: 16 }}>
              auto_awesome
            </span>
            {isPending ? "傳送中…" : "擷取並分析"}
          </button>
        </div>
      </div>
    </div>
  );
}
