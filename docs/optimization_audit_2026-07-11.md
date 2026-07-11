# 專案優化健檢報告（2026-07-11）

> ✅ **全部修復完成（2026-07-11）**：使用者指示「全做」，分 6 批提交，每批跑測試 + git commit。
> 測試從 87 增至 **106 passed**、`tsc --noEmit` 零錯誤。批次與 commit：
> 批A 額度防護+Phase C 死路 `dee1b41`／批B config+API+狀態機 `f46e284 480e1c7 bebfbed`／
> 批C 安全 `29e5e8d`／批D 前端 `0e15f90`／批E 衛生 `6dd78e5`／批F 舊報告開放項 `3dee02f`。
> 未做（大工程、單人低 ROI，已註記）：datetime→TIMESTAMP 全遷移（#14）、api.ts 拆檔（#24）；
> connector 重複查詢（#8）保留。個資檔已 git rm --cached。
> ✅ **歷史已清（2026-07-11 21:58）**：已跑 git filter-repo + force push，本機與 remote 全 refs
> 掃描確認無 CSV / .tmp_err.json / 任何金鑰（7/12 覆核）。清理前備份在 `distil-pre-filter-backup.bundle`
>（已 gitignore，內含個資，勿上傳）。
>
> ---


> 掃描方式：7 個並行 agent 分掃 AI pipeline、workers、API/DB、前端、設定成本、安全、工程健康度，
> 另派 1 個 agent 逐條追蹤 2026-07-02 舊報告 30 項的修復狀態。所有發現再各派一名「懷疑者」agent 讀碼反駁。
> 共回報 52 條，殺掉 2 條誤報，保留 **50 條**（P1×5、P2×14、P3×31）。
> 標記：✅ = 懷疑者讀碼驗證通過並經我人工抽查　⚠️ = 懷疑者驗證通過（機制成立、嚴重度可能微調）
>
> 基準健康度：backend pytest **87/87 綠**（11 秒）、frontend `tsc --noEmit` **零錯誤**。
> 抽查用的實機 config（`~/.ainote/config.json`）：`analysis_min_notes` 未設（=12）、`draft_auto_length`=true、
> `claude_call_timeout_seconds`=1800、`article_threshold`=30。這幾個值決定了下面哪些坑你自己會踩、哪些只有新安裝會踩。

---

## P1：現在就在損害系統，且日常狀態就會發生

### 1. ✅ Phase C 自動領域綜述永遠不會觸發（7/11 才上線的功能實質死掉）
- [leiden_draft.py:900](../backend/app/workers/tasks/leiden_draft.py) 的閘門是 `compilation_limit > 0 and not cands and ...`；`cands` 是「缺任一分析類型的配對」全集。
- 根因：候選判定（:864-877）只看覆蓋率、不看筆記數，但實際生成端（:749）有 `len(notes_for_ai) >= analysis_min_notes` 的門檻。配對成熟門檻 `DEFAULT_MIN_NOTES=8`、`analysis_min_notes` 預設 **12**——**任何 8–11 則筆記的配對會拿到文章、卻永遠生不出 gap/contradiction，覆蓋率永遠 <0.8，永久留在 `cands`**。無跨領域 peer 的配對同理（insight 永遠缺）。只要存在一個這種配對（170 配對幾乎必然有），`not cands` 恆為 False，`a84ce3f` 的「追平後每輪補一篇綜述」靜默失效，只剩手動按鈕能用。
- **你的實機正中此坑**：`analysis_min_notes` 未設 = 12。
- 修法：候選判定與生成端門檻對齊——筆記數 < `analysis_min_notes` 的配對不把 gap/contradiction 算進 missing；insight 無 peer 時持久化一個 sentinel。或把閘門從 `not cands` 改成「本輪 Phase B 沒有實際可做的工作」。補一條純邏輯 smoke test 釘住。

