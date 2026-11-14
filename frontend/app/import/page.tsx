"use client";

import ImportPanel from "@/components/import/ImportPanel";

export default function ImportPage() {
  return (
    <div className="px-10 py-8 max-w-2xl">
      {/* Header */}
      <div className="mb-8">
        <div
          className="tabular-nums text-xs uppercase tracking-[0.18em] mb-1"
          style={{ color: "var(--ap-text-2)" }}
        >
          新增筆記
        </div>
        <h1 className="page-title">匯入</h1>
      </div>

      <ImportPanel />
    </div>
  );
}
