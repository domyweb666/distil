"use client";

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import { Mascot } from "@/components/mascot/Mascot";
import { Icon } from "@/components/ui/Icon";
import { useEscape } from "@/lib/escapeStack";
import type { MascotAction, PointDir } from "@/components/mascot/pose";
import type { CoachStep } from "./steps";

/**
 * 聚光燈：畫面變暗、目標被挖洞照亮、旁邊一張說明卡。
 *
 * 洞是一個 fixed 的方塊，用超大的 box-shadow 當遮罩——位置與大小走 CSS transition，
 * 換步驟時洞是滑過去的。外層蓋滿整個視窗攔下所有點擊，洞裡的元件也點不到。
 * 目標座標在捲動、縮放視窗、目標或整頁大小改變時重量（一幀最多一次），另有慢速保底輪詢；
 * 只有換步驟那一下用滑的，其餘時候洞直接貼著目標。
 */

/** 所有數值集中在這裡 */
const STYLE = {
  maskLight: 0.55,
  maskDark: 0.65,
  holePadding: 8,
  holeRadiusMax: 16,
  glowWidth: 3,
  glowBlur: 12,
  move: "0.45s cubic-bezier(0.3, 1.25, 0.5, 1)",
  fadeMs: 250,
  cardWidth: 340,
  cardGap: 16,
  edge: 16,
  typeMs: 30,
  punctuationPauseMs: 120,
  /** 目標沒出現就跳下一步；剛切頁的那一步多等一下（頁面要載入） */
  waitMs: 600,
  waitAfterRouteMs: 5000,
  /** 換步驟後洞滑過去的時間；過了就直接貼著目標，不再走動畫 */
  slideMs: 500,
  /** 保底重量的間隔：目標被推動但大小沒變時，ResizeObserver 不會通知 */
  pollMs: 250,
};
const PUNCTUATION = "，。、！？；：,.!?;:";

type Rect = { x: number; y: number; w: number; h: number };
type Side = "right" | "left" | "below" | "above" | "center";

function sameRect(a: Rect | null, b: Rect | null) {
  if (!a || !b) return a === b;
  return Math.abs(a.x - b.x) < 0.5 && Math.abs(a.y - b.y) < 0.5 && Math.abs(a.w - b.w) < 0.5 && Math.abs(a.h - b.h) < 0.5;
}

function useReducedMotion() {
  const [reduce, setReduce] = useState(false);
  useEffect(() => {
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
    const sync = () => setReduce(mq.matches);
    sync();
    mq.addEventListener("change", sync);
    return () => mq.removeEventListener("change", sync);
  }, []);
  return reduce;
}

/** 打字機：回傳目前顯示到第幾個字、是否打完、一次顯示全文 */
function useTypewriter(text: string, enabled: boolean) {
  const [n, setN] = useState(enabled ? 0 : text.length);
  useEffect(() => { setN(enabled ? 0 : text.length); }, [text, enabled]);
  useEffect(() => {
    if (n >= text.length) return;
    const pause = n > 0 && PUNCTUATION.includes(text[n - 1]) ? STYLE.punctuationPauseMs : 0;
    const t = setTimeout(() => setN((v) => v + 1), STYLE.typeMs + pause);
    return () => clearTimeout(t);
  }, [n, text]);
  return { shown: text.slice(0, n), done: n >= text.length, finish: () => setN(text.length) };
}

/** 卡片放哪：永遠不遮住洞。窄的目標優先放左右，寬的優先放上下 */
function placeCard(hole: Rect | null, cardH: number, vw: number, vh: number): { left: number; top: number; side: Side } {
  const W = Math.min(STYLE.cardWidth, vw - STYLE.edge * 2), G = STYLE.cardGap, E = STYLE.edge;
  const clampX = (x: number) => Math.max(E, Math.min(vw - W - E, x));
  const clampY = (y: number) => Math.max(E, Math.min(vh - cardH - E, y));
  if (!hole) return { left: clampX((vw - W) / 2), top: clampY((vh - cardH) / 2), side: "center" };
  const cx = hole.x + hole.w / 2, cy = hole.y + hole.h / 2;
  const options: Record<Exclude<Side, "center">, { fits: boolean; left: number; top: number }> = {
    right: { fits: hole.x + hole.w + G + W <= vw - E, left: hole.x + hole.w + G, top: clampY(cy - cardH / 2) },
    left: { fits: hole.x - G - W >= E, left: hole.x - G - W, top: clampY(cy - cardH / 2) },
    below: { fits: hole.y + hole.h + G + cardH <= vh - E, left: clampX(cx - W / 2), top: hole.y + hole.h + G },
    above: { fits: hole.y - G - cardH >= E, left: clampX(cx - W / 2), top: hole.y - G - cardH },
  };
  const order: Exclude<Side, "center">[] = hole.w > vw * 0.45 ? ["below", "above", "right", "left"] : ["right", "left", "below", "above"];
  for (const side of order) if (options[side].fits) return { left: options[side].left, top: options[side].top, side };
  // 都放不下（視窗極小）：貼底，洞可能被擋到一點
  return { left: clampX((vw - W) / 2), top: clampY(vh), side: "center" };
}

