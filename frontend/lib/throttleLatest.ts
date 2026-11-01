/**
 * 串流畫面節流（審查 #57）：AI 回答每來一個 token 就 setState，整段對話跟著重畫；
 * 回答越長每個 token 越貴。改成「最多每 ms 毫秒畫一次、最後一次一定會畫到」。
 *
 *   const paint = throttleLatest(() => setText(buf), 33);
 *   每來一段：buf += delta; paint.schedule();
 *   要寫最終結果前：paint.cancel()（免得排隊中的那次晚一步蓋掉最終結果）
 */
export function throttleLatest(fn: () => void, ms = 33) {
  let timer: ReturnType<typeof setTimeout> | null = null;
  let last = 0;
  const run = () => {
    timer = null;
    last = performance.now();
    fn();
  };
  return {
    schedule() {
      if (timer !== null) return;
      timer = setTimeout(run, Math.max(0, ms - (performance.now() - last)));
    },
    cancel() {
      if (timer !== null) clearTimeout(timer);
      timer = null;
    },
  };
}
