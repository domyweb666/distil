/**
 * 色調：三選一（跟系統／淺色／深色），預設跟系統。
 *
 * 事實來源在後端 config.json 的 ui_theme（GET/POST /api/v1/settings）。
 * localStorage 的 `sunji-theme` 只是快取：layout.tsx 的 inline script 在首繪前讀它，
 * 畫面不會先閃淺色再切深色。桌面版埠已固定，這份快取才站得住。
 */

export type Theme = "system" | "light" | "dark";
/** <html data-theme> 的值：Domy 桌面設計系統用它切深淺（design/domy-desktop.css）。 */
export type Palette = "light" | "dark";

export const THEME_CACHE_KEY = "sunji-theme";
export const THEME_EVENT = "sunji:theme";

export function isTheme(v: unknown): v is Theme {
  return v === "system" || v === "light" || v === "dark";
}

export function systemPrefersDark(): boolean {
  return typeof window !== "undefined" && window.matchMedia?.("(prefers-color-scheme: dark)").matches === true;
}

export function resolvePalette(theme: Theme): Palette {
  if (theme === "dark" || theme === "light") return theme;
  return systemPrefersDark() ? "dark" : "light";
}

export function readCachedTheme(): Theme {
  try {
    const v = localStorage.getItem(THEME_CACHE_KEY);
    return isTheme(v) ? v : "system";
  } catch {
    return "system";
  }
}

/** 套到 <html data-theme>、寫快取、廣播給聽的人（設定頁、AppShell）。 */
export function applyTheme(theme: Theme) {
  if (typeof document === "undefined") return;
  const palette = resolvePalette(theme);
  document.documentElement.setAttribute("data-theme", palette);
  document.documentElement.style.colorScheme = palette;
  try { localStorage.setItem(THEME_CACHE_KEY, theme); } catch { /* 無法寫快取就下次再閃一下 */ }
  window.dispatchEvent(new CustomEvent(THEME_EVENT, { detail: theme }));
}

/**
 * 首繪前跑的 inline script（layout.tsx 塞進 <head>）。跟上面 resolvePalette 同一套邏輯，
 * 但不能 import：它要在任何 bundle 載入前執行。改這裡記得兩邊同步。
 */
export const THEME_BOOT_SCRIPT = `(function(){var p='light';try{var t=localStorage.getItem('${THEME_CACHE_KEY}');if(t!=='light'&&t!=='dark')t='system';var d=t==='dark'||(t==='system'&&window.matchMedia('(prefers-color-scheme: dark)').matches);p=d?'dark':'light';}catch(e){}var h=document.documentElement;h.setAttribute('data-theme',p);h.style.colorScheme=p;})();`;
