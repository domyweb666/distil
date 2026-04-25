# SeedNote Clipper（Chrome 擴充功能）

劃線網頁文字 → 右鍵 → 一鍵存進 SeedNote / AI NOTE 筆記庫。

## 安裝（未封裝載入）

1. 確認後端有跑：`http://127.0.0.1:8000`（`start-ai-note.bat` 或手動 `uvicorn`）
2. Chrome 開 `chrome://extensions`
3. 右上角開「**開發人員模式**」
4. 點「**載入未封裝項目**」→ 選這個 `chrome-extension/` 資料夾
5. 完成。第一次安裝會自動把預設後端寫成 `http://127.0.0.1:8000`

## 使用

1. 開任何網頁，用滑鼠選一段文字
2. 右鍵 → **存到 SeedNote**
3. 右下出現桌面通知「✅ 已存入 SeedNote」即成功
4. 開 <http://localhost:3000> 看新筆記，`source_url` 會是當前網頁網址

## 設定（換後端位址）

點瀏覽器右上的擴充功能圖示，或在 `chrome://extensions` 的本擴充功能卡片點「**詳細資料 → 擴充功能選項**」，可改後端 Base URL 並按「測試連線」確認。

## 通知對應

| 結果 | 通知 |
|---|---|
| 201 建立成功 | ✅ 已存入 SeedNote |
| 409 重複內容 | ⚠️ 重複內容 |
| 400 / 422 內容無效 | ❌ 內容無效 |
| 連線失敗 | ❌ 連線失敗（請檢查後端是否啟動） |

## 注意

- 目前無 API key 驗證；僅供本機使用，**不要**把後端 port 暴露到公網
- 後端 CORS 已放行 `chrome-extension://[a-z]{32}` origin（見 `backend/app/main.py`）
- icons 目前為佔位設計（深灰底 + 綠色種子點），後續再美化
