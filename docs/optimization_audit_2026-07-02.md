# 專案優化健檢報告（2026-07-02）

> 掃描方式：5 個並行探查 agent 分別掃 AI pipeline、workers、API/DB、前端、工程健康度，共回報 82 條，
> 彙整去重後保留 38 條。高嚴重度項目已人工抽查驗證，標記說明：
> ✅ = 已讀碼確認　⚠️ = 高度可信但未逐行驗證　❌ = 誤報（列在文末避免下次重查）

---

## P0：現在就痛，或全量生成前必須處理

### 1. ✅ `/drafts` 清單無分頁、含全文回傳
- [drafts.py:287](../backend/app/api/v1/drafts.py) `list_drafts` 沒有 `.limit()`，每篇草稿的 `content` 全文都進 JSON。
- **為什麼是 P0**：Leiden 全量生成會一次進 ~436 篇草稿（很多篇上萬字），之後每次打開 /drafts 頁都是 10MB+ 的 payload。前端已經為清單卡頓做過補丁（commit 0a59d41 預覽預算 map），根因在後端。
- 修法：清單回傳改 preview（前 N 字）+ 分頁；詳情頁才拿全文。前端 4 個 type 的 query 一併調整。

### 2. ✅ gap/contradiction 生成完不發通知（縮排 bug）
- [generate_draft.py:255-281](../backend/app/workers/tasks/generate_draft.py)：`notification_manager.broadcast(...)` 和完成 log 都包在 `if draft_type == "article":` 裡面。gap / contradiction 草稿靜默入庫，SSE 不推、UI 不更新，使用者要手動刷新才看得到。
- 修法：把通知與 log 移出 article 分支（notification_type 的 dict 本來就寫好四種，明顯是本來就要發）。

### 3. ✅ Stage 2 例外時筆記卡死在 `linking_pending`
- [process_note.py:275-338](../backend/app/workers/tasks/process_note.py)：Stage 2 掛掉只記 `error_message` 不改 status，筆記永遠停在 `linking_pending`。啟動時的 `_reset_stuck_notes` 能救，但不重啟就一直卡。
- 修法：catch 區塊把 status 退回 `pending`（或給重試上限後標 `error`）。⚠️ 這是危險區 #2（跨 worker 狀態機），動之前整段看過 + 補測試。

### 4. ⚠️ 熔斷器不分 429（限流）跟 402（額度用完）
- [analysis_circuit.py:41-59](../backend/app/workers/analysis_circuit.py)：兩種錯誤同用 600 秒冷卻。429 過幾分鐘自己好；402 不加值永遠不會好，系統卻一直裝作「600 秒後再試」。
- 修法：分類錯誤字串，402/insufficient_quota 直接暫停並推通知叫使用者處理。

### 5. ✅ 舊路徑 vs Leiden 雙軌的落日計畫沒定
- 舊質心路徑（generate_draft.py 的 cluster 觸發）現在還活著，backend 一重啟就自己生草稿；Leiden 3c 也完備了。兩軌並跑 = 同一批筆記可能生兩份草稿、雙倍 token。
- 這不是 bug，是「決策欠著」：全量生成前先決定舊路徑觸發要不要關（例如 `article_threshold` 拉高或加 flag），不然 436 篇 Leiden 草稿 + 舊路徑繼續生，drafts 頁會很難用。

---

## P1：效能（規模一上來就會痛）

6. ✅ **notes 清單 N+1**：[notes.py:130-134](../backend/app/api/v1/notes.py) 註解寫「批量查詢連結數」，實際是 per-note 迴圈，一頁 20 筆 = 20 次 COUNT。改成一句 GROUP BY。
7. ⚠️ **drafts.cluster_ids JSON 無索引**：graph 端點全表掃 + Python 過濾（graph.py:353）。草稿變多後改 GIN 索引 + containment 查詢。
8. ⚠️ **connections 存在檢查重複兩次**：connector.py Phase 2a/2b 各跑一次相同雙向查詢，可併一次省一半 SQL；順便確認 connections 有 (source,target) 複合索引。
9. ⚠️ **前端 graph 頁 O(n²) 碰撞計算**：graph/page.tsx 每幀 3 次全對計算，300 節點就卡。上網格分割或 Barnes-Hut。
10. ⚠️ **草稿清單無虛擬化**：drafts/page.tsx 幾百筆全渲染。配合 #1 的後端分頁一起做。
11. ⚠️ **mutation 後 4 個 drafts query 全部 invalidate**：queryKey 分細（`["drafts", type]`）只失效對應那個。
12. ⚠️ **NoteDetailModal SSE + 10 秒輪詢疊加**：SSE 為主、輪詢降為 fallback。
13. ⚠️ **Notion/Readwise 同步後不 enqueue**：靠輪詢撿，大批同步時等很久。同步完直接入隊。

