"use client";

import { toast } from "@/lib/toast";

/**
 * 延後刪＋復原（上一輪審查 #3／#4、這輪 #30）：按刪除當下只把東西從畫面藏起來，
 * 6 秒後才真的打 API；toast 上的「復原」在這段時間內把它放回去。
 * 計時器掛在模組層，離開頁面也照樣會刪，不會因為切頁就漏刪。
 */
export function deferDelete({
  message,
  hide,
  restore,
  commit,
  ms = 6000,
}: {
  message: string;
  hide: () => void;
  restore: () => void;
  commit: () => Promise<unknown> | void;
  ms?: number;
}) {
  hide();
  const timer = window.setTimeout(() => {
    Promise.resolve(commit()).catch((e: unknown) => {
      restore();
      toast(e instanceof Error ? e.message : "刪除失敗，已放回去", { tone: "error" });
    });
  }, ms);
  toast(message, {
    tone: "info",
    duration: ms,
    action: {
      label: "復原",
      run: () => {
        window.clearTimeout(timer);
        restore();
      },
    },
  });
}