const POINT_AT: Record<Side, PointDir> = { right: "left", left: "right", below: "up", above: "down", center: "up" };

export function CoachOverlay({
  step, index, total, showSkip, closing, onNext, onSkip, onMissing,
}: {
  step: CoachStep;
  index: number;
  total: number;
  showSkip: boolean;
  closing: boolean;
  onNext: () => void;
  onSkip: () => void;
  /** 目標等不到（例如資料是空的、那個元件沒顯示） */
  onMissing: () => void;
}) {
  const router = useRouter();
  const pathname = usePathname();
  const reduce = useReducedMotion();
  const [rect, setRect] = useState<Rect | null>(null);
  const [viewport, setViewport] = useState({ w: 0, h: 0 });
  const [cardH, setCardH] = useState(190);
  const [entered, setEntered] = useState(false);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const cardRef = useRef<HTMLDivElement | null>(null);
  const nextRef = useRef<HTMLButtonElement | null>(null);
  const skipRef = useRef<HTMLButtonElement | null>(null);
  const missing = useRef(onMissing);
  missing.current = onMissing;
  const type = useTypewriter(step.body, !reduce);

  // 淡入；開始時收起鍵盤焦點
  useEffect(() => {
    (document.activeElement as HTMLElement | null)?.blur?.();
    const id = requestAnimationFrame(() => setEntered(true));
    return () => cancelAnimationFrame(id);
  }, []);

  // 目標在別頁就先切過去
  const needsRoute = !!step.route && pathname !== step.route && !(step.route === "/harvest" && pathname === "/");
  useEffect(() => {
    if (needsRoute && step.route) router.push(step.route);
    // 只在換步驟時判斷一次；切頁後 pathname 變了不用再推
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step.id]);

  // 換步驟後的一小段時間洞用滑的過去；之後捲動、縮放、版面變動都直接貼上目標，
  // 不再拖著 0.45 秒的彈簧動畫追（實機看到的「框沒對準」就是追不上的那段）
  const [sliding, setSliding] = useState(true);
  useEffect(() => {
    setSliding(true);
    const t = setTimeout(() => setSliding(false), STYLE.slideMs);
    return () => clearTimeout(t);
  }, [step.id]);

  // 量目標座標：ResizeObserver（目標與整頁）＋捲動（capture 階段，抓得到任何一層捲動容器）＋視窗縮放，
  // 全部經 requestAnimationFrame 節流成一幀最多量一次。目標還沒出現時慢慢輪詢，等太久就回報。
  useEffect(() => {
    let raf = 0, scrolled = false, reported = false, disposed = false;
    let observed: HTMLElement | null = null;
    const started = performance.now();
    const limit = needsRoute ? STYLE.waitAfterRouteMs : STYLE.waitMs;
    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(() => schedule()) : null;
    ro?.observe(document.documentElement);

    function measure() {
      raf = 0;
      if (disposed) return;
      const vw = window.innerWidth, vh = window.innerHeight;
      setViewport((v) => (v.w === vw && v.h === vh ? v : { w: vw, h: vh }));
      const el = document.querySelector<HTMLElement>(`[data-coach="${step.target}"]`);
      if (el !== observed) {
        if (observed) ro?.unobserve(observed);
        if (el) ro?.observe(el);
        observed = el;
      }
      const b = el?.getBoundingClientRect();
      if (el && b && b.width > 0 && b.height > 0) {
        if (!scrolled && (b.top < 0 || b.bottom > vh)) {
          scrolled = true;
          el.scrollIntoView({ block: "center", behavior: "auto" });
          schedule();  // 捲完再量一次
          return;
        }
        const next = { x: b.left, y: b.top, w: b.width, h: b.height };
        setRect((prev) => (sameRect(prev, next) ? prev : next));
      } else {
        setRect((prev) => (prev === null ? prev : null));
        if (!reported && performance.now() - started > limit) {
          reported = true;
          missing.current();
        }
      }
    }
    function schedule() {
      if (!raf && !disposed) raf = requestAnimationFrame(measure);
    }

    window.addEventListener("scroll", schedule, { capture: true, passive: true });
    window.addEventListener("resize", schedule);
    // 保底：目標還沒掛上、或只是位置被別的東西推動（大小沒變，ResizeObserver 不會叫）
    const poll = window.setInterval(schedule, STYLE.pollMs);
    schedule();
    return () => {
      disposed = true;
      if (raf) cancelAnimationFrame(raf);
      window.clearInterval(poll);
      window.removeEventListener("scroll", schedule, { capture: true });
      window.removeEventListener("resize", schedule);
      ro?.disconnect();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step.id, step.target]);

  // 卡片高度（字級放大、內文長短都會變）
  useLayoutEffect(() => {
    const h = cardRef.current?.offsetHeight;
    if (h && Math.abs(h - cardH) > 1) setCardH(h);
  });

  // 換步驟時焦點移到「知道了」，報讀器一次讀出整張卡
  useEffect(() => { nextRef.current?.focus({ preventScroll: true }); }, [step.id]);

  // 引導期間：Esc 跳過；Tab 只在兩顆按鈕間輪；擋掉全 app 快捷鍵（Ctrl+1–4、Ctrl+N⋯）
  useEscape(true, onSkip);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") return;
      if (e.key === "Tab") {
        e.preventDefault();
        const other = document.activeElement === nextRef.current ? skipRef.current : nextRef.current;
        (other ?? nextRef.current)?.focus({ preventScroll: true });
        return;
      }
      if (e.ctrlKey || e.metaKey || e.altKey || e.key === "F5") { e.preventDefault(); e.stopPropagation(); return; }
      if (e.key !== "Enter" && e.key !== " ") e.stopPropagation();
    };
    // 頁面自己搶焦點（首頁的輸入格掛上時會自動聚焦）就拉回來，引導中不能打字到底下的畫面
    const onFocus = (e: FocusEvent) => {
      const t = e.target as Node | null;
      if (t && t !== nextRef.current && t !== skipRef.current) nextRef.current?.focus({ preventScroll: true });
    };
    window.addEventListener("keydown", onKey, true);
    document.addEventListener("focusin", onFocus);
    return () => {
      window.removeEventListener("keydown", onKey, true);
      document.removeEventListener("focusin", onFocus);
    };
  }, []);

  // 引導期間把底下整個 app 設成 inert：報讀器只讀得到這張卡，Tab 與點擊也進不去。
  // aria-modal 有些報讀器不理，inert 是瀏覽器層級擋掉的
  useEffect(() => {
    const root = rootRef.current;
    const others = Array.from(root?.parentElement?.children ?? [])
      .filter((el) => el !== root && !el.hasAttribute("inert"));
    others.forEach((el) => el.setAttribute("inert", ""));
    return () => others.forEach((el) => el.removeAttribute("inert"));
  }, []);

  const pad = step.padding ?? STYLE.holePadding;
  const hole: Rect | null = rect && { x: rect.x - pad, y: rect.y - pad, w: rect.w + pad * 2, h: rect.h + pad * 2 };
  const vw = viewport.w || (typeof window !== "undefined" ? window.innerWidth : 1280);
  const vh = viewport.h || (typeof window !== "undefined" ? window.innerHeight : 800);
  const card = placeCard(hole, cardH, vw, vh);
  const dark = typeof document !== "undefined" && document.documentElement.getAttribute("data-theme") === "dark";
  const mask = `rgba(0, 0, 0, ${dark ? STYLE.maskDark : STYLE.maskLight})`;
  const move = reduce || !sliding ? "none" : `left ${STYLE.move}, top ${STYLE.move}, width ${STYLE.move}, height ${STYLE.move}`;

  const action: MascotAction = total > 1 && index === 0 ? "wave" : total > 1 && index === total - 1 ? "bow" : "point";
  const visible = entered && !closing;

  const handleNext = () => { if (type.done) onNext(); else type.finish(); };

  return (
    <div
      ref={rootRef}
      role="dialog"
      aria-modal="true"
      aria-labelledby="coach-read"
      onContextMenu={(e) => e.preventDefault()}
      style={{
        position: "fixed", inset: 0, overflow: "hidden", zIndex: "calc(var(--z-menu) + 20)",
        opacity: visible ? 1 : 0, transition: `opacity ${STYLE.fadeMs}ms ease-out`,
      }}
    >
      <style>{`@keyframes coach-in { from { opacity: 0 } to { opacity: 1 } }`}</style>

      {/* 洞＋遮罩＋光暈。等目標時收成 0 大小，整片都是暗的 */}
      <div
        key={reduce ? step.id : "hole"}
        aria-hidden
        style={{
          position: "fixed", pointerEvents: "none",
          left: hole ? hole.x : card.left + Math.min(STYLE.cardWidth, vw - STYLE.edge * 2) / 2,
          top: hole ? hole.y : card.top,
          width: hole ? hole.w : 0,
          height: hole ? hole.h : 0,
          borderRadius: hole ? Math.min(STYLE.holeRadiusMax, hole.h / 2) : 0,
          boxShadow: hole
            ? `0 0 0 ${STYLE.glowWidth}px var(--ap-accent), 0 0 ${STYLE.glowBlur}px ${STYLE.glowWidth}px color-mix(in srgb, var(--ap-accent) 80%, transparent), 0 0 0 200vmax ${mask}`
            : `0 0 0 200vmax ${mask}`,
          transition: move,
          animation: reduce ? "coach-in 0.25s ease-out" : undefined,
        }}
      />

      {showSkip && (
        <button
          ref={skipRef}
          type="button"
          onClick={onSkip}
          className="text-sm inline-flex items-center gap-1"
          style={{
            position: "fixed", top: 8, right: 16, minHeight: 36, padding: "0 12px",
            borderRadius: "var(--r-full)", background: "rgba(0, 0, 0, 0.55)", color: "#fff",
          }}
        >
          跳過教學
          <Icon name="close" size={14} />
        </button>
      )}

      {/* 說明卡 */}
      <div
        ref={cardRef}
        style={{
          position: "fixed", left: card.left, top: card.top,
          width: Math.min(STYLE.cardWidth, vw - STYLE.edge * 2),
          maxHeight: "40vh", display: "flex", flexDirection: "column",
          background: "var(--ap-surface)", color: "var(--ap-text)",
          borderRadius: 20, boxShadow: "var(--ap-shadow-modal)", padding: 16,
          transition: reduce || !sliding ? "none" : `left ${STYLE.move}, top ${STYLE.move}`,
        }}
      >
        {/* 報讀器一次讀完：第幾步、標題、全文；畫面上逐字出現的那份不重讀 */}
        <span id="coach-read" className="sr-only">
          {total > 1 ? `第 ${index + 1} 步，共 ${total} 步。` : ""}{step.title}{PUNCTUATION.includes(step.title.slice(-1)) ? "" : "。"}{step.body}
        </span>

        <div
          key={step.id}
          aria-hidden
          className="flex gap-3 min-h-0"
          style={{ animation: "coach-in 0.18s ease-out" }}
        >
          <Mascot action={action} dir={POINT_AT[card.side]} size={92} />
          <div className="flex-1 min-w-0 flex flex-col gap-1.5" style={{ overflowY: "auto" }}>
            {total > 1 && (
              <div className="flex items-center" style={{ gap: 4, height: 14 }}>
                {Array.from({ length: total }).map((_, i) => (
                  <span
                    key={i}
                    style={{
                      width: i === index ? 14 : 5, height: 5, borderRadius: 999,
                      background: i === index ? "var(--ap-accent)" : "var(--ap-fill)",
                      transition: reduce ? "none" : "width 0.2s ease-out",
                    }}
                  />
                ))}
                <span className="coach-step-count">{index + 1} / {total}</span>
              </div>
            )}
            <div className="text-base font-semibold" style={{ color: "var(--ap-text)" }}>{step.title}</div>
            {/* 先用隱形的全文把高度佔好，字打出來時卡片不會一直長高 */}
            <div className="text-sm leading-relaxed" style={{ color: "var(--ap-text-body)", position: "relative" }}>
              <span style={{ visibility: "hidden" }}>{step.body}</span>
              <span style={{ position: "absolute", inset: 0 }}>{type.shown}</span>
            </div>
          </div>
        </div>

        <div className="flex justify-end" style={{ marginTop: 12 }}>
          <button ref={nextRef} type="button" onClick={handleNext} className="btn btn-ink" style={{ minHeight: 36, minWidth: 72, justifyContent: "center" }}>
            知道了
          </button>
        </div>
      </div>
    </div>
  );
}