### 2. ✅ 訂閱額度耗盡時，Stage 1 會把整條 pending 佇列逐筆標成 error
- 錯誤鏈：[claude_code_client.py:156](../backend/app/services/ai/claude_code_client.py) raise `ClaudeUsageLimitError("Claude 用量已達上限…")` → [analyzer.py:74](../backend/app/services/ai/analyzer.py) 裸 `except Exception` 吞成字串 → [process_note.py:374](../backend/app/workers/tasks/process_note.py) 轉 RuntimeError。
- 這個訊息在兩個分類器都比對不到：[analysis_circuit.py:25](../backend/app/workers/analysis_circuit.py) `is_fatal_api_error` 只認 `"429"/"rate_limit"（底線）/402`，訊息裡是「用量已達上限」與帶空格的 `rate limit`，全 miss → `record_failure` 反而把 streak 歸零、熔斷永不開；`process_note._is_quota_or_billing_error` 同樣 miss → 筆記 `status='error'` 永久滯留。5 個 analysis worker 會把撞上額度牆的每一筆標成永久 error。
- 這正是 7/8 事故的同型失效，生成線已補防護，Stage 1 分析線漏了。
- 修法：analyzer 對 `ClaudeUsageLimitError`/`TimeoutError` re-raise 不吞；兩個分類器加「用量已達上限」marker 或直接 `isinstance` 判斷；`_analysis_worker` 迴圈加 usage 快照檢查。

### 3. ⚠️ QueueStrip 的 SSE 連線從不關閉，每進一次首頁洩漏一條
- [QueueStrip.tsx:16-45](../frontend/components/home/QueueStrip.tsx)：`new EventSource(...)` 是函式區域變數，沒存 ref；cleanup 只設旗標與 clearTimeout，健康連線的 `es.close()` 只在 onerror 路徑。掛在首頁、App Router 換路由必 unmount，往返 N 次累積 N 條活連線，每個狀態事件觸發 N 倍的 notes 清單全量 refetch。後端 heartbeat 永不主動斷（notifications.py:39），只有後端重啟才清。同 repo 的 `useNoteSSEPoller` 有正確 close，是遺漏不是設計。
- 修法：es 存進 ref，cleanup 時 close，照 `useNoteSSEPoller` 補三行。

### 4. ✅ notes 清單每筆回傳完整 raw_content + processed_text（前端根本不用）
- [notes.py:573](../backend/app/api/v1/notes.py) `_to_note_out` 把全文原樣塞進 NoteOut，一頁 50 筆、size 上限 500，且該頁有輪詢/SSE 刷新。前端點開 modal 才另抓全文（notes/page.tsx:303），清單只顯示 preview。對照組 search.py:50 早就做了 300 字截斷、drafts 清單 7/2 也改了 preview，唯獨 notes 漏。含幾則 YouTube 轉錄就是每次輪詢 MB 級傳輸（懷疑者還發現 `select(Note)` 順帶載了 1536 維 embedding，比回報更浪費）。
- 修法：仿 search.py/drafts，清單回 200-300 字 preview，詳情走 GET /notes/{id}。

### 5. ⚠️ Phase C 綜述的死路（與 #1 同源，另一個 agent 獨立命中）
- 同 [leiden_draft.py:900](../backend/app/workers/tasks/leiden_draft.py) 的 `not cands` 閘門被「永遠無法完成的候選」卡死。與 #1 合併處理即可。

---

## P2：規模一上來、或特定操作序列下就會咬人

### 效能 / 成本

6. ⚠️ **草稿 autosave 無限增生版本表**：[drafts.py:704](../backend/app/api/v1/drafts.py) 打字停 1.2 秒就 PATCH 一筆完整內文的 DraftVersion，一場編輯產生數十到數百筆全文快照，且無任何修剪。有意義的還原點（`before_style_polish`）1 分鐘內就被雜訊擠出 50 筆可見窗。修法：user_edit 型版本做時間窗合併或每草稿保留上限，永不刪 ai_generated/before_style_polish。
7. ⚠️ **長文檔位必被逾時砍**：[config.py:487](../backend/app/config.py) `claude_call_timeout_seconds` 預設 600，但 7/11 新增的「長文 8000–12000」preset 產出時間遠超 10 分鐘。逾時後每 3 分鐘重試白燒 token。**你的實機已手動設 1800 不受影響，新安裝會踩**。修法：預設改 1800，或存長文 preset 時後端聯動抬高 timeout。
8. ⚠️ **clusters/stats 全表輪詢**：[AnalysisDiagnostic.tsx:233](../frontend/components/ui/AnalysisDiagnostic.tsx) 對約 4000 個舊 TopicCluster 的全表端點 10 秒一輪（懷疑者實測 1.4 MB JSON、1.2 秒回應）；clusters 頁另 30 秒一輪且全列無虛擬化。修法：診斷面板輪詢放寬到 60 秒，後端加 top-N，隨舊路徑落日退役此面板。
9. ⚠️ **reanalyze 雙重分析**：[queue_manager.py:283](../backend/app/workers/queue_manager.py) 單筆 reanalyze 的 enqueue 路徑不把 status 改成 processing，輪詢 worker 會看到 pending 再跑一次完整 Stage 1+Stage 2。且 `_pick_one_pending` 自稱 atomic 實為 SELECT+讀後改（無 FOR UPDATE SKIP LOCKED），5 個 worker 會撿到同一筆。修法：enqueue 前條件式認領 `UPDATE ... WHERE status='pending'`；pick 改 `FOR UPDATE SKIP LOCKED`。
10. ⚠️ **重啟重燒已付費的 Stage 1**：[queue_manager.py:714](../backend/app/workers/queue_manager.py) 啟動時把所有 linking_pending 退回 pending，但真正卡住的只是「embedding 已寫、Stage 2 中途失敗」那批（因 `_pick_one_unlinked` 硬要求 embedding IS NULL）。Windows 上重啟頻繁，每次重啟把積壓的 linking_pending 整批重跑 Claude 分析。修法：重啟只退 processing；放寬 pick 條件讓 Stage 2 冪等續跑（順帶解掉舊報告 #3）。
11. ⚠️ **失敗配對無退避、餓死後排**：[leiden_draft.py:855](../backend/app/workers/tasks/leiden_draft.py) need_article 按筆記數 desc 排序、每輪固定取前 N。非額度類的持續失敗（如超長被 max_turns 掐斷）會讓同一批大配對永占批次頭部、每 3 分鐘重燒，後面健康配對永遠輪不到。修法：加行程內失敗記憶，連續失敗指數退避或移到候選尾端。

