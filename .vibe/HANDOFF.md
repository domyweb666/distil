# Handoff：一整輪使用者驅動 UI/UX 收斂 + 生成/自動化功能落地（傻瓜化第三輪起算）

> 產出時間：2026-07-05 14:21
> 這是一場超長對話，使用者逐張截圖提需求、我逐項改。上一份（傻瓜化兩輪）在 .vibe/handoff/archive/2026-07-05-1421.md
> 分支 master，12 個 commit 待 push（f4cffc2 → 8029c8b）。

## ⚠️ 最重要：交接當下的狀態與下一步

1. **前後端伺服器都被我停掉了**（3200 + 8000 都已釋放）。使用者要用時**自己跑 `start-ai-note.bat`**——它會載入本輪全部新 code（含後端 Sonnet 5、Stage 6 自動生成 worker）。
2. **backend 一定要重啟才生效**的東西：`transform_model=claude-sonnet-5`（快速動作改寫）、`/drafts/auto-generation` 端點、Stage 6 `_leiden_auto_draft_worker`。bat 會處理。
3. **config.json 現況**（~/.ainote/config.json，不是 backend/）：我測開關時 POST 過一次，導致 `auto_article_generation=false` **且** `legacy_draft_auto_trigger=false`。→ **目前完全不自動生成文章**（新舊兩條路都關）。使用者要自動生成，去筆記頁頂部把「自動把筆記變成文章」開關打開。
4. **Sonnet 5 caveat**：若使用者訂閱/CLI 沒開通 `claude-sonnet-5`，快速動作改寫會報錯 → 改 config.json 的 `transform_model` 成 `claude-sonnet-4-6`。

## ✅ 這場對話做了什麼（12 commits）

**側邊欄演進**（6730088/766ddf9/09a3a73）：72px 純圖示軌 → **200px icon+文字橫列**（Distil 品牌字 + 筆記/草稿/AI對話 + 系統狀態 + 設定）。砍掉：首頁項（點 logo 回首頁）、寫作風格、叢集、AI發現、匯入、左下 JL 頭像。

**設定頁大清理**（8af503f/ec4f627/8029c8b + 本輪）：移除 介面模式、AI用量檔位preset、進階AI參數、**資料庫維護整段**。色調只留 Sanctuary/Nocturne。加：頂端「新手教學」卡（連 /guide）、寫作風格入口、匯入完整版（ImportPanel）、底部「聯絡作者多米」外連（https://domyweb.org/tools/distil/）。Token 用量搬到「整合服務」下方。區塊標題改 16px 粗黑。

**草稿頁**：工具列 `風格潤飾｜匯出▾｜刪除`（移除發布/封存整套 status 機的前端；後端守衛也拆，DB 欄位保留不 migration）。移除清單標題旁「+」鈕（底部已有「生成新草稿」）。
- **匯出中文檔名 500 修復**：export.py 四端點共用 RFC5987 `_content_disposition()`。
- **風格對話框**：自動選中唯一風格（修「按了沒反應」）+ 時間估算進度條。
- **「請 AI 繼續寫」修復**：原本只 setShowAI(true)、什麼都不送 → 改成 bump continueNonce 送續寫 prompt 到 /chat/ask。
- **快速動作變真編輯**（0dab50b + 本輪）：選取段落 → `POST /drafts/transform`（run_once，**model=transform_model=Sonnet 5**）→ insertContentAt 替換選取範圍。system prompt 只回改寫結果、保留作者語氣。

**生成與自動化**（8d26708/a30ffbc + 本輪）：
- **前台生成入口補上**：「生成新草稿」按鈕改接 Leiden（`POST /drafts/generate-leiden`，背景 scan_and_trigger 預設生 1 篇最成熟子題）。舊質心 /generate 端點保留但前台不用。
- **自動生成總開關**：筆記頁頂部切換。config `auto_article_generation`(預設 False) + **Stage 6 worker `_leiden_auto_draft_worker`**（每 30 分小批 3 篇跑 Leiden，_is_done 防重生、追平即閒置）。`GET/POST /drafts/auto-generation`（放 /{draft_id} 前避免被吃）。**POST 一律關 legacy_draft_auto_trigger**（退休舊自動路徑，不並跑）。

**聊天/其他**：
- `/chat/ask` **開放自訂 API 模式**（chat.py 的 `shutil.which("claude")` 守衛 → `ai_backend_available()`；run_stream 本就有 ai_mode 分流）。
- 移除聊天「本文/來源筆記」上下文開關（弱又誤導，後端 RAG 蓋過它）。移除筆記頁「孤島/樞紐」篩選。
- 聊天頁誠實化：「讀全庫」文案 → 「索引裡每次撈最相關的幾則」（實際 RAG top~15）；footer 寫死的「Sonnet 4.6」→ 讀真實模型（`api.settings.get`→chat_model/api_model）。
- 新增 /guide 新手教學頁。

## 📌 關鍵決策（別再爭論）
- **app 是單人下載自用，不多人化**（砍掉舊 handoff 的多人化懸案）。
- **exe 打包要把本機 claude CLI 一起帶進去**（未來任務，一般使用者裝不起 Claude Code）。
- config 存 `~/.ainote/config.json`（不在 backend/）。
- 傻瓜化原則不變：系統該做的事不做成按鈕；維護 UI 只在出事時出現。

## ✅ 驗證狀態（誠實）
- 每輪都過：backend pytest（54，含新增 test_draft_transform 4 項）、frontend tsc、關鍵頁 runtime 200。
- 用 Claude Preview 做過 DOM 級驗證（側邊欄、設定區塊、草稿工具列、風格對話框自動選中、繼續寫發 /chat/ask、Word 中文匯出 HTTP+python-docx 開檔）。
- **沒 live 跑過**（會動資料/花錢，留給使用者）：快速動作真改寫、Leiden 生成按鈕實生、自動生成 worker、Sonnet-5 是否可用。**e2e 真人全流程點過仍是最大待辦**。

## 📂 下個會話最重要的檔案
- backend/app/workers/queue_manager.py ← Stage 5/6 worker（維護 + 自動生成）
- backend/app/workers/tasks/leiden_draft.py ← scan_and_trigger 生成鏈
- backend/app/api/v1/drafts.py ← /generate-leiden、/auto-generation、/transform
- backend/app/config.py ← auto_article_generation、transform_model、legacy_draft_auto_trigger
- frontend/app/settings/page.tsx、notes/page.tsx（自動開關）、drafts/page.tsx、chat/page.tsx、guide/page.tsx
- frontend/components/layout/Sidebar.tsx、AppShell.tsx（200px 偏移）

## 🗑️ 雜訊/踩坑（別重踩）
- **next build 汙染 dev server**：驗證別在 dev server 開著時跑 `npm run build`（.next 壞→Cannot find module './XXXX.js'）。用 tsc + 打 dev server runtime。見 [[feedback-next-build-pollutes-dev]]。
- **重啟後端殺不乾淨**：run_dev.py 有 uvicorn --reload，reloader 會重生子程序；死掉的 PID 還會殘留成孤兒 listening socket（netstat 顯示但 Get-Process 找不到）。正解：`Get-Process python` 找活著的兩個（reloader 母 + worker 子），`taskkill /PID x /T /F` 整棵樹殺。PowerShell 別用 `$pid`（保留變數）。
- **30 秒開啟 lag**：next dev on-demand 編譯的天性，非 bug。要根治改 production（next build → next start）。
- Token 用量：只算 analysis/connector/draft，不算聊天/快速動作；每次重啟歸零；Claude Code 訂閱模式 SDK 可能不吐 token 數（常 0）。
