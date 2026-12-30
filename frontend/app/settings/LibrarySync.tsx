"use client";

import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type SyncStatus } from "@/lib/api";
import { ask } from "@/lib/confirm";
import { confirmKeepLocal, formatWhen, resolveSync, SYNC_QUERY_KEY, syncErrorText, useSyncStatus } from "@/lib/librarySync";
import { toast } from "@/lib/toast";
import { Icon } from "@/components/ui/Icon";

export const SYNC_ANCHOR = "library-sync";

function describe(s: SyncStatus): { text: string; warn?: boolean } {
  if (s.busy === "pushing") return { text: "正在寫進同步資料夾，筆記多的話要幾十秒⋯" };
  if (s.busy === "loading") return { text: "正在載入另一台的筆記庫⋯" };
  const who = s.remote ? `「${s.remote.device_name}」` : "另一台電腦";
  switch (s.state) {
    case "synced": return { text: "這台和同步資料夾的內容一樣。" };
    case "local_changed": return { text: "這台有新的內容還沒寫出去。每 30 分鐘寫一次，關掉筍記時也會寫。" };
    case "empty": return { text: "資料夾裡還沒有筆記庫，這台也還沒有筆記。種下第一則後就會開始同步。" };
    case "remote_newer": return { text: `${who}有比較新的筆記庫。`, warn: true };
    case "conflict": return { text: `這台和${who}各有不同的內容，要選一份。選好之前不會同步。`, warn: true };
    case "downloading": return { text: `${who}的新版本還在傳，等雲端程式同步好就能載入。`, warn: true };
    default: return { text: s.error || "目前沒辦法同步。", warn: true };
  }
}

