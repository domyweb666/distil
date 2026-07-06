// 掛在本機頁面上的極輕偵測腳本。
// Distil 前端（localhost）一被打開，就喊一聲背景 service worker：
// 「Distil 開了，可以沖樹洞了」。取代定時輪詢——只有你真的開頁面才觸發一次。
// 背景收到後仍會先對「設定的後端」做健康檢查才沖，所以掛在其他 localhost 頁也不會誤匯入。
try {
  chrome.runtime.sendMessage({ type: "distil-open" });
} catch (e) {
  /* 背景可能正在喚醒，忽略即可，下次開頁會再觸發 */
}
