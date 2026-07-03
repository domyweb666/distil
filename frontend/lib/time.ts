/**
 * Time utilities matching the design handoff's "ago" format.
 * Uses Intl.RelativeTimeFormat where available.
 */

/**
 * 後端一律用 Python `datetime.utcnow().isoformat()`，字串沒有 'Z'／時區標記。
 * JS 的 `new Date()` 對無時區標記的字串會當本地時間解析，導致顯示時間少了整個
 * UTC 偏移量（台灣少 8 小時）。這裡補 'Z' 強制當 UTC 解析；已帶時區標記的字串維持原樣。
 */
export function parseUTC(iso: string): Date {
  if (!iso) return new Date(NaN);
  const hasTZ = /Z$|[+-]\d{2}:?\d{2}$/.test(iso);
  return new Date(hasTZ ? iso : iso + "Z");
}

export function formatAgo(iso: string): string {
  const now = Date.now();
  const then = parseUTC(iso).getTime();
  const diffMs = now - then;
  const diffSec = Math.floor(diffMs / 1000);
  const diffMin = Math.floor(diffSec / 60);
  const diffHr = Math.floor(diffMin / 60);
  const diffDay = Math.floor(diffHr / 24);

  if (diffSec < 60) return "剛剛";
  if (diffMin < 60) return `${diffMin} 分鐘前`;
  if (diffHr < 3) return `${diffHr} 小時前`;

  const now_d = new Date();
  const then_d = parseUTC(iso);
  const todayStart = new Date(now_d.getFullYear(), now_d.getMonth(), now_d.getDate());
  const yesterdayStart = new Date(todayStart.getTime() - 86_400_000);

  if (then_d >= todayStart) {
    return `今天 ${String(then_d.getHours()).padStart(2, "0")}:${String(then_d.getMinutes()).padStart(2, "0")}`;
  }
  if (then_d >= yesterdayStart) return "昨天";
  if (diffDay < 7) return `${diffDay} 天前`;
  if (diffDay < 14) return "上週";
  if (diffDay < 31) return `${Math.floor(diffDay / 7)} 週前`;
  return `${Math.floor(diffDay / 30)} 個月前`;
}

export function getISOWeek(d = new Date()): number {
  const target = new Date(d.valueOf());
  const dayNr = (d.getDay() + 6) % 7; // Mon=0 Sun=6
  target.setDate(target.getDate() - dayNr + 3);
  const firstThursday = target.valueOf();
  target.setMonth(0, 1);
  if (target.getDay() !== 4) {
    target.setMonth(0, 1 + ((4 - target.getDay()) + 7) % 7);
  }
  return 1 + Math.ceil((firstThursday - target.valueOf()) / 604_800_000);
}

export const ZH_WEEKDAYS = ["日", "一", "二", "三", "四", "五", "六"] as const;
