# Handoff：自動生成提速/健壯化 + 字數可控 + 死碼清除（截圖驅動的一輪）

> 產出時間：2026-07-05 16:08
> 接續上一份（UI/UX 收斂 + 生成落地）：.vibe/handoff/archive/2026-07-05-1421.md
> 分支 master，本輪 **5 個 commit（69f87eb → 8368dff）**，這次 handoff 後一起 push。

## ⚠️ 最重要：狀態與下一步

1. **後端一定要重啟才生效**——本輪動的都是啟動時載入的東西：自動生成 worker（輪詢 30→3 分、兩階段、逾時）、字數上限、`/drafts/auto-generation/status` 端點、Tier 2 死 endpoint 移除。**現在跑著的後端還是舊行為**。用 `start-ai-note.bat` 或 run_dev.py 重啟。
2. **前端重新整理**即可看到：筆記頁自動生成狀態列 + 「立即檢查」鈕、設定頁「文章長度」控制、設定頁移除 Token 面板 / AI 模型併入關於。
3. 使用者本輪把筆記頁「自動把筆記變成文章」**開關打開了**（截圖顯示「開啟中」）→ config `auto_article_generation` 應為 true。重啟後 3 分內會開始生。
4. **最大待辦仍是 e2e 真跑**：開自動生成 → 看狀態列（排隊中/生成中/已追平）→ 按「立即檢查」→ 確認文章連續冒、字數落 3000–5000、失敗的分析下輪有補。會動資料/花訂閱額度，留給使用者。

## ✅ 這次完成了什麼（5 commits）

**設定頁三改**（69f87eb）：移除「Token 用量」整段面板（連 tokenStats state/effect/parseUTC import）；「目前使用的 AI 模型」卡併入「關於」並修掉寫死的假模型名（改讀後端真實六項）；確認**整合服務(Notion/Readwise)是真接通**（端到端：驗 token→sync→ingest_note），只是**手動同步、無排程**。

**自動生成狀態信號**（69f87eb）：筆記頁開關下方加即時狀態列（排隊 N / 下次掃描時間 / 生成中 / 已追平）+「立即檢查」鈕（當場觸發、不等排程）。後端 worker 加心跳 `_auto_draft_status` + 唯讀端點 `GET /drafts/auto-generation/status`（scan_status 純計數不燒 token）。

**死碼清除 Tier 1+2**（0480d95，42-agent adversarial 稽核）：刪 ChatDrawer.tsx / noteDisplay.ts 整檔、draftContent.joinDraftContent、config.py 四死符號（_data_dir/get_db_path/use_leiden_clustering/anthropic_configured）、generate_insight_for_cluster、settings 死 state、死 .pyc、4 個未用 npm 依賴（lucide-react/d3-force/@types/d3-force/@tiptap/extension-highlight）。死 endpoint：token-stats、rebuild-embeddings(+status)、notes/ids、drafts regenerate/clearPending、clusters+superclusters 命名類，連 api.ts wrapper。背後活的 worker 函式全留。

**自動生成提速+健壯化**（c499d03）：輪詢 1800→180s；兩階段 `run_auto_generation`（Phase A 只生文章 chain=False 讓文章連續冒；Phase B 文章追平後才補分析）；**分析可續生**（逐 draft_type marker 追蹤，上輪失敗下輪補，修掉「文章生了但分析永久漏」缺口）；**240s wall-clock 逾時**（單配對卡住跳過、下輪重試，不拖垮 worker）。

**字數壓在 3000–5000 + 做進設定頁**（5d10869 + 8368dff）：字數原本隨筆記數線性放大（72篇→破萬字、輸出逼近 2 萬 token、慢又易中途報廢）。加 config `draft_word_target_min/max`（預設 3000/5000），`_length_hints` 加 word_cap/floor（llm_prompts 保持無 config 依賴，服務層傳入）。設定頁「文章長度」區：短文/標準/長文快捷 + 自訂上下限（500–20000），放儲存鈕前。

## 🚧 還沒做完 / 待決定

