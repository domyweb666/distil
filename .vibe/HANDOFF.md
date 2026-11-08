# Handoff：連結層重做——第 1 步去重（2,113 則）已 commit、第 2 步連結器重寫＋relink worker 上線跑中（未 commit）

> 產出時間：2026-11-08 10:14
> 接續上一份（2026-11-02 02:21）：.vibe/handoff/archive/2026-11-02-0221.md
> 分支 master。最後 commit e6c6b73（第 1 步），其前 72ff6b4 是動工前備份點。**工作區有 23 個檔案未 commit（第 2 步全部），多米還沒決定要不要 commit。**
> 後端 dev server（run_dev.py, reload）由這個會話的 preview 開著在跑重驗；frontend dev server 也開著。會話一關它們就停，重驗進度存在 DB 裡不會丟。

## ✅ 這次完成了什麼

- 審查整條分類／連結管線，結論：架構（embedding → 驗證邊 → Leiden → 命名，GraphRAG 同族）不用換，問題在餵給 Leiden 的圖。全部數據與實驗表在 `docs/linking_audit_2026-11-07.md`（含「補記：長期版」與「執行紀錄」）。多米拍板走長期版方案一，三步：去重 → 連結器重寫＋全庫重驗 → 維護暖啟動＋重掃 resolution。
- **第 1 步（commit e6c6b73）**：`dedup_key` v2（NFKC、轉繁體、去標點空白、小寫）當 content_hash 鍵，`PRAGMA user_version` 記演算法版本、init_db 落後自動重算；`services/dedup.py` 判定與合併；Stage 2 算完 embedding 接近重複檢查（≥0.95 且正規化後包含，短的標 `duplicate` 指向長的，新的較長就把舊的降級）；新 status `duplicate`＋欄位 `duplicate_of`；前端標「重複」、卡片淡化、詳情頁可跳留下那篇；刪留下那篇時被併入的自動還原。一次性腳本合併 2,113 則：ready 13,389→11,276、連結 36,968→28,276、標籤併入 8,089。DB 備份 `~/.ainote/data/ainote.bak-dedup-20261108-091805.db`。
- **第 2 步（未 commit）**：`connector.detect_connections` 重寫成一段程式碼管三種情況（新筆記／全庫重驗／手動重新連結）：召回 0.60 取 10 候選、排掉已有驗證邊的鄰居、一篇一次 Haiku 批次驗證、reverify 先記後刪（LLM 回來才動 DB）、strict 失敗往上拋。`notes.linking_version` 版本戳（`LINKING_VERSION = 2`），Stage 2 成功才蓋。`queue_manager._relink_worker`（Stage 7）低優先逐篇補跑：驗證邊最少先、額度警戒讓路、`processing_paused`／`relink_enabled` 可停、全域錯誤走 `analysis_circuit` 熔斷、只有「回覆解析不了」才算該篇。`leiden_maintain` 拿掉純向量補邊，重驗沒完維護先等。`BATCH_VERIFY_PROMPT` 改單行精簡 JSON、只列有意義候選。`run_once` 加 `max_thinking_tokens`，連結驗證傳 0。`scripts/relink_kickoff.py` 清了 560 列反向重複邊。筆記頁篩選列旁加「連結重新驗證中 N 則」。`/notes/stats` 多 `relink_pending`。
- 改了多米的 `~/.ainote/config.json`：`connection_similarity_threshold` 0.72→0.60、`max_connections_per_note` 6→10（備份 `config.json.bak-step2-20261108-094413`）。
- 測試 270→296 綠（新增 dedup、connector_reverify、relink_worker、claude_client_options）；tsc 過。文件：design.md 狀態機與 worker 表、tuning.md 三節、lessons_learned 四條新教訓。
- 重驗實測：LLM 呼叫間隔 5～10 秒，前 110 秒做完 18 則、新增 49 條驗證邊，零錯誤。11,276 則約 20 小時後端開機時間。

## 🚧 還沒做完 / 待決定

- **第 2 步 commit**：多米上一題還沒答（wrap-up 問了「要把第 2 步 commit 起來嗎」）。23 個檔案見 `git status`。建議訊息前綴 `feat(relink):`。
- **全庫重驗跑中**：看進度用 `curl http://127.0.0.1:8000/api/v1/notes/stats` 的 `relink_pending`，或 SQL `select count(*) from notes where linking_version = 2`。後端沒開就不會動（dev server 或桌面 app 都行）。
- **第 3 步還沒做**（等重驗跑完再做）：`leiden_rebuild.persist_rebuild` 改暖啟動（`leidenalg.find_partition(..., initial_membership=上一版 leiden_assignments)`）、用 `scripts/leiden_resolution_scan.py` 重掃 resolution（子題中位數目標 20～40 則）、邊權重加標籤 Jaccard。然後驗收照報告「做完怎麼驗」：零驗證邊筆記（原 4,128）、度數 ≤2 比例（原 38%）、fallback 歸戶（原 24%）、換種子 ARI（原 0.722）、住巨型子題比例（原 83%）、抽 30 條 0.60～0.70 帶新邊人眼看。
- **卡 task_c1599e1a**（多米未決）：analyzer 與 Leiden 命名也關掉 extended thinking，先量再改。CLI 預設 thinking 讓一次小任務燒 8,654 token、70 秒；關掉 207 token、3.9 秒。
- `QueueStrip.tsx` 其實是死元件（沒人 render），我還是改了它；要不要刪看第 4 步清理。
- 第 4 步（清理）未動：舊質心叢集 `threshold.py` 從 ingest 拿掉、`backfill_relink.py` 等一次性 script 刪掉。
- 從上一份帶過來、仍未動：1.1.9 未出（等全站新字體回饋）、`tauri.conf.json` version 還是 1.1.8、閘門 2～5、Special Elite、工具列 1280 折兩排。這次改動（dedup、relink、thinking）都還沒進任何安裝檔。

