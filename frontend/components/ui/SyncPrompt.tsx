"use client";

import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { confirmKeepLocal, formatWhen, resolveSync, SYNC_QUERY_KEY, useSyncStatus } from "@/lib/librarySync";
import { Dialog } from "@/components/ui/Dialog";

/** 同步資料夾裡有另一台的新版時跳出來問。掛在 AppShell，全站一份。 */
export function SyncPrompt() {
  const qc = useQueryClient();
  const { data: s } = useSyncStatus();
  const [working, setWorking] = useState<"load" | "keep_local" | null>(null);
  const [confirming, setConfirming] = useState(false);
  if (!s?.remote || (!s.prompt && !working) || confirming) return null;

  const conflict = s.state === "conflict";
  const { device_name, created_at, notes, drafts } = s.remote;

  const run = async (action: "load" | "keep_local") => {
    setWorking(action);
    const ok = await resolveSync(qc, s, action);
    // 載入成功後整頁會重新整理，對話框留著擋住舊畫面
    if (!ok || action === "keep_local") setWorking(null);
  };
  const keepLocal = async () => {
    setConfirming(true);
    const yes = await confirmKeepLocal(s);
    setConfirming(false);
    if (yes) await run("keep_local");
  };
  const later = async () => {
    try {
      qc.setQueryData(SYNC_QUERY_KEY, await api.sync.dismiss());
    } catch {
      /* 後端沒回應：下次輪詢再問 */
    }
  };

  const title = working === "load" ? "正在載入⋯"
    : working ? "正在寫進同步資料夾⋯"
    : !conflict ? "另一台電腦有比較新的筆記庫"
    : s.first_time ? "兩台電腦各有一份筆記庫"
    : "兩台電腦都改過筆記庫";

  return (
    <Dialog
      onClose={later}
      label={title}
      dismissible={!working}
      className="dialog pop-in w-full max-w-[460px] gap-2.5 px-6 pt-5 pb-4"
    >
      <div className="dialog-title">{title}</div>
      <p className="leading-normal">
        「{device_name}」在 {formatWhen(created_at)} 同步了一份，有 {notes.toLocaleString()} 則筆記、{drafts.toLocaleString()} 篇文章。
      </p>
      <p className="leading-normal">
        {working
          ? "筆記多的話要幾十秒，先別關視窗。"
          : conflict
          ? "兩份沒辦法自動合併，要選一份繼續用。沒選的那份會另外留著。"
          : "這台從上次同步後沒有改過，可以直接換成新的。"}
      </p>
      {!working && (
        <div className="dialog-actions mt-1">
          <button type="button" onClick={later} className="btn btn-soft">先不處理</button>
          {conflict && <button type="button" onClick={keepLocal} className="btn btn-soft">用這台的</button>}
          <button type="button" onClick={() => run("load")} className="btn btn-ink">
            {conflict ? "用另一台的" : "載入"}
          </button>
        </div>
      )}
    </Dialog>
  );
}
