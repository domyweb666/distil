"use client";

import { useEffect, useRef } from "react";
import { basePose, blend, poseAt, renderChar, VIEW_BOX, VIEW_RATIO, type MascotAction, type PointDir } from "./pose";

/**
 * 筍子火柴人。用在空狀態、等待、失敗、暫停這類「系統現在在幹嘛」的地方，
 * 不放進編輯器與閱讀區。
 *
 * 每幀直接改 <g> 的內容，不經 React 重繪；系統開了「減少動態效果」就只畫一張靜止姿勢。
 */

interface Props {
  action?: MascotAction;
  /** 只有 action="point" 會用到 */
  dir?: PointDir;
  /** 高度（px），寬度照比例 */
  size?: number;
  className?: string;
  /** 給螢幕報讀器的說明；不給就當裝飾（旁邊已有文字時用這個） */
  label?: string;
  /** 四肢顏色；預設跟內文字色。放在反色底上時要指定 */
  color?: string;
}

const BLEND_SEC = 0.28;
const FRAME_MS = 33;
/** 靜止時取哪個時間點的姿勢：動作做到位的那一瞬間 */
const STILL_T = 0.35;

export function Mascot({ action = "idle", dir = "right", size = 120, className, label, color = "var(--ap-text)" }: Props) {
  const gRef = useRef<SVGGElement | null>(null);
  const st = useRef({ action, dir, clock: 0, start: 0, from: basePose(), switchAt: -1, shown: basePose() });

  useEffect(() => {
    const s = st.current;
    if (s.action !== action || s.dir !== dir) {
      s.from = s.shown; s.switchAt = s.clock; s.start = s.clock; s.action = action; s.dir = dir;
    }

    let reduce = false;
    try { reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches; } catch { /* 查不到就照常動 */ }
    if (reduce) {
      s.shown = poseAt(action, STILL_T, dir);
      if (gRef.current) gRef.current.innerHTML = renderChar(s.shown);
      return;
    }

    let raf = 0, last: number | null = null, lastDraw = 0;
    const frame = (ts: number) => {
      if (last === null) last = ts;
      s.clock += Math.min(0.05, (ts - last) / 1000);
      last = ts;
      if (ts - lastDraw >= FRAME_MS && gRef.current) {
        lastDraw = ts;
        let p = poseAt(s.action, s.clock - s.start, s.dir);
        if (s.switchAt >= 0) {
          const k = (s.clock - s.switchAt) / BLEND_SEC;
          if (k < 1) p = blend(s.from, p, k * k * (3 - 2 * k)); else s.switchAt = -1;
        }
        s.shown = p;
        gRef.current.innerHTML = renderChar(p);
      }
      raf = requestAnimationFrame(frame);
    };
    raf = requestAnimationFrame(frame);
    // 視窗被蓋住或縮小時瀏覽器不發動畫幀：等不到第一幀就先畫一張到位的姿勢，
    // 免得畫面停在上一個動作（例如「思考」的畫面配上「失敗」的文字）
    const fallback = window.setTimeout(() => {
      if (last !== null || !gRef.current) return;
      s.shown = poseAt(s.action, STILL_T, s.dir);
      s.switchAt = -1;
      gRef.current.innerHTML = renderChar(s.shown);
    }, 300);
    return () => { cancelAnimationFrame(raf); window.clearTimeout(fallback); };
  }, [action, dir]);

  return (
    <svg
      viewBox={VIEW_BOX}
      width={Math.round(size * VIEW_RATIO)}
      height={size}
      className={className}
      style={{ display: "block", flexShrink: 0, color, overflow: "visible" }}
      role={label ? "img" : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
    >
      <g ref={gRef} />
    </svg>
  );
}