## 📌 關鍵決策（這次定下來的，下次別再爭論）

- 分類架構不換（Leiden 留著），要更好的分類就補驗證過的邊。實驗證明：只用 LLM 驗證邊的圖品質最好但只蓋 69%；單純加密 kNN 圖反而全併成巨型社群；標籤加權只小賺穩定度。概念層（GraphRAG 實體圖）先不做。
- 門檻只管召回（0.60 取 10），誤連把關交給 Haiku 批次驗證。不要再用調高門檻擋誤連，那是在餓驗證器。
- `skip_connector_llm_verification` 預設維持 True（其他安裝省額度）；多米的庫是 False，全走驗證。
- 重複筆記：status `duplicate` 保留原文與 embedding，不砍 row，還原只改 status；相似度高但「內容不同」（同段兩種改寫，509 對）不算重複、不碰。合併不碰 `updated_at`。
- 任何 worker 在 `await` 外部服務前，session 裡不能有未 commit 的寫入（抱寫鎖等 LLM 40 秒會讓全站 database is locked）。
- 全域錯誤（401、CLI 掛掉、逾時）不算在單篇頭上、不蓋版本戳；走熔斷器。
- `max_thinking_tokens=0` 只給結構化小任務（連結驗證；analyzer／命名待量）；草稿生成維持 CLI 預設。
- Leiden 維護在重驗沒跑完時先等，不在半驗證的圖上重建地圖。

## 📂 下個會話最重要的檔案

- `docs/linking_audit_2026-11-07.md` ← 整件事的報告、長期版計畫、執行紀錄、驗收指標
- `backend/app/services/ai/connector.py` ← 連結器（LINKING_VERSION、reverify、pick_candidates）
- `backend/app/workers/queue_manager.py` ← Stage 7 relink worker（`_relink_worker`、`classify_relink_failure`、維護等待）
- `backend/app/workers/tasks/process_note.py` ← `process_relink`、Stage 2 的近重複檢查與版本戳
- `backend/app/services/dedup.py`、`backend/scripts/dedup_near_duplicates.py`
- `backend/app/services/ai/claude_code_client.py` ← `_agent_options` / `max_thinking_tokens`
- `backend/app/services/ai/leiden_rebuild.py` ← 第 3 步要改暖啟動的地方；`scripts/leiden_resolution_scan.py` 重掃用
- `docs/tuning.md`（連結重驗、thinking、近重複三節）、`docs/lessons_learned.md`（四條新的）
- `backend/scripts/relink_kickoff.py`（`--reset` 可全庫重跑）

## ⏭️ 下一步從哪繼續

1. `git status --short`；若多米要 commit 第 2 步：`git add -A && git commit`（訊息照 e6c6b73 的風格，前綴 `feat(relink):`，結尾 Co-Authored-By 行）。
2. 確認重驗在跑：後端開著、`relink_pending` 在掉。沒開就 `cd backend && .venv/Scripts/python -X utf8 run_dev.py`（或 start-ai-note.bat）。想加速改 config `relink_concurrency: 2`（啟動時讀一次）。
3. `relink_pending` 歸零後：跑 `scripts/leiden_maintain.py` 讓地圖重算，再照報告「做完怎麼驗」量一次基準線比對（實驗腳本在舊會話 scratchpad 已不在，方法寫在報告附錄，要重跑就照附錄移植到 `backend/scripts/`）。
4. 第 3 步：暖啟動＋重掃 resolution＋標籤權重，動工前照專案規矩先給計畫、先 backup commit、先跑測試。
5. 卡 task_c1599e1a（analyzer／命名關 thinking）由多米決定要不要開。

## 🗑️ 這次會話的雜訊（下次別重新討論）

- 會話中 shell 測 `run_once` 得到 401「OAuth token expired」，是 Claude Desktop 開的 shell 沒帶 User 層的 `CLAUDE_CODE_OAUTH_TOKEN`，後端本身沒事。要在 shell 跑 LLM 測試，PowerShell 先 `$env:CLAUDE_CODE_OAUTH_TOKEN = [Environment]::GetEnvironmentVariable("CLAUDE_CODE_OAUTH_TOKEN","User")`，不要印出來。
- 一度誤把 11 則已驗證的戳記清掉，它們多跑一次而已，不用追。
- 後端 dev server 開著時改 backend 檔會觸發 reload、容易卡死：這次都是 preview_stop → 改 → preview_start。
- `database is locked`、一則 40～70 秒、重複浮到清單最上面——三件都已修、已記進 lessons_learned，不是未解問題。
- 近重複 dry-run 第一次算 1,948 則、最後合併 2,113 則：差的 165 則是 hash 相同但 cosine 不到 0.95（AI 標題摘要不同拉開向量），腳本已補「hash 相同就算」。
