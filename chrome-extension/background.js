const DEFAULT_BACKEND = "http://127.0.0.1:8000";
const MENU_ID = "save-to-seednote";

async function getBackendUrl() {
  const { backendUrl } = await chrome.storage.sync.get("backendUrl");
  return (backendUrl || DEFAULT_BACKEND).replace(/\/+$/, "");
}

function notify(title, message) {
  chrome.notifications.create({
    type: "basic",
    iconUrl: "icons/icon128.png",
    title,
    message: (message || "").slice(0, 200),
  });
}

chrome.runtime.onInstalled.addListener(async () => {
  chrome.contextMenus.create({
    id: MENU_ID,
    title: "存到 SeedNote",
    contexts: ["selection"],
  });
  const { backendUrl } = await chrome.storage.sync.get("backendUrl");
  if (!backendUrl) {
    await chrome.storage.sync.set({ backendUrl: DEFAULT_BACKEND });
  }
});

chrome.action.onClicked.addListener(() => {
  chrome.runtime.openOptionsPage();
});

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  if (info.menuItemId !== MENU_ID) return;
  const text = (info.selectionText || "").trim();
  if (!text) {
    notify("⚠️ 沒有選取文字", "請先用滑鼠劃線選取一段文字再右鍵。");
    return;
  }
  const backend = await getBackendUrl();
  const payload = {
    raw_content: text,
    source_type: "url",
    source_url: (tab && tab.url) || info.pageUrl || null,
    external_title: (tab && tab.title ? tab.title.slice(0, 200) : null),
  };
  try {
    const res = await fetch(`${backend}/api/v1/notes`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (res.status === 201) {
      const data = await res.json().catch(() => ({}));
      const preview = (data.title || data.summary || text).slice(0, 60);
      notify("✅ 已存入 SeedNote", preview);
      return;
    }
    if (res.status === 409) {
      notify("⚠️ 重複內容", "此筆記已存在於筆記庫，未重複建立。");
      return;
    }
    if (res.status === 400 || res.status === 422) {
      const data = await res.json().catch(() => ({}));
      notify("❌ 內容無效", data.detail || "可能太短、為空或格式不符。");
      return;
    }
    notify(`❌ 後端錯誤 (${res.status})`, await res.text().catch(() => ""));
  } catch (err) {
    notify(
      "❌ 連線失敗",
      `無法連到 ${backend}，請確認 SeedNote 後端是否啟動。`
    );
    console.error("[SeedNote Clipper]", err);
  }
});
