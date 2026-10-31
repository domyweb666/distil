/**
 * 殼層共用的小東西：是不是在 Tauri 視窗裡、上次停在哪一頁。
 */

export const LAST_PATH_KEY = "sunji-last-path";

/** Tauri 建的視窗一定會注入 __TAURI_INTERNALS__；瀏覽器開 dev server 沒有。 */
export function isDesktopShell(): boolean {
  return typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
}

/** 重開時回得去的頁：只認 app 自己的路徑，首頁與教學不算「停在哪」。 */
const RESUMABLE_PREFIXES = ["/harvest", "/notes", "/map", "/chat", "/drafts", "/books", "/write", "/settings", "/import", "/discoveries", "/clusters", "/writing-styles"];

export function isResumablePath(path: string): boolean {
  return RESUMABLE_PREFIXES.some((p) => path === p || path.startsWith(`${p}/`) || path.startsWith(`${p}?`));
}

export function rememberPath(pathAndQuery: string) {
  if (!isResumablePath(pathAndQuery)) return;
  try { localStorage.setItem(LAST_PATH_KEY, pathAndQuery); } catch { /* 存不了就下次從收成開始 */ }
}

export function readLastPath(): string | null {
  try {
    const v = localStorage.getItem(LAST_PATH_KEY);
    return v && isResumablePath(v) ? v : null;
  } catch {
    return null;
  }
}
