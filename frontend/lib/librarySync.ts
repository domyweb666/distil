"use client";

import { useQuery, type QueryClient } from "@tanstack/react-query";
import { api, type SyncStatus } from "@/lib/api";
import { ask } from "@/lib/confirm";
import { toast } from "@/lib/toast";

export const SYNC_QUERY_KEY = ["library-sync"] as const;

/** 後端每分鐘比對一次資料夾；正在寫出或載入時看勤一點 */
export function useSyncStatus() {
  return useQuery({
    queryKey: SYNC_QUERY_KEY,
    queryFn: () => api.sync.get(),
    refetchInterval: (q) => (q.state.data?.busy ? 2_000 : 20_000),
  });
}

/** 後端錯誤是 {"detail":"中文說明"}，只取說明 */
export function syncErrorText(e: unknown): string {
  const msg = e instanceof Error ? e.message : String(e);
  try {
    const detail = (JSON.parse(msg) as { detail?: unknown }).detail;
    if (typeof detail === "string") return detail;
  } catch {
    /* 不是 JSON，照原文 */
  }
  return msg.slice(0, 200);
}

export function formatWhen(seconds: number): string {
  return new Date(seconds * 1000).toLocaleString("zh-TW", {
    month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false,
  });
}

/** 載入另一台的，或以這台為準。成功回 true；載入成功會重新整理整個 app。 */
export async function resolveSync(qc: QueryClient, s: SyncStatus, action: "load" | "keep_local"): Promise<boolean> {
  if (!s.remote) return false;
  try {
    const r = await api.sync.resolve(action, s.remote.id);
    qc.setQueryData(SYNC_QUERY_KEY, r);
    if (action === "load") {
      toast("載入好了，正在重新整理", { tone: "ok" });
      window.setTimeout(() => window.location.reload(), 1200);
    } else {
      toast("已經用這台的內容更新同步資料夾", { tone: "ok" });
    }
    return true;
  } catch (e) {
    toast(`沒有完成：${syncErrorText(e)}`, { tone: "error", duration: 8000 });
    void qc.invalidateQueries({ queryKey: SYNC_QUERY_KEY });
    return false;
  }
}

/** 會讓另一台的內容不再是主要版本，先確認 */
export function confirmKeepLocal(s: SyncStatus): Promise<boolean> {
  return ask({
    title: "用這台的筆記庫？",
    body: `「${s.remote?.device_name ?? "另一台"}」下次打開筍記時，會被問要不要換成這台的內容。它那一份會留在同步資料夾裡，不會刪掉。`,
    confirmLabel: "用這台的",
    danger: true,
  });
}
