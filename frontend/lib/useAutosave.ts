/**
 * useAutosave — 共用的 debounce 自動儲存 hook。
 *
 * 用法：
 *   const autosave = useAutosave(1000);
 *   // 內容變動時：
 *   autosave.schedule(() => save(currentValue));
 *   // 失焦 / 關閉前想立刻存：
 *   autosave.flush();
 *
 * 行為：
 *   - schedule()：登記一個存檔動作，delay 毫秒後若無新動作就執行；
 *     期間再呼叫會覆蓋成最新的那個（debounce）。
 *   - flush()：立刻執行尚未觸發的存檔，並清掉計時器。
 *   - 元件 unmount 時自動 flush，避免打到一半離開頁面就掉資料。
 */
import { useCallback, useEffect, useRef } from "react";

type SaveFn = () => void;

export function useAutosave(delay = 1000) {
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pending = useRef<SaveFn | null>(null);

  const run = useCallback(() => {
    if (timer.current) {
      clearTimeout(timer.current);
      timer.current = null;
    }
    const fn = pending.current;
    pending.current = null;
    fn?.();
  }, []);

  const schedule = useCallback(
    (fn: SaveFn) => {
      pending.current = fn;
      if (timer.current) clearTimeout(timer.current);
      timer.current = setTimeout(run, delay);
    },
    [delay, run]
  );

  // flush 立刻執行；若無 pending 則無動作
  const flush = useCallback(() => {
    if (pending.current) run();
  }, [run]);

  // cancel 丟棄尚未觸發的存檔（例如使用者按了取消、要還原內容）
  const cancel = useCallback(() => {
    if (timer.current) {
      clearTimeout(timer.current);
      timer.current = null;
    }
    pending.current = null;
  }, []);

  // unmount 時 flush（用 ref 取最新的 pending，不放進 deps 以免重綁）
  useEffect(
    () => () => {
      if (timer.current) clearTimeout(timer.current);
      pending.current?.();
    },
    []
  );

  return { schedule, flush, cancel };
}
