"use client";

/**
 * 8 格進度：數的是子題裡「還沒寫進文章的筆記」，滿格就夠寫一篇。
 * 比 75% 長條好數，一眼看得出還差幾則。
 */
export function Pips({
  filled, total = 8, size = "sm", label,
}: { filled: number; total?: number; size?: "sm" | "lg"; label?: string }) {
  const n = Math.max(0, Math.min(total, filled));
  const ripe = filled >= total;
  return (
    <span
      className={`pips pips-${size}${ripe ? " is-ripe" : ""}`}
      role="img"
      aria-label={label ?? (ripe ? `${filled} 則還沒寫進文章，夠寫一篇了` : `${filled} / ${total} 則，再 ${total - filled} 則就夠寫一篇`)}
    >
      {Array.from({ length: total }, (_, i) => (
        <span key={i} className={i < n ? "pip on" : "pip"} />
      ))}
    </span>
  );
}
