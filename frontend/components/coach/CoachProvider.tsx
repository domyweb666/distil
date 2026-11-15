"use client";

import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";
import { CoachOverlay } from "./CoachOverlay";
import { HINTS, TOUR_ID, TOUR_STEPS, type CoachStep } from "./steps";

/**
 * 引導的狀態：目前第幾步、是否進行中、開始、下一步、跳過。
 *
 * - 首次導覽：第一次進 app 後 0.4 秒自動開始；設定頁「重看教學」可再叫一次。
 * - 單步提示：某個功能第一次有東西可照時，頁面用 useCoachHint 提出，各看一次。
 * - 「看過」存後端 config（coach_seen）。桌面版的 localStorage 跟著埠走，不能當儲存處。
 *   中途關掉 app 不算看完，下次從第一步重來。
 */

type Session = { kind: "tour" | "hint"; id: string; steps: CoachStep[] };
type CoachApi = { startTour: () => void; offerHint: (id: string) => void };

const CoachContext = createContext<CoachApi>({ startTour: () => {}, offerHint: () => {} });
export const useCoach = () => useContext(CoachContext);

const AUTO_START_MS = 400;
const FADE_OUT_MS = 250;
/** 頁面資料到了之後再等一下才提示，讓畫面先站穩 */
const HINT_DELAY_MS = 900;

/** when 變成 true 時提出一個單步提示；看過、導覽進行中、這次開 app 已經引導過，都不會出現 */
export function useCoachHint(id: string, when: boolean) {
  const { offerHint } = useCoach();
  useEffect(() => {
    if (!when) return;
    const t = setTimeout(() => offerHint(id), HINT_DELAY_MS);
    return () => clearTimeout(t);
  }, [id, when, offerHint]);
}

export function CoachProvider({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  // null＝還不知道（後端沒回）。不知道就不自動開始，免得每次斷線都重播
  const [seen, setSeen] = useState<string[] | null>(null);
  const [session, setSession] = useState<Session | null>(null);
  const [index, setIndex] = useState(0);
  const [closing, setClosing] = useState(false);
  const seenRef = useRef<string[] | null>(null);
  const sessionRef = useRef<Session | null>(null);
  // 一次開 app 最多主動引導一輪：剛看完導覽不要馬上又跳提示
  const guidedThisRun = useRef(false);
  const indexRef = useRef(0);
  seenRef.current = seen;
  sessionRef.current = session;
  indexRef.current = index;

  useEffect(() => {
    let cancelled = false;
    api.settings.get()
      .then((s) => { if (!cancelled) setSeen(s.coach_seen ?? []); })
      .catch(() => { /* 後端還沒醒：這次就不引導 */ });
    return () => { cancelled = true; };
  }, []);

  const begin = useCallback((s: Session) => {
    guidedThisRun.current = true;
    setIndex(0);
    setClosing(false);
    setSession(s);
  }, []);

  const startTour = useCallback(() => {
    if (sessionRef.current) return;
    begin({ kind: "tour", id: TOUR_ID, steps: TOUR_STEPS });
  }, [begin]);

  const offerHint = useCallback((id: string) => {
    const s = seenRef.current, step = HINTS[id];
    if (!s || !step || sessionRef.current || guidedThisRun.current) return;
    if (!s.includes(TOUR_ID) || s.includes(id)) return;
    if (!document.querySelector(`[data-coach="${step.target}"]`)) return;
    begin({ kind: "hint", id, steps: [step] });
  }, [begin]);

  // 第一次進來自動開始
  useEffect(() => {
    if (!seen || seen.includes(TOUR_ID) || guidedThisRun.current) return;
    const t = setTimeout(startTour, AUTO_START_MS);
    return () => clearTimeout(t);
  }, [seen, startTour]);

  /** 結束：遮罩淡出、記下看過、導覽結束回到第一頁 */
  const finish = useCallback((markSeen: boolean) => {
    const s = sessionRef.current;
    if (!s) return;
    setClosing(true);
    if (markSeen && seenRef.current && !seenRef.current.includes(s.id)) {
      const next = [...seenRef.current, s.id];
      setSeen(next);
      api.settings.setCoachSeen(next).catch(() => { /* 沒存到就下次再看一次 */ });
    }
    setTimeout(() => {
      setSession(null);
      setClosing(false);
      if (s.kind === "tour") router.push("/harvest");
    }, FADE_OUT_MS);
  }, [router]);

  const next = useCallback(() => {
    const s = sessionRef.current;
    if (!s) return;
    if (indexRef.current + 1 < s.steps.length) setIndex(indexRef.current + 1);
    else finish(true);
  }, [finish]);

  const step = session?.steps[index];

  return (
    <CoachContext.Provider value={{ startTour, offerHint }}>
      {children}
      {session && step && (
        <CoachOverlay
          step={step}
          index={index}
          total={session.steps.length}
          showSkip={session.kind === "tour"}
          closing={closing}
          onNext={next}
          onSkip={() => finish(true)}
          // 導覽：目標不在就跳下一步，不卡住。提示：目標不見了就收掉，這次不算看過
          onMissing={() => (session.kind === "tour" ? next() : finish(false))}
        />
      )}
    </CoachContext.Provider>
  );
}