### 正確性 / 前端 bug

12. ✅ **設定頁 GET 失敗仍可儲存 → 靜默覆蓋後端調校值**：[settings/page.tsx:296](../frontend/app/settings/page.tsx) 載入失敗只顯示橫幅、儲存鈕照樣可按，此時 POST 的是寫死初始值（article_threshold 150、skip_connector_llm=false）。你的實機 config（article_threshold=30、connection_similarity=0.72）會被一次誤存洗回預設，把省錢旗標翻成 false 開始燒錢，UI 上再也找不到。修法：`if (!settings) return` + 儲存鈕加 `!settings` disabled；退役欄位整批移出 payload。
13. ✅ **「捨棄」按鈕不捨棄任何東西**：[drafts/page.tsx:1590](../frontend/app/drafts/page.tsx) onClick 只做 `setDirty(false)`，不還原內容。blur 觸發的 autosave flush 反而會把想捨棄的內容先存進後端（懷疑者發現標題編輯更是「主動儲存」）。修法：捨棄應 `autosave.cancel()` + 從伺服器 refetch 還原，或直接移除這顆會說謊的按鈕。
14. ✅ **SSE 串流無跨 chunk 行緩衝 → 回答靜默缺字**：[chat/page.tsx:201](../frontend/app/chat/page.tsx) `decode` 後立即 `split("\n")` 逐行 parse，跨 chunk 的 `data:` 行前半 JSON.parse 失敗被吞、後半被跳過，整段 delta 蒸發。WritingPartner（drafts/page.tsx:254）同款。長回答越容易命中，且存筆記時存的就是缺字版。修法：維護 buffer，只切完整行 parse，抽成共用 readSSE helper。
15. ✅ **刪掉最後一個對話後訊息全部消失**：[chat/page.tsx:337](../frontend/app/chat/page.tsx) 刪最後一個對話時 `newConv()` 只取 id 就丟棄、從未加入 state，activeId 指向不存在的對話，之後送出的訊息 map 不到 match 靜默消失，直到手動按「新對話」。修法：確保 activeId 永遠指向 convs 真實成員。
16. ✅ **/notes 頁狀態在批量分析期間完全凍結**：[notes/page.tsx:217](../frontend/app/notes/page.tsx) 依賴 `ainote:status_changed` 事件，但發事件的 useSSE 只掛首頁。停在 /notes 時沒有任何 SSE 訂閱，監聽器永不觸發。這是修舊報告 #12（SSE+輪詢疊加）時引入的新破洞。修法：useSSE 上移 AppShell 全域掛載，或給 notes 查詢補回 processing>0 時的 refetchInterval。
17. ✅ **全域搜尋的草稿結果永遠開錯篇**：[GlobalSearch.tsx:222](../frontend/components/ui/GlobalSearch.tsx) 連到 `/drafts?id=…`，但草稿頁深連結只認 `location.hash`，點了永遠落在第一篇。同 repo 其他入口都用 `/drafts#${id}`，只有這條抄錯。修法：改 `#`。