- **本輪所有後端變更尚未在跑著的後端生效** — 待重啟（見上）。
- **Tier 3 死 endpoint 故意保留**，待使用者拍板要不要拔：`POST /capture/webhook`（外部整合合約）、`POST /superclusters/rebuild`（手動救援，run_rebuild_now.py 用）、drafts 版本組（`/versions`+`/versions/{id}`+`/restore`——**與 drafts 頁 line ~961 的「可從版本還原」toast 綁死，拔前要嘛補 UI 要嘛連 toast 收**）、`frontend/app/clusters/page.tsx`（側邊欄拿掉入口但可書籤深連結 ?domain=）。
- **`run_auto_generation` 沒補專屬 smoke test**（兩階段判斷跟 DB 綁緊，要先把「決策/執行」拆開才好測）— 待後續。
- Optional（使用者這輪沒選）：整合服務「自動定期同步」；自動生成完一篇跳 SSE toast（使用者選了狀態列版）。

## 📌 關鍵決策（別再爭論）

- **自動生成 = 文章優先**：Phase A article-only 先狂生，分析(gap/矛盾/insight)延後 + 可續生；輪詢 3 分；單次 240s 逾時。
- **文章長度預設 3000–5000 硬上限**，可在設定頁調（短/標準/長 + 自訂，最高 20000）。**別再把預設放寬回破萬**。這是「刻意再加回一個進階控制到簡化過的設定頁」——由使用者明確要求，非違反傻瓜化。
- **死碼刪除一律先 adversarial 驗證**；Tier 3 是「看起來死但有外部/救援/深連結理由」→ 保留，別當漏網又想刪。
- 整合服務(Notion/Readwise)確認**真接通、手動同步**，不是空殼。
- 沿用：app 單人自用；config 在 `~/.ainote/config.json`；系統該做的事不做成按鈕。

## 📂 下個會話最重要的檔案

- backend/app/workers/tasks/leiden_draft.py ← `run_auto_generation`(兩階段)、`backfill_analyses_for_pair`、`scan_status`、`_markers_with_type`
- backend/app/workers/queue_manager.py ← `_leiden_auto_draft_worker`(poll 180 + 心跳)、`_auto_draft_status`、常數 `_AUTO_DRAFT_*`
- backend/app/api/v1/drafts.py ← `GET /drafts/auto-generation/status`
- backend/app/services/ai/llm_prompts.py ← `_length_hints(word_cap, word_floor)`；draft_generator.py 兩處呼叫；config.py `draft_word_target_min/max`
- backend/app/api/v1/settings.py ← 字數欄位（payload/response/get/update clamp）
- frontend/app/notes/page.tsx ← 狀態列 + 立即檢查
- frontend/app/settings/page.tsx ← 「文章長度」控制 + Token 移除 + AI 模型併入關於
- **死碼稽核完整報告（在 scratchpad，不在 repo）**：`C:\Users\fcharlie\AppData\Local\Temp\claude\E--AI-NOTE\2bf234b6-2c04-47b6-a101-4fd6a9857613\scratchpad\dead-code-audit.md` — 要處理 Tier 3 時參考（session 換了會消失，需要就先搬進 repo）

## ⏭️ 下一步從哪繼續

1. 先讀這份 `.vibe/HANDOFF.md`。
2. **重啟後端 + 重整前端**（套用本輪 worker/生成/字數/設定變更）。
3. 筆記頁開「自動把筆記變成文章」→ 看狀態列、按「立即檢查」→ 確認：文章 ~3 分內連續冒、字數 3000–5000、生成中狀態會動。
4. 順的話再決定 Tier 3 死 endpoint 拔不拔、要不要補整合自動同步 / run_auto_generation 測試。

## 🗑️ 雜訊 / 踩坑（別重踩）

- **token-stats 端點是本輪移除面板後才變死 → 同輪已清**，別再去找它。
- 字數別再放寬回破萬當預設（線性放大是舊行為，已封頂）。
- **重啟後端殺不乾淨 SOP**：`Get-Process python` 找活著的（reloader 母 + worker 子）→ `taskkill /PID x /T /F` 整棵殺；PowerShell 別用保留變數 `$pid`。見 [[feedback-backend-restart-stale-code]]、[[feedback-windows-uvicorn-restart]]。
- 驗證別在 dev server 開著時 `npm run build`（汙染 .next）；優先 tsc --noEmit + runtime。見 [[feedback-next-build-pollutes-dev]]。
- Claude Code 訂閱模式 SDK 常不吐 token 數（proxy 計數）；「token 燒完」是撞 Max/Pro 5 小時額度，非 API 計費。
