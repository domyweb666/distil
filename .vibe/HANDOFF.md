# Handoff：七大功能對齊完成 — 匯入亂碼補完 / 匯出格式選單 / 知識圖譜全砍(孤島樞紐改清單) 皆已提交，待 DB e2e + 「是否多人化」大決策

> 產出時間：2026-07-04 16:39
> 前一會話最後狀態，給下一個會話接續用。上一份（Leiden 大配對失敗，已於 `3c005b7` 根治）在 .vibe/handoff/archive/2026-07-03-1150.md

## ⚠️ 最重要：下一步從這裡開始

七項功能的程式碼都做完且已 commit，工作樹乾淨。下一步是**兩件收尾 + 一個大決策**，先跟使用者確認要動哪個：

1. **收尾 A — 跑 DB e2e**（目前所有東西只過編譯/SQL compile/tsc，**沒起服務實際點過**）：起 docker postgres+redis → backend `run_dev.py` → frontend，實測 (i) 筆記頁「孤島/樞紐」篩選撈得對不對、(ii) 下載一個 .docx 拖進 Google Drive 看轉不轉得成 Google Docs。
2. **收尾 B — 決定 blast 要不要救**（見下「待決定」）。
3. **大決策 — 整個 app 要不要走多人產品**（見下「待決定」，這題會牽動要不要補帳號系統/資料隔離/per-user token，是比七項大一個量級的地基工程）。

## ✅ 這次完成了什麼

用 workflow 多代理盤點使用者的 7 項需求後逐項執行（詳見 memory `tasks.md` 的「七大功能對齊」節）：

- **匯入亂碼補完**（`5945936`）：`text_cleaner.py` 的 `clean_text` 加 `_fix_mojibake`（ftfy `fix_encoding`，救 Google Keep 那種上游解錯碼的「ä½ å¥½」）+ `_strip_invisibles`（剝零寬/控制字元、CRLF→LF）。順帶修掉「差一個零寬字元被當不同筆記」的去重漏洞。requirements 加 `ftfy>=6.2.0`，test_ingestion 17 passed。
- **匯出格式選單**（`7518269`）：匯出可選 docx/md/txt/html 四選一，使用者自行拖雲端；順修右鍵選單指向壞掉的下載路由。
- **砍 note 級知識圖譜視覺層**（`48576ec`）。
- **砍領域鳥瞰圖 + 孤島/樞紐改筆記頁清單篩選**（`20291a4`）：`notes.py` list_notes 加 `connectivity=isolated|hub`（isolated＝已分析卻 0 連結，限 ready/linking_pending；hub＝依連結數 desc），前端狀態 pill 後多兩顆「孤島/樞紐」pill。連帶清掉 graph.py 整檔、domains 頁、api.ts graph 物件與型別、config 死旋鈕 `domain_graph_similarity_threshold`、docs/tuning 對應段、test_domain_insight 的 `_build_domain_edges` 測試（保留 coverage 測試）。
- 驗證：後端 41 tests 全過、兩個 connectivity 查詢編譯出正確 SQL、前端 tsc 綠、app import OK。

## 🚧 還沒做完 / 待決定

- **未跑 DB e2e**：孤島/樞紐、四格式下載都沒起服務點過（見上「下一步」收尾 A）。
- **「影響範圍 / blast」被順手砍掉了**：它原本只掛在被刪的知識圖譜頁右鍵、沒別的入口，隨頁一起沒了。使用者砍圖譜時沒指定要留它（不像孤島/樞紐有指定留）。**待決定**：要不要像孤島/樞紐一樣把它搬去筆記頁當一個功能，還是就讓它走。
- **整個 app 要不要多人化 = 未回答的大問題**：使用者這次提過「要做給別人用的」，但 Google 匯出最後改成「不綁雲端、匯出格式自行拖 Drive」，剛好**繞開**了 per-user OAuth token 的需求。所以「整個 app 是否走多租戶」這題還懸著。若要多人：得補登入/註冊、每人筆記隔離、每人自己的 API key——現在是單租戶（一份 config.json、無帳號系統）。
- **前端 4 處 `generateAnalysis()` 殘留呼叫未清**（gaps/contradictions/insights page + AnalysisDiagnostic.tsx）：後端旗標 False 已空回、不會真生成，但 UI 文案還寫著會補分析。清不清都不影響功能。

## 📌 關鍵決策（這次定下來的，下次別再爭論）

- **知識圖譜=雞肋，兩個視覺頁（note graph + domain graph）全砍**。但 `connections` 表與 Leiden 底層是聚類命脈（`leiden_rebuild._load_edges` 唯一圖輸入），**一根寒毛都不動**。
- 孤島/樞紐從圖譜診斷降級成筆記頁 `connectivity` 篩選——保留「找失聯筆記/找核心筆記」的實用價值，甩掉 940 行 canvas 的維護包袱。
- **作者風格維持「生成後一鍵套」語意**（apply-style 端點），不做「生成時注入」。使用者確認就要這種。
- **Google 匯出不綁雲端**，改純格式選單自行拖。原 OAuth/Drive/Picker 方案全否決（給別人用會扯進 per-user token 太重）。別再回頭想 OAuth。
- embedding 仍鎖 OpenAI `text-embedding-3-small`——換 LLM 供應商（DeepSeek 等）也脫不掉 OpenAI key，這是已知限制不是 bug。

## 📂 下個會話最重要的檔案

- `backend/app/api/v1/notes.py` ← list_notes 的 `connectivity` 孤島/樞紐篩選
- `backend/app/api/v1/export.py` ← 四格式匯出（docx/md/txt/html）
- `backend/app/services/ingestion/text_cleaner.py` ← `_fix_mojibake` / `_strip_invisibles`
- `frontend/app/notes/page.tsx` ← 孤島/樞紐 pill + connectivity query（`CONN_FILTERS`）
- `frontend/app/drafts/page.tsx` ← 匯出格式選單 UI
- `~/.claude/projects/E--AI-NOTE/memory/tasks.md` ← 「七大功能對齊」節是最新進度總覽
- `~/.claude/projects/E--AI-NOTE/memory/project_import_unified_ingest.md` ← 匯入子系統（含這次亂碼補完）

## ⏭️ 下一步從哪繼續

1. 讀這份 handoff + memory `tasks.md` 的「七大功能對齊」節
2. 問使用者要動哪個：收尾 A（DB e2e 實測）/ 收尾 B（blast 去留）/ 大決策（多人化）
3. 若跑 e2e：backend 重啟一律用 `Get-NetTCPConnection -LocalPort 8000 -State Listen` 找真 PID 再 kill，**別信 `Start-Process` 回傳的 PID**（那是 uvicorn --reload 外層 reloader，kill 不掉真 worker，上個會話因此誤觸發過大量舊路徑任務）
4. 動 pipeline/worker/threshold 前先 git commit 備份（CLAUDE.md 規則1）+ 跑對應 smoke test

## 🗑️ 這次會話的雜訊（下次別重新討論）

- workflow 第 3 項（換 API）調查代理連續 5 次結構化輸出失敗，改自己補查，結論不受影響——別以為那項沒查。
- Google 匯出方案來回很久：完整 OAuth → 輕量 Drive 上傳+convert → Picker 選資料夾 → **最後全否決改成純格式選單自行拖**。結論是「不綁雲端」，OAuth 那條別再想。
- 環境：Docker postgres+redis 長跑中；backend/frontend 這次**沒起**（純靜態驗證：pytest/tsc/SQL compile/import）。要 e2e 得自己起，frontend 在 port 3200（3000 被系統保留，刻意設計非 bug）。
