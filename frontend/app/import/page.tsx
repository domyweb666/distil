"use client";

import ImportPanel from "@/components/import/ImportPanel";

export default function ImportPage() {
  return (
    <div className="page page-narrow">
      <div className="page-head">
        <h1 className="page-title">匯入</h1>
        <span className="text-sm" style={{ color: "var(--ap-text-2)" }}>從檔案、資料夾或其他筆記軟體搬進來</span>
      </div>

      <ImportPanel />
    </div>
  );
}