---

## P2：正確性隱患（發生機率低但真的會咬人）

14. ⚠️ **datetime 全存 String(32)**：模型層全是 isoformat 字串，排序靠字串序碰巧對。哪天混進非 UTC 或格式變化就爆。遷移到 `TIMESTAMP WITH TIME ZONE` 是大工程，至少先統一寫入端都走 `datetime.utcnow().isoformat()` 並寫進 design.md 當約束。
15. ⚠️ **Draft.cluster_id 外鍵沒 ondelete**：刪 cluster 會留孤兒草稿。加 `SET NULL`。
16. ⚠️ **bulk 操作沒上限**：reanalyze/delete bulk 的 note_ids 沒 max_length，Pydantic 加 `Field(max_length=...)`。
17. ⚠️ **create_task 背景任務沒錯誤回報**：drafts.py / clusters.py 多處 fire-and-forget，掛了使用者只看到「已排隊」。包一層 error logger。
18. ✅ **create_all + Alembic + session.py new_columns 三軌並存**：本機靠 create_all、正式靠 migration、Leiden 表靠 new_columns 手動 ALTER。目前能動，但每加一欄要記三個地方，遲早漂移。至少在 docs 寫清楚「哪張表歸哪套管」。
19. ⚠️ **JSON 解析三套實作**：analyzer / connector / writing_style_service 各自 find("{")+rfind("}")，容錯不一致。抽一個共用 `extract_json_from_response()`。
20. ⚠️ **semaphore lazy init 無鎖**：理論上可能雙重建立導致並發超限。改模組層直接建立。
21. ⚠️ **_stage2_locks 只增不減**：長期跑會慢慢吃記憶體。做完 pop 掉。

---

## P3：維護性 / 工程衛生

22. ✅ **死 code 清單**：`generate_insight_for_cluster`（已被 cross-domain 版取代、無人呼叫）、draft_generator 動態 max_tokens（CLI 後端不吃）、process_note.py:323 的 "database is locked" retry（SQLite 時代遺留，Postgres 不會發這個錯）、config.py:90-91 模組層孤兒 `@property`。
23. ✅ **`_split_sources` 前後端雙實作**：後端 drafts.py、前端 draftContent.ts 各一份，格式一改要同步兩邊。收斂到後端，API 直接回拆好的結構。
24. ⚠️ **api.ts 649 行該拆**：按資源拆檔 + 型別獨立。
25. ⚠️ **docs 落後現況**：tuning.md 還寫 `use_leiden_clustering` 預設 False「沿用舊路徑」，實際 Leiden 已上線、配對定址已 GA；風格潤稿 7.6 節之後的新旋鈕（sdk retry 等）沒補。
26. ⚠️ **scripts/ 歸檔**：4 個 patch_*.py 已完成使命、leiden_poc.py 是 PoC 參考，建 `scripts/archive/` 移進去。
27. ⚠️ **requirements 清理**：minio 服務在 compose 裡但後端零 import；OCR / yt-dlp 系列確認還用不用；版本沒鎖上限，建 lock 檔。
28. ✅ **frontend-legacy 沒防護**：不在 .gitignore（是內嵌 repo，`git add -A` 只會加 gitlink 不會加內容，但仍建議 .gitignore 加一行擋掉誤操作）。
29. ⚠️ **測試缺口 top 5**（規則 2 的長期欠債）：process_note.py、generate_draft.py、queue_manager.py（狀態機+熔斷）、threshold.py、supercluster.py。leiden_draft_smoke / leiden_name_smoke 已有，搬進 pytest 體系。
30. ⚠️ **docker-compose.yml 的 `version:` 欄位**：v2 已棄用，每次指令都印警告。刪掉那行。

---

## 誤報區（查過了，不用再懷疑）

- ❌ 「backend/.venv 進 repo」：`git check-ignore` 確認有 ignore。
- ❌ 「SQLite lock retry 會掐死 worker」：DB 是 PostgreSQL，該錯誤字串不會出現，真實問題是死 code（見 #22）。
- ❌ 「start-ai-note.bat 開 3200 是寫錯」：這台機器 port 3000 被系統保留（EACCES），3200 是刻意的。

---

## 建議動工順序

| 批次 | 內容 | 大小 |
|---|---|---|
| 第一批（全量生成前） | #1 drafts 分頁+瘦身、#2 通知 bug、#5 舊路徑落日決策 | 半天 |
| 第二批 | #3 Stage 2 卡死、#4 熔斷分類、#6 N+1、#22 死 code 清理 | 半天到一天 |
| 第三批 | P1 前端效能組（#9 #10 #11 #12） | 一天 |
| 長期 | #14 datetime、#18 schema 三軌、#29 測試 | 分次 |