### 安全

18. ✅ **無 body 的 POST 端點可被任意網站 drive-by 觸發昂貴 LLM 生成**：[drafts.py:295](../backend/app/api/v1/drafts.py) `/generate`、`/generate-analysis`、superclusters `/rebuild` 都無 body、無 gate。無 body 的 POST 是 CORS simple request（無 preflight），CORS 只擋「讀回應」不擋副作用。你瀏覽到任何惡意頁面時，該頁 `fetch('http://127.0.0.1:8000/api/v1/drafts/generate',{method:'POST',mode:'no-cors'})` 就能讓後端實際跑生成——對這個 7/11 才因自動生成燒光額度斷線三天的 app，等於外部網頁能反覆榨乾額度。修法：對改狀態/觸發生成的路由加 origin 檢查（拒絕 `Sec-Fetch-Site: cross-site`）或要求自訂標頭強制 preflight。

---

## P3：低機率高傷害、成本浪費、或衛生問題（31 條，擇要）

### 額度防護的漏網路徑（與 P1 #2 同一主題，都該一起補）
- ✅ [draft_generator.py:317](../backend/app/services/ai/draft_generator.py) `generate_cross_domain_insight` 裸 `except Exception: return None`，吞掉 ClaudeUsageLimitError/TimeoutError（同檔兄弟函式都有 re-raise，唯獨這個漏）。
- ⚠️ [leiden_draft.py:776](../backend/app/workers/tasks/leiden_draft.py) Phase B 補分析與 `scan_and_trigger` 手動全量掃描把額度錯誤吞在內層，額度耗盡時 `usage_limited` 不觸發、`last_error` 永遠 None，每輪空燒。你計畫中的全量 `--apply` 若中途撞額度，剩下上百配對會逐一 spawn 逐一失敗。
- ✅ [process_note.py:450](../backend/app/workers/tasks/process_note.py) 429 那幾筆被標永久 error，但錯誤訊息承諾「稍後系統會自動重試」——實際沒有任何機制會重撿 error 筆記。文案在撒謊。

### 通知缺失
- ✅ [leiden_draft.py:248](../backend/app/workers/tasks/leiden_draft.py) 現役 Leiden 路徑生 article/gap/contradiction/compilation **全程不發任何通知**，只有 insight 有 broadcast。舊路徑的 `{type}_ready` 事件在新路徑整組消失，前端 toast/清單刷新收不到，只能靠輪詢。前端有真實消費者（useNotifications 監聽 article_ready 觸發 banner），是真 UX 退化。修法：`_save_draft` commit 後統一補 broadcast。

### 成本浪費
- ✅ [domain_synthesis.py:181](../backend/app/workers/tasks/domain_synthesis.py) 三處 ORM 全載：綜述吃全庫文章全文（只用一個領域）、insight 把整配對筆記含 1536 維向量撈回只用前幾則、`_archive_superseded` 每存一篇就載入所有機生稿全文。修法：加 domain 過濾 / 兩段式查詢 / `load_only`。
- ⚠️ [leiden_maintain.py:48](../backend/app/services/ai/leiden_maintain.py) `backfill_orphan_edges` 對互為近鄰的孤兒建出正反兩條重複邊（ON CONFLICT 只擋同向），`_fetch_pair_edges` 不去反向邊 → 切塊 Leiden 权重加倍、前端顯示重複連結；`added` 計數把 DO NOTHING 也算進去虛報。
- ✅ [leiden_draft.py:785](../backend/app/workers/tasks/leiden_draft.py) insight 無論有沒有生出東西都 `append("insight")`，`analyses_made` 心跳每輪虛報進度（又一個「前台顯示正常」的說謊計數器）。

