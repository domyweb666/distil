"use client";

import ImportPanel from "@/components/import/ImportPanel";

export default function ImportPage() {
  return (
    <div className="px-10 py-8 max-w-2xl">
      {/* Header */}
      <div className="mb-8">
        <div
          className="font-mono text-[11px] uppercase tracking-[0.18em] mb-1"
          style={{ color: "var(--ink-3)" }}
        >
          新增筆記
        </div>
        <h1 className="font-serif" style={{ fontSize: 34, letterSpacing: "-0.01em" }}>匯入</h1>
      </div>

      <ImportPanel />
    </div>
  );
}