export function LibrarySyncCard() {
  const qc = useQueryClient();
  const { data: s, isError } = useSyncStatus();
  const [busy, setBusy] = useState(false);
  const [manual, setManual] = useState("");
  const [showManual, setShowManual] = useState(false);
  const enabled = !!s?.enabled;
  const { data: providers } = useQuery({
    queryKey: ["sync-providers"],
    queryFn: () => api.sync.providers(),
    enabled: !!s && !enabled,
    staleTime: 0,
  });

  const act = async (call: () => Promise<SyncStatus>, failed: string) => {
    setBusy(true);
    try {
      await qc.cancelQueries({ queryKey: SYNC_QUERY_KEY });
      qc.setQueryData(SYNC_QUERY_KEY, await call());
    } catch (e) {
      toast(`${failed}：${syncErrorText(e)}`, { tone: "error", duration: 8000 });
      void qc.invalidateQueries({ queryKey: SYNC_QUERY_KEY });
    } finally {
      setBusy(false);
    }
  };

  const enable = (folder: string) => act(() => api.sync.enable(folder), "沒有設定成功");

  const pick = async () => {
    setBusy(true);
    let path: string | null = null;
    try {
      path = (await api.sync.pickFolder()).path;
    } catch (e) {
      toast(syncErrorText(e), { tone: "error" });
      setShowManual(true);
    }
    setBusy(false);
    if (path) await enable(path);
  };

  const stop = async () => {
    const yes = await ask({
      title: "停止同步？",
      body: "這台的筆記都還在。同步資料夾裡的檔案不會刪，別台電腦可以繼續用。",
      confirmLabel: "停止同步",
    });
    if (yes) await act(() => api.sync.disable(), "沒有停下來");
  };

  const resolve = async (action: "load" | "keep_local") => {
    if (!s) return;
    if (action === "keep_local" && !(await confirmKeepLocal(s))) return;
    setBusy(true);
    await resolveSync(qc, s, action);
    setBusy(false);
  };

  const off = busy || !!s?.busy;
  const info = s && enabled ? describe(s) : null;

  return (
    <div className="paper rounded-2xl px-5 py-4">
      <p className="text-sm mb-4" style={{ color: "var(--ap-text-body)" }}>
        選一個雲端硬碟的資料夾，筍記會把整個筆記庫放一份進去。在另一台電腦選同一個資料夾，打開時就能接著用。
      </p>

      {!s ? (
        <p className="text-sm" style={{ color: isError ? "var(--ap-warning)" : "var(--ap-text-2)" }}>
          {isError ? "讀不到同步狀態。" : "讀取狀態中⋯"}
        </p>
      ) : !enabled ? (
        <>
          <div className="flex gap-2 flex-wrap">
            {providers?.map((p) => (
              <button
                key={p.path}
                type="button"
                disabled={off}
                onClick={() => enable(p.path)}
                title={p.path}
                className="btn btn-soft inline-flex items-center gap-1.5"
              >
                <Icon name="cloud_done" size={16} />
                用 {p.name}
              </button>
            ))}
            <button type="button" disabled={off} onClick={pick} className="btn btn-soft inline-flex items-center gap-1.5">
              <Icon name="folder_open" size={16} />
              選其他資料夾
            </button>
            {!showManual && (
              <button type="button" onClick={() => setShowManual(true)} className="btn btn-ghost">貼上路徑</button>
            )}
          </div>
          {showManual && (
            <form
              className="flex gap-2 mt-3"
              onSubmit={(e) => { e.preventDefault(); if (manual.trim()) void enable(manual); }}
            >
              <input
                className="input flex-1 min-w-0"
                aria-label="同步資料夾的路徑"
                placeholder="例如 D:\Dropbox"
                value={manual}
                onChange={(e) => setManual(e.target.value)}
              />
              <button type="submit" disabled={off || !manual.trim()} className="btn btn-soft shrink-0">使用</button>
            </form>
          )}
          <p className="text-xs mt-3" style={{ color: "var(--ap-text-2)" }}>
            Dropbox、Google 雲端硬碟、OneDrive、iCloud、Box、MEGA、Nextcloud、Synology Drive 裝好後會自動出現在這裡。其他服務只要在電腦上有同步資料夾，用「選其他資料夾」也可以。
          </p>
        </>
      ) : (
        <>
          <div className="text-sm break-all" style={{ color: "var(--ap-text-2)" }}>{s.folder}</div>
          <p
            role="status"
            className="text-sm mt-2 flex items-start gap-1.5"
            style={{ color: info!.warn ? "var(--ap-warning)" : "var(--ap-text-body)" }}
          >
            <Icon name={info!.warn ? "warning" : off ? "hourglass_top" : "sync"} className="shrink-0" size={14} style={{ marginTop: 3 }} />
            <span className="min-w-0 break-words">{info!.text}</span>
          </p>
          <div className="flex gap-2 flex-wrap mt-3">
            {(s.state === "remote_newer" || s.state === "conflict") && (
              <button type="button" disabled={off} onClick={() => resolve("load")} className="btn btn-ink">用另一台的</button>
            )}
            {["remote_newer", "conflict", "downloading"].includes(s.state) ? (
              <button type="button" disabled={off} onClick={() => resolve("keep_local")} className="btn btn-soft">用這台的</button>
            ) : (
              <button
                type="button"
                disabled={off}
                onClick={() => act(() => api.sync.now(), "沒有同步成功")}
                className="btn btn-soft inline-flex items-center gap-1.5"
              >
                <Icon name="sync" size={16} />
                立即同步
              </button>
            )}
            <button type="button" disabled={off} onClick={stop} className="btn btn-ghost">停止同步</button>
          </div>
          {s.last_push_at && (
            <p className="text-xs mt-3 tabular-nums" style={{ color: "var(--ap-text-2)" }}>
              這台上次寫進資料夾：{formatWhen(s.last_push_at)}
            </p>
          )}
        </>
      )}

      <p className="text-xs mt-3" style={{ color: "var(--ap-text-2)" }}>
        一次用一台。換電腦前先關掉筍記，等雲端程式傳完，再打開另一台。兩台同時改的話內容不會合併，要選一份。同步的檔案沒有加密，請選自己帳號的私人資料夾。API 金鑰和整合服務的登入不會放進去。
      </p>
    </div>
  );
}
