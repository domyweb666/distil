/**
 * 聚光燈引導的內容。新增或調整步驟只改這個檔，不動其他程式。
 * target 對應畫面上的 data-coach="…"。
 */

export interface CoachStep {
  id: string;
  /** 要照亮的元件代號 */
  target: string;
  title: string;
  /** 建議 40 字以內 */
  body: string;
  /** 目標所在的頁面；不在這頁就先切過去。側欄、工具列上的目標不用填 */
  route?: string;
  /** 洞比目標外擴多少（預設 8） */
  padding?: number;
}

/** 步驟大改時把 v1 改成 v2，看過舊版的人會再看一次 */
export const TOUR_ID = "tour.v1";

export const TOUR_STEPS: CoachStep[] = [
  {
    id: "capture", target: "home.capture", route: "/harvest",
    title: "嗨，我是小筍",
    body: "想記的東西丟進這一格就好。打字、貼網址、拖檔案我都收。",
  },
  {
    id: "notes", target: "nav.notes",
    title: "丟進來的都在「種下」",
    body: "每一則我都會讀過、分好類，把講同一件事的接起來。你不用整理。",
  },
  {
    id: "map", target: "nav.map",
    title: "主題在「長出」慢慢長大",
    body: "同一個主題的筆記越多，它長得越大。哪個快夠寫一篇，這裡看得到。",
  },
  {
    id: "harvest", target: "nav.harvest",
    title: "夠熟了，就能長成文章",
    body: "到「設定」打開自動長文章，主題夠熟我就自己動筆。寫好的放在「收成」。",
  },
  {
    id: "settings", target: "nav.settings",
    title: "開始吧",
    body: "重看教學、換 AI 引擎都在「設定」。右上角不是「一切正常」時，點它看我卡在哪。",
  },
];

/** 單步提示：功能第一次有東西可照時才出現，各看一次 */
export const HINTS: Record<string, CoachStep> = {
  "hint.polish": {
    id: "hint.polish", target: "drafts.polish",
    title: "讀起來不像你？",
    body: "這篇是我寫的。按這裡，用你的寫作風格整篇重寫一遍。",
  },
  "hint.ripening": {
    id: "hint.ripening", target: "home.ripening",
    title: "這幾個主題快熟了",
    body: "再丟幾則相關的筆記進來，湊夠了我就動筆。",
  },
};
