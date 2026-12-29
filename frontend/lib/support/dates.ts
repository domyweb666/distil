/** 支援對話的時間寫法：「下午 3:20」「昨天」「12 月 18 日」。 */

/** 官網的時間可能帶微秒，舊的 WebKit 只吃到毫秒 */
export function parseTime(iso: string): number {
  return new Date(iso.replace(/(\.\d{3})\d+/, "$1")).getTime();
}

const startOfDay = (t: number) => new Date(t).setHours(0, 0, 0, 0);

export function timeLabel(t: number): string {
  const d = new Date(t);
  const h = d.getHours();
  return `${h < 12 ? "上午" : "下午"} ${h % 12 || 12}:${String(d.getMinutes()).padStart(2, "0")}`;
}

export function dayLabel(t: number, now = Date.now()): string {
  // 四捨五入：日光節約時間那天只有 23 或 25 小時
  const days = Math.round((startOfDay(now) - startOfDay(t)) / 86_400_000);
  if (days === 0) return "今天";
  if (days === 1) return "昨天";
  const d = new Date(t);
  const label = `${d.getMonth() + 1} 月 ${d.getDate()} 日`;
  return d.getFullYear() === new Date(now).getFullYear() ? label : `${d.getFullYear()} 年 ${label}`;
}

/** 清單右邊那格：今天的寫時間，其他寫日期 */
export function rowLabel(t: number, now = Date.now()): string {
  if (now - t < 60_000) return "剛剛";
  const day = dayLabel(t, now);
  return day === "今天" ? timeLabel(t) : day;
}