### 設定 / config 衛生（config-cost 維度，多與 P2 #12 同源）
- ✅ [config.py:470](../backend/app/config.py) 「文章長度」UI 文案承諾「依素材多寡自動決定篇幅」，但 `draft_auto_length` 預設 False、無 UI 開關。**你手動設了 true 沒事，新安裝拿到固定範圍行為**——8 篇小配對被逼寫 8000 字。修法：預設改 true。
- ✅ [settings.py:140](../backend/app/api/v1/settings.py) article_threshold 三處預設打架（config.py=10 / settings API=150 / tuning.md=10），POST 無條件寫入。新使用者第一次存設定就把 supercluster 准入門檻從 10 抬到 150，靜默掏空領域層。你的實機（30）也會被推到 150。
- ✅ [settings.py:137](../backend/app/api/v1/settings.py) 前端寫死 `data_dir:""`、後端把空字串當「重置為預設」→ 每次儲存靜默刪掉自訂資料目錄（你的實機無此鍵，未觸發）。
- ✅ [config.py:27](../backend/app/config.py) `save_config` 非原子寫入 + `load_config` 靜默吞壞檔——config.json（含 API 金鑰）一次寫入中斷即整包歸零，下次寫入還會把損壞「洗白」成永久遺失。修法：temp + os.replace；壞檔改名保留現場而非回 {}。
- ✅ [config.py:238](../backend/app/config.py) 約半數數值 property 是裸 `int()/float()` 無 try/except，而 docs 把「手改 config.json」當主要調參介面。一個 `"1800s"` typo 讓所有 LLM 呼叫在讀設定時 ValueError。修法：抽 `_int_setting`/`_float_setting` helper 統一 try/except + clamp。
- ✅ [queue_manager.py:127](../backend/app/workers/queue_manager.py) `_AUTO_DRAFT_CALL_TIMEOUT=240` 是死旋鈕（`_guarded` 已明言不用），註解仍宣稱是 wall-clock 逾時，與 config 的 600/你的 1800 三個數字互相打架。另 config.py 兩處 docstring 數字過期（supercluster_similarity 寫 0.65 實為 0.55；max_connections 寫「降至 6」實為 3）。
- ✅ [settings/page.tsx:552](../frontend/app/settings/page.tsx) 「略過連結 Claude 驗證」勾選框已退役、文案還指向它；退役死 state（SRC_FILTERS、假「最近搜尋」、未實作的鍵盤導航提示）多處殘留。

### API / DB 正確性
- ✅ [notes.py:405](../backend/app/api/v1/notes.py) 編輯筆記與批量清理正文都不重算 content_hash → 去重指紋停在入庫當下，日後重匯入原內容會被誤判 duplicate 靜默丟棄（資料無聲流失）。
- ✅ [notes.py:566](../backend/app/api/v1/notes.py) `delete_notes_bulk` 收空陣列時手刻 SQL 組出 `IN ()` → PostgreSQL 語法錯誤 500。修法：開頭 `if not note_ids: return` + 換 SQLAlchemy `.in_()`。
- ✅ [uploads.py:29](../backend/app/api/v1/uploads.py) 檔案上傳無大小上限（匯入端點有 200MB），誤拖 2GB PDF 一次性吃進記憶體可能 OOM。

### 安全（單人 localhost 校準後仍成立）
- ⚠️ [uploads.py:53](../backend/app/api/v1/uploads.py) `/uploads/url` + `source_type=podcast` 是 Form 端點（simple request），把攻擊者 URL 丟給 yt-dlp 伺服器端抓取 = drive-by SSRF，可探內網。
- ✅ [capture.py:35](../backend/app/api/v1/capture.py) capture webhook 用 `request.json()` 不檢查 Content-Type，text/plain 的 no-cors POST 能靜默建筆記觸發整條分析管線（代燒 token、污染知識圖）；未設 token 時完全開放。修法：與 #18 同一套 origin 檢查。

### 前端其他
- ⚠️ [useSSE.ts:48](../frontend/lib/hooks/useSSE.ts) 重連計時器 unmount 時沒清除，後端重啟（常見操作）+ 離開首頁會孵出殭屍 EventSource。
- ⚠️ [drafts/page.tsx:213](../frontend/app/drafts/page.tsx) WritingPartner 缺 `key={draft.id}`，切換草稿後顯示上一篇對話但送出的 context 已是新草稿，答非所問。修法：加 key 一行。

