const DEFAULT_BACKEND = "http://127.0.0.1:8000";

const $backend = document.getElementById("backend");
const $save = document.getElementById("save");
const $test = document.getElementById("test");
const $status = document.getElementById("status");

function setStatus(msg, kind) {
  $status.textContent = msg;
  $status.className = kind || "";
}

function normalize(url) {
  return (url || "").trim().replace(/\/+$/, "");
}

(async function load() {
  const { backendUrl } = await chrome.storage.sync.get("backendUrl");
  $backend.value = backendUrl || DEFAULT_BACKEND;
})();

$save.addEventListener("click", async () => {
  const url = normalize($backend.value);
  if (!/^https?:\/\//.test(url)) {
    setStatus("位址必須以 http:// 或 https:// 開頭", "err");
    return;
  }
  await chrome.storage.sync.set({ backendUrl: url });
  setStatus("已儲存 ✓", "ok");
});

$test.addEventListener("click", async () => {
  const url = normalize($backend.value);
  setStatus("測試中…");
  try {
    const res = await fetch(`${url}/docs`, { method: "GET" });
    if (res.ok) {
      setStatus(`連線成功 ✓ (HTTP ${res.status})`, "ok");
    } else {
      setStatus(`回應 ${res.status}，後端有跑但端點異常`, "err");
    }
  } catch (err) {
    setStatus(`連不上：${err.message}`, "err");
  }
});
