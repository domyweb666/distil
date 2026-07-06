const DEFAULT_BACKEND = "http://127.0.0.1:8000";
const MENU_ID = "save-to-seednote";
const QUEUE_KEY = "queue"; // chrome.storage.local：Distil 沒開時暫存的松果（樹洞）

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

/* ── 樹洞佇列 ───────────────────────────────────────────────── */
async function getQueue() {
  const data = await chrome.storage.local.get(QUEUE_KEY);
  return Array.isArray(data[QUEUE_KEY]) ? data[QUEUE_KEY] : [];
}

async function setQueue(items) {
  await chrome.storage.local.set({ [QUEUE_KEY]: items });
  await updateBadge();
}

async function enqueue(item) {
  const q = await getQueue();
  q.push(item);
  await setQueue(q);
}

// 圖示上顯示樹洞裡還有幾顆松果
async function updateBadge() {
  const n = (await getQueue()).length;
  await chrome.action.setBadgeText({ text: n ? String(n) : "" });
  await chrome.action.setBadgeBackgroundColor({ color: "#c2603f" });
}

// 沖出：把樹洞裡的松果一次批次匯入 Distil。
// 先健康檢查——Distil 沒開就安靜返回、保留佇列，絕不吵。避免與其他觸發重入。
let flushing = false;
async function flushQueue(reason) {
  if (flushing) return;
  const snapshot = await getQueue();
  if (!snapshot.length) return;
  flushing = true;
  try {
    const backend = await getBackendUrl();

    // 1) Distil 在不在？在才沖。
    try {
      const health = await fetch(`${backend}/health`, { method: "GET" });
      if (!health.ok) return;
    } catch {
      return; // 還是連不上，樹洞原封不動
    }

    // 2) 批次匯入這批快照
    const res = await fetch(`${backend}/api/v1/notes/bulk`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ items: snapshot }),
    });
    if (!res.ok) return; // 後端出錯，保留佇列下次再試

    const data = await res.json().catch(() => ({}));

    // 3) 只移除本次送出的那幾顆，保留沖出期間新丟進來的
    const current = await getQueue();
    await setQueue(current.slice(snapshot.length));

    const created = data.created ?? 0;
    const dup = data.duplicate ?? 0;
    const extra = [
      dup ? `略過重複 ${dup}` : "",
      (data.skipped ?? 0) ? `略過無效 ${data.skipped}` : "",
    ].filter(Boolean).join("、");
    notify(
      "✅ 已補匯入 Distil",
      `暫存的 ${snapshot.length} 則已沖出，新增 ${created} 則${extra ? `（${extra}）` : ""}`
    );
  } catch (err) {
    console.error("[Distil Clipper] flush 失敗", err); // 網路中途斷線等，保留佇列
  } finally {
    flushing = false;
  }
}

/* ── 生命週期 ───────────────────────────────────────────────── */
chrome.runtime.onInstalled.addListener(async () => {
  chrome.contextMenus.create({
    id: MENU_ID,
    title: "存到 Distil",
    contexts: ["selection"],
  });
  const { backendUrl } = await chrome.storage.sync.get("backendUrl");
  if (!backendUrl) {
    await chrome.storage.sync.set({ backendUrl: DEFAULT_BACKEND });
  }
  await updateBadge();
});

// 瀏覽器啟動時，若 Distil 剛好也開著就順手沖一次
chrome.runtime.onStartup.addListener(() => flushQueue("startup"));

// 點圖示 → 開設定頁
chrome.action.onClicked.addListener(() => {
  chrome.runtime.openOptionsPage();
});

// content script 偵測到 Distil 頁面被打開 → 立刻沖樹洞（取代定時輪詢）
chrome.runtime.onMessage.addListener((msg) => {
  if (msg && msg.type === "distil-open") flushQueue("distil-open");
});

/* ── 右鍵存文字 ─────────────────────────────────────────────── */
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
      notify("✅ 已存入 Distil", preview);
      flushQueue("after-clip"); // Distil 確定活著，順手把先前積的一起沖掉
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
    // 連不上 = Distil 沒開：丟進樹洞，等它開了自動沖出
    await enqueue(payload);
    const n = (await getQueue()).length;
    notify(
      "📦 已暫存，等 Distil 開機",
      `Distil 目前沒開，這則先存進暫存區（累積 ${n} 則）。下次你打開 Distil 會自動補匯入。`
    );
    console.error("[Distil Clipper]", err);
  }
});