### 工程健康度
- ✅ [requirements.txt:47](../backend/requirements.txt) 缺 alembic 與 psycopg2-binary——照文件重建 venv 後 `alembic upgrade head` 直接 ModuleNotFoundError（app 靠 init_db 的 create_all 自動建表，所以你這台能跑，但文件是壞的）。
- ⚠️ [session.py:91](../backend/app/db/session.py) Migration 雙軌漂移：0006 的 `draft_versions.label` 只進 alembic 軌、不在 init_db 兜底清單，而啟動流程從不跑 alembic。沒手動升級過的 DB（如從 7/6 前備份還原）會讓草稿生成鏈 UndefinedColumn。修法：new_columns 補上 label；中期讓 init_db 尾端自動 alembic upgrade。
- ✅ **[個資] [connections_backup CSV](../backend/scripts/backups/) + 根目錄 `.tmp_err.json` 被 commit 且已推上 GitHub**：2.2MB 連結語義解釋全文 + 錯誤傾印含筆記原文，都在 `github.com/domyweb666/distil`（目前 private，一旦轉 public 就是整份知識圖譜外流）。7/8 新加的 `backup_*/` ignore 救不了（目錄叫 `backups/` 不匹配，且早已入追蹤）。修法：`git rm --cached` 兩檔 + .gitignore 補規則；在意歷史就 filter-repo 清掉 force push。
- ✅ [docker-compose.yml:22](../docker/docker-compose.yml) redis 與 minio 定義在 compose、每次啟動被拉起，但整個 codebase 零引用（queue 是 in-process）。minio 此刻還在跑純燒資源。修法：compose 刪掉，只起 postgres。
- ✅ [README.md:150](../README.md) README 與 CLAUDE.md 指向 localhost:3000，實際跑 3200（照文件會開到空白頁）；CLAUDE.md 測試數量「約 50 個」實為 87。
- ⚠️ 測試缺口：[leiden_draft.py:271](../backend/app/workers/tasks/leiden_draft.py) `_archive_superseded`（歸檔使用者草稿的破壞性判準，7/11 才修過）與 `backfill_orphan_edges` 零測試。修法：把判準抽成純函式釘 ratio 邊界。

---

## 誤報區（查過了，不用再懷疑）

- ❌ **Stage 5 Leiden 重建與生成無互斥會產出「素材舊名稱新」的錯亂草稿**：無鎖屬實，但 marker 在函式入口就從舊掃描參數定死，真正交錯的情況產出的是「舊素材+舊名稱+舊 marker」全套同紀元一致，不是錯亂。危害不成立。
- ❌ **/drafts/transform 缺輸入長度上限可造超長 prompt**：writing_style 樣本有 `writing_style_max_chars` 截斷（預設 20000、硬上限 60000），證據鏈一半被直接反駁。

---

## 2026-07-02 舊報告 30 條追蹤

| 狀態 | 數量 | 編號 |
|---|---|---|
| ✅ fixed | 7 | #1 drafts分頁、#2 通知bug、#5 舊路徑落日、#6 notes N+1、#11 mutation invalidate、#12 SSE輪詢、#25 docs |
| 🟡 partial | 6 | #4 熔斷（生成線已修、分析線未修）、#10 虛擬化（後端解了前端沒）、#17 create_task錯誤回報、#18 三軌並存、#22 死code、#29 測試缺口 |
| 🔴 open | 14 | #3 Stage2卡死、#8 connector重複查、#13 同步enqueue、#14 datetime String、#15 FK ondelete、#16 bulk上限、#19 JSON三套、#20 semaphore、#21 _stage2_locks、#23 _split_sources、#24 api.ts拆檔、#26 scripts歸檔、#27 requirements、#28 frontend-legacy、#30 compose version |
| ⚪ obsolete | 3 | #7 cluster_ids索引（graph端點已刪）、#9 graph O(n²)（頁已刪）、#13 同步enqueue（改輪詢架構） |

> 注意：#3（Stage 2 卡 linking_pending）仍 open，且本次 #10（重啟重燒）與它同根，一起修最划算。#4 的分析線部分正是本次 P1 #2。

---

## 建議動工順序

| 批次 | 內容 | 理由 |
|---|---|---|
| **馬上** | P1 #1+#5（Phase C 死路）、P1 #2 + P3 額度漏網三條（Stage 1 額度處理）| 綜述功能實質沒在跑；額度耗盡會靜默壞掉，正是 7/8 事故同型 |
| **本週** | P1 #3+#4（SSE 洩漏 / notes 全文）、P2 #18 + P3 capture/uploads（drive-by CSRF/SSRF）| 效能與外部攻擊面，一次瀏覽惡意頁就中 |
| **順手** | P2 #12（設定誤存）、P2 #13/#14/#15/#16/#17（前端 5 個獨立 bug）、P3 通知缺失、config docstring 修正 | 多是一到數行的高性價比修復 |
| **全量重跑前** | P3 個資檔清 git、P3 config.py 預設值對齊（timeout/auto_length/article_threshold）、requirements 補 alembic | 影響新安裝與 repo 安全 |
| **長期** | 舊報告 open 的 14 條、測試缺口、migration 三軌收斂 | 分次還債 |
