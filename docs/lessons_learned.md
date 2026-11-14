# lessons_learned.md — Distil 踩坑紀錄

> AI 的「免疫系統」。修過一次的坑、走過的彎路、絕對不要再踩的地雷。  
> 格式：**現象 → 根因 → 正確做法**。新條目加在對應分類最上方。

---

## 🔴 Model / API

### 訂閱額度耗盡 → 生成「無聲空轉」三天查不到根因（2026-07-08~11）

- **現象**：自動生成開關開著、`now_generating` 有主題、claude.exe 有 spawn，但草稿數永遠不動、前台顯示「無錯誤」
- **根因**：Claude 訂閱額度耗盡（`You're out of extra usage · resets ...`）。兩種表現：
  1. CLI 直接回錯（log 有 `Draft generation failed`，但被 `_guarded` 吞掉、心跳 last_error 沒寫）
  2. CLI 無聲重試、長輸出停擺（SystemMessage + RateLimitEvent 後零輸出直到 timeout）；**小 prompt 能過、長生成跑不完**，所以像「卡死」
- **排查 SOP**（生成零產出時，順序執行）：
  1. 先直接打最小 CLI 呼叫分辨額度/環境 vs 程式：`backend\.venv\...\_bundled\claude.exe -p "回覆OK"`
  2. 再用 SDK 探 RateLimitEvent payload（`overage_status=rejected` + `out_of_credits` = 額度耗盡）
  3. 看 log 時**確認檔案 LastWriteTime**，別 tail 到已被 rotate/reload 換掉的死檔（就是這步誤導了整整一個 session）
- **防護**（2026-07-11 落地）：`run_once` 遇 RateLimitEvent status=rejected 拋 `ClaudeUsageLimitError`；`run_auto_generation` 回傳 `last_error/usage_limited`、撞額度整輪收手；worker 冷卻 30 分；`/auto-generation/status` 與筆記頁狀態列顯示 last_error
- **禁忌**：`draft_generator._generate_with_prompt` 對額度/逾時錯誤要 `raise` 不要吞成 `return None`，吞掉＝前台永遠查不到原因

### Anthropic 已下架 model ID → 404 `not_found_error`

- **現象**：以前預設的 `claude-3-5-haiku-20241022`、`claude-3-5-sonnet-20241022` 現在呼叫會回 404
- **根因**：Anthropic 定期下架舊 snapshot
- **做法**：
  - `config.py` 的 `_DEFAULT_*_MODEL` 改為現行 ID（目前 Haiku 4.5 / Sonnet 4.6）
  - 下架過的 ID 一律加進 `_LEGACY_MODEL_MARKERS`，讓 `_normalize_anthropic_model()` 自動把舊 config.json 裡的 legacy ID 替換掉
  - **絕對不要刪 legacy marker**，舊使用者的 config.json 還存著
- **參考**：<https://docs.anthropic.com/en/docs/about-claude/models>

### 小任務也在燒 thinking token：每次連結驗證 70 秒、8,600 token（2026-11-08）

- **現象**：relink worker 一則筆記要 40～70 秒，輸出只有兩百字。單獨量：trivial 呼叫 3 秒，10 候選驗證 70 秒，`usage.output_tokens` 8,654。
- **原因**：Claude Code CLI 預設開 extended thinking，Haiku 把 8,000 多個 token 花在想。輸出砍短沒用，時間不在輸出。
- **做法**：`ClaudeAgentOptions(max_thinking_tokens=0)`，`run_once` 加同名參數，連結驗證傳 0 → 3.9 秒、207 token。判斷結果看不出差別。
- **延伸**：analyzer、命名這類結構化小任務大概也一樣在燒，先量再關；草稿生成要品質就留著。查 `ResultMessage.usage` 比猜快。

### 不要直接用 `from anthropic import Anthropic`

- **現象**：繞過 `claude_code_client.run_once()` 直接呼 API 會漏 token_tracker 計帳，也不會觸發 circuit breaker
- **做法**：一律走 `backend/app/services/ai/claude_code_client.py`

---

## 🔴 AI Pipeline 行為

### Analyzer 輸入超過 3000 字 → concept_score 被稀釋

- **現象**：note 很長（例如 5000 字筆記），analyzer 抓出來的 concept 分數偏低
- **根因**：Claude 在長文中難以聚焦重點概念，信號被雜訊沖淡
- **做法**：`analyzer.py` 把 `processed_text` 截到 3000 字才送進 prompt
- **歷史**：曾是 4000，`commit 42dcf84` 降到 3000 改善
- **禁忌**：不要「好心」放寬回 4000 或拿掉截斷

### Short note（< 100 字）不應該送 Claude

- **現象**：像「今天天氣真好」這種 note 也會燒一次 API
- **做法**：< 100 字的 `processed_text` 跳過 analyzer，走規則式給低 concept_score（通常直接歸為 `junk`）
- **禁忌**：不要為了「統一流程」拿掉這條優化

### `skip_connector_llm_verification = True` 會產生假連結

- **現象**：單純靠向量相似度連 Connection，有時會把「區塊鏈共識機制」跟「樂團共識會議」這種表面相似的 note 連起來
- **做法**：預設 `True` 是為了省錢。若使用者抱怨連結品質，先建議把這個關掉看看再調 threshold
- **禁忌**：**改預設值前先討論**

---

## 🔴 Windows / 啟動 / 進程

### `--reload` 熱重載會被 SSE 長連線 + 背景長任務卡死 → 整個後端無回應（2026-07-16）

- **現象**：改了 backend 檔案後，port 8000 TCP 連得上但所有 HTTP 請求逾時（連 `/docs` 都不回）。log 停在 `WatchFiles detected changes... Reloading...` → `Shutting down` → `Waiting for connections to close.` 之後就沒下文。
- **根因**：uvicorn graceful shutdown 要等「所有連線關閉 + 背景工作結束」，但這個 app 有兩種永遠等不完的東西：
  1. `/api/v1/notifications/stream` 的 SSE 連線——前端 EventSource 掛著就永不關閉
  2. 啟動維護型長任務（例如 Leiden 重建 3000+ 筆、或進行中的 claude.exe 呼叫）
  舊 worker 關不掉 → 新 worker 起不來 → 服務假死。若這時再手殺 worker，reloader 不會自動重生（uvicorn 只在檔案變更時 respawn）。
- **正確做法**：改 backend code 後如果服務沒回來，不要等——直接整棵樹重啟（先 `Get-CimInstance Win32_Process` 認清 run_dev 的父子鏈再殺，別誤殺桌面版的 claude.exe），或改檔前先關掉前端分頁減少 SSE 連線。
- **參考**：2026-07-16 主題寫作優化時踩到；診斷過程順帶確認 claude.exe 子進程的父子關係判讀法（見 `lesson_waitfor_anyio_deadlock` 記憶）。

### `uvicorn --reload` 在 Windows 上強制 SelectorEventLoop，Claude SDK 無法 spawn 子進程

- **現象**：批量分析全部失敗，log 出現 `CLIConnectionError: Failed to start Claude Code:`（冒號後空字串）。打開完整 traceback 看到 `cause=NotImplementedError`，最深一行是 `asyncio/base_events.py:498` 的 `_make_subprocess_transport`。
- **根因**：
  - Claude SDK 透過 `anyio.open_process` → `asyncio.create_subprocess_exec` 啟動 `claude.exe`，**Windows 上只有 `ProactorEventLoop` 支援 subprocess_exec**，`SelectorEventLoop` 會直接拋 `NotImplementedError`
  - uvicorn ≥ 0.36：`Config.use_subprocess = bool(reload or workers > 1)`，即 `--reload` 模式下 `use_subprocess=True`
  - `uvicorn/loops/asyncio.py:asyncio_loop_factory` 看到 `use_subprocess=True` 直接回傳 `SelectorEventLoop`（不是 Proactor）
  - 在 `app/main.py` 裡 `set_event_loop_policy(WindowsProactorEventLoopPolicy())` **沒用**，因為 uvicorn 的 `Server.run()` 在 import 你的 ASGI app 之前就先讀 `loop_factory`
  - 「為什麼原本好好的」：早期 uvicorn 沒這個分支邏輯，升級後才壞。本次是 import 功能那次 commit 順便升級了 uvicorn / transitive dep
- **正確做法**：
  1. 新增 [`backend/run_dev.py`](../backend/run_dev.py)：在 `import uvicorn` **之前**就 monkey-patch `uvicorn.loops.asyncio.asyncio_loop_factory`，強制一律回 `ProactorEventLoop`
  2. 用 `python -X utf8 run_dev.py` 啟動，**不要再直接呼 `python -m uvicorn ... --reload`**
  3. `start-ai-note.bat` 已改用 `run_dev.py`
- **判斷方法**：log 看到 `Failed to start Claude Code:` 後面是空字串 → 加個 logger 把 `__cause__` 印出來，看到 `NotImplementedError` 在 `_make_subprocess_transport` 就是這條
- **禁忌**：
  - 不要在 `app/main.py` 改 patch（時序不對，會看似動了但無效）
  - 不要把 `run_dev.py` 簡化掉、改回 `python -m uvicorn`
  - 改 uvicorn 版本之前先看 `loops/asyncio.py:asyncio_loop_factory` 的邏輯有沒有變
- **歷史**：診斷耗時長，因為錯誤訊息空白 + 跟 SDK 認證問題（見下一條）疊加，看起來像認證問題

### 生成進行中改 backend 檔案：熱重載卡死 port，殺子進程救不回來

- **現象**（2026-07-11）：文章生成中存檔任何 backend 檔案，`--reload` 觸發重啟後 port 8000 從此無回應。log 停在 `Waiting for connections to close`；殺掉 SDK 的 `claude.exe` 子進程後，分塊生成迴圈只當「那一塊失敗」，馬上又 spawn 新的 claude.exe，殺不完。
- **根因**：
  - uvicorn 熱重載要等舊 worker 優雅退出，但生成 task 還在跑（單塊逾時上限 30 分），舊 worker 退不掉、新 worker 起不來
  - 就算把舊 worker `Stop-Process` 硬砍，reloader 重生的新 worker 也接不了手：繼承的 listen socket 已綁過舊 worker 的 IOCP，`CreateIoCompletionPort` 拋 `WinError 87 參數錯誤`，accept 全部失敗——這棵進程樹救不回來
- **正確做法**：整組砍掉重啟（launcher + reloader + worker 三層 python 都要），不要只殺 claude.exe 或只殺 worker。判斷卡死：`Get-NetTCPConnection -LocalPort 8000` 一堆 `CloseWait` 就是了
- **禁忌**：生成高峰期不要順手改 backend 檔案觸發 reload；要改就準備好整組重啟

### Claude SDK 不接 OAuth token，需要 `setup-token` 簽出的 long-lived token

- **現象**：修好上一條 ProactorEventLoop 之後，`claude.exe` 真的啟動了，但所有分析都回 `Claude Code SDK returned error: Not logged in · Please run /login`。直接跑 `claude.exe auth status` 卻顯示 `loggedIn: true`，看起來互相矛盾
- **根因**：
  - 互動登入（你在 terminal 用 Claude Code 開對話那種）拿到的是 `oauth_token`（短效、與當前 session 綁定）
  - SDK 程式呼叫模式（`--output-format stream-json --verbose`）**只認 long-lived token**（`CLAUDE_CODE_OAUTH_TOKEN` 環境變數那種）
  - 兩個都叫「認證」但是不同 channel，`auth status` 看的是 OAuth token、SDK 看的是 long-lived token
- **正確做法**：
  1. 互動式 PowerShell 跑：
     ```powershell
     & "E:\AI NOTE\backend\.venv\lib\site-packages\claude_agent_sdk\_bundled\claude.exe" setup-token
     ```
     會產一個 `sk-ant-oat01-...` 開頭、一年有效的 long-lived token
  2. 設成使用者環境變數：
     ```powershell
     [Environment]::SetEnvironmentVariable("CLAUDE_CODE_OAUTH_TOKEN", "<token>", "User")
     ```
  3. 重啟 backend（新進程才會繼承這個 env var）
- **禁忌**：
  - 不要把 token 寫進 `.env` checked-in 進 git
  - 不要把 token 貼到聊天視窗、issue、log；萬一外流要去 Anthropic console 撤掉重產
  - 不要以為 `claude /login` 互動登入完就 OK，那只給 `auth status` 用
- **附註**：`setup-token` 需要真實 TTY（基於 Ink raw mode），無 TTY 環境（CI、background bash）會直接拋 `Raw mode is not supported`，必須在使用者親自開的 terminal 跑

### `uvicorn --reload` 在 venv 上會 spawn 系統 Python 子程序，搞死 Claude SDK

- **現象**：批量分析時，6,000+ 筆 note 全部秒失敗，error_message 都是「Claude CLI 無法啟動」。`processing` 永遠 0，circuit breaker 一開就 600 秒。重啟一次就會帶出 1,000+ 筆新 error。
- **根因**：用 `python -m uvicorn ... --reload` 從 venv 啟動時，**venv Python (parent)** 會 spawn 一個 **系統 Python (child)** 作為 worker（路徑像 `C:\Users\xxx\AppData\Local\Programs\Python\Python310\python.exe`）。這個系統 Python **沒裝 claude_agent_sdk** 或環境不一樣，所以 SDK `query()` 一呼叫就拋 `CLIConnectionError("Failed to start Claude Code:")`。即使把 `--reload` 拿掉換成 `--workers 1`，仍然有系統 Python child（疑為 multiprocessing.spawn 行為），但只要 parent 是 venv 且環境完整，**child 就只是側產物，不影響 analysis**。
- **判斷方法**：
  ```powershell
  Get-WmiObject Win32_Process -Filter "Name='python.exe'" |
    ForEach-Object { "PID=$($_.ProcessId) Parent=$($_.ParentProcessId): $($_.ExecutablePath) :: $($_.CommandLine)" }
  ```
  看 parent 是 venv 還系統 Python。如果**多個獨立 uvicorn**（不是 parent-child 關係，cmdline 完全一樣的兩個）→ 之前重啟沒清乾淨，要全部 kill。
- **正確啟動順序**：
  1. `Get-WmiObject Win32_Process -Filter "Name='python.exe'" | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }`
  2. `Get-NetTCPConnection -LocalPort 8000 -State Listen` 確認 port 釋放（沒輸出表示 OK）
  3. 從 `E:\AI NOTE\backend` 啟動：`.venv\Scripts\python.exe -X utf8 -m uvicorn app.main:app --host 127.0.0.1 --port 8000`
  4. 開另一個視窗 `curl http://127.0.0.1:8000/api/v1/notes/stats`，確認 `analysis_circuit_open: false`、`processing > 0`
- **禁忌**：
  - 不要在 backend 跑著時編輯 `main.py` 觸發 `--reload`，舊進程沒釋放 port 8000 會撞 `WinError 10013`
  - 不要假設 `sys.stdout.reconfigure(encoding="utf-8")` 能取代 `-X utf8`，前者只修父程序自己的 stdout，不影響子程序 pipe / 檔案 I/O 預設 codec
  - 不要憑「circuit breaker 自然恢復就好」放著等，恢復後若根因還在會立刻再炸 1,000+ 筆 error，要先確認進程乾淨
- **歷史**：踩過至少 3 次（每次新對話框都掉進去同一個坑）

### CP950 編碼讓 Claude SDK 死在 emoji

- **現象**：`UnicodeEncodeError: 'cp950' codec can't encode character '\U0001f44b' in position 4`，所有 note 都標 error
- **根因**：Windows 繁體中文 locale 預設 codec 是 CP950，無法處理 Claude 回傳的 👋 / ✨ 等 emoji。Python 沒帶 `-X utf8` 啟動時，`subprocess` 模組對子程序 stdin/stdout 預設用 locale codec
- **做法**：Python 啟動時帶 `-X utf8`（已寫在 [`start-ai-note.bat`](../start-ai-note.bat) 的 `python.exe -X utf8 ...`）
- **禁忌**：
  - 不要改 `start-ai-note.bat` 把 `-X utf8` 拿掉
  - 不要靠 `sys.stdout.reconfigure(...)` 修，那只解父程序，子程序 pipe 不受影響

---

### content_hash 只擋「完全相同」，35% 筆記有近重複雙胞胎（2026-11-07）

- **現象**：同一段文字差兩三個字、簡繁或標點不同、截掉一句的版本各算一筆。全庫 13,389 則裡 4,735 則（35%）有相似度 ≥ 0.95 的鄰居。雙胞胎佔掉每篇 6 個連結名額、灌水「連結 N 則」、同一段進同一篇草稿兩次。
- **原因**：v1 的去重鍵只壓空白、不轉繁體、不去標點；hash 比的是 raw_content，差一個全形逗號就是另一筆。
- **做法**：`dedup_key` v2 當 hash 鍵，`PRAGMA user_version` 記演算法版本、`init_db` 落後就重算全部；Stage 2 算完 embedding 後查最近鄰，≥ 0.95 且正規化後一篇包含另一篇就併（`services/dedup.py`）；既有的用 `scripts/dedup_near_duplicates.py` 一次合併（預設 dry-run，`--apply` 先備份 DB）。
- **禁忌**：相似度高但內容不同的（同一段的兩種改寫）不是重複，不能只看 cosine；`merge_duplicate` 不砍 row、不動 embedding，還原只改 status。

---

### 連結門檻設太高把 LLM 驗證器餓死，洞再被純向量 backfill 填回來（2026-11-07）

- **現象**：驗證開著，但 31% 筆記零驗證邊；Leiden 分群用的圖 63% 是維護補的純向量邊，「區塊鏈共識 ↔ 樂團共識」那種誤連就是它們。
- **原因**：召回門檻 0.72、每篇 6 候選，可是這批短筆記第 6 近鄰相似度中位數只有 0.664，多數筆記只送 1～2 個候選給 Haiku。空缺由 `backfill_orphan_edges` 用 0.65 純向量補，等於把驗證繞掉。
- **做法**：門檻只管召回（0.60 取 10）、誤連交給批次驗證；`linking_version` 版本戳 + relink worker 低優先全庫重驗（reverify 先刪未驗證邊）；維護不再補純向量邊，重驗沒跑完就不重建地圖。
- **禁忌**：不要再用「調高門檻」擋誤連，那是在餓驗證器。要省額度調 `relink_enabled` / `relink_concurrency`，或開 `skip_connector_llm_verification`（明知品質差）。

---

## 🔴 Worker / 狀態機

### 依賴靜默回 `None` → 筆記被無限重撿，worker 零間隔熱迴圈（2026-08-16）

- **現象**：筆記永遠顯示「連結中」；同時右上角通知每秒好幾則、關掉一則立刻補一則，看起來關不掉
- **根因**：三段各自「合理」的邏輯串起來變成死循環——
  1. `embedder.generate_embedding()` 沒有 OpenAI 金鑰時直接 `return None`，**不設 `_disabled`、不記錄任何狀態**
  2. Stage 2 拿不到向量就跳過連結偵測，照樣把筆記標成 `ready`，`embedding` 留 NULL
  3. `_pick_one_unlinked()` 把「`ready` 且 `embedding IS NULL`」當舊版待連結**重撿**
  → linking worker 的煞車 `embedding_service_paused()` 永遠是 False，`note_id` 又永遠有值（不會走到 `sleep`），變成零間隔熱迴圈。每繞一圈還廣播 4 個 `note_status_changed` SSE，前端通知被洗版（= 那個「關不掉的提示」的真身）
- **觸發條件**：`ai_mode` 是 `codex_cli` 或 `api`（Gemini 等）而沒填 OpenAI 金鑰。這兩種模式的使用者**本來就沒有理由持有 OpenAI 金鑰**，所以是預設會踩到的路徑，不是邊緣情況
- **做法**：
  - 缺金鑰／冷卻中都算 `embedding_service_paused()`，且用**即時判定**（讀 `settings.openai_api_key`）而非 sticky 旗標——填了金鑰立刻恢復，不用重啟也不用 `/system/resume`
  - 非致命失敗（網路、5xx、逾時）連續 3 次進 120 秒冷卻再自動恢復。只靠致命錯誤（401/403/quota）設 `_disabled` 擋不住這類熱迴圈
  - 區分「缺金鑰暫停」與「呼叫失敗停用」：`embedding_paused_by_error()` 給 `/system/resume` 用，否則它會回報清除成功但狀態燈馬上又亮
  - 前端通知走白名單，`messages[event.type]` 查不到就不彈。原本 fallback 成 `event.type`，等於把內部進度訊號當文案推到使用者臉上
- **禁忌**：
  - 任何「取不到就 `return None`」的依賴，都要問一句**它的呼叫端會不會被重撿**。靜默降級 + 冪等重撿 = 熱迴圈，兩邊單看都沒錯
  - worker 迴圈裡「撿到東西就不 sleep」的寫法，前提是「處理過的東西不會再被撿到」。這個前提一旦破掉就是 100% CPU 空轉，而且症狀會偽裝成別的東西（這次偽裝成前端通知 bug）
- **參考**：`embedder.py` / `queue_manager.py:_pick_one_unlinked` / `useNotifications.ts`；測試見 `tests/test_embedder_pause.py`

### LLM 呼叫期間別抱著 SQLite 寫入交易（2026-11-08）

- **現象**：relink worker 一開跑，5 個分析 worker 的 `UPDATE notes ... RETURNING id` 連續 `database is locked`（busy_timeout 15 秒都等不到）。
- **原因**：reverify 先 `DELETE` 舊的未驗證邊、再 `await run_once(...)` 等 Haiku 回覆 30～40 秒。DELETE 一下去 SQLite 就開了寫入交易，整段等待期間寫鎖都在這條 session 手上，WAL 模式只救讀者、救不了寫者。
- **做法**：連結器把「要刪的邊」先記在記憶體，LLM 回來之後才一口氣刪＋建、flush、commit（`connector.detect_connections` 的 `_drop_unverified`）。通則：任何 worker 在 `await` 外部服務（LLM、OpenAI、HTTP）之前，session 裡不能有未 commit 的寫入。
- **順帶**：同一支 worker 第一版把 401 這類全域錯誤算在單篇頭上，三次就蓋版本戳當「已重驗」。全域錯誤要走熔斷器（`analysis_circuit`），只有「LLM 回覆解析不了」才算該篇（`queue_manager.classify_relink_failure`）。

### 卡住的 note 不要直接 `DELETE`

- **現象**：note 停在 `processing` 或 `linking_pending` 很久沒動
- **根因**：worker 崩潰或 circuit breaker 打開後沒恢復
- **做法**：`queue_manager` 的 mock window event 會定期掃「卡太久」的 note 把 status 打回 `pending` 重試
- **禁忌**：看到 `processing` 卡住不要手動刪 row，等 mock window 掃或手動把 status 改回 `pending`

### Worker 跨狀態改 status 要整段看過

- **現象**：改了 Analysis worker 但忘了 Linking worker 也假設某個 status
- **做法**：動 worker 之前先把 `workers/queue_manager.py` + 四個 `tasks/*.py` 整段讀過，確認狀態交接不斷鏈
- **提示**：狀態機完整圖在 [`design.md`](design.md#2-note-狀態機)

---

## 🔴 匯入 / Ingestion

### 匯入計數要在 parser 丟棄「之前」數，否則靜默漏算

- **現象**：使用者匯入 100 個檔，前端顯示「找到 70、匯入 70、略過 0」，另外 30 個檔沒進來也沒任何說明
- **根因**：`ImportResult.total_found` 用 `len(parsed_notes)` 計算，而 `parsed_notes` 是 parser **丟棄完之後**的存活清單。不支援副檔名、空內容、解析例外全在進清單前就消失，既不進 total_found 也不進 skipped
- **做法**：
  - parser 回傳 `ParseResult(notes, dropped)`，每個丟棄項帶 `DropRecord(reason)`
  - `total_found = imported + len(dropped_records)`（真實提交數），不是存活數
  - 顯示桶（duplicates / skipped / dropped）全部從 `by_reason` 導出，別各自用獨立 counter，否則 parse 階段和 loop 階段的丟棄會對不起來
- **禁忌**：不要用「四個顯示桶相加」當 total_found——parse 階段的 empty/junk 不在任何 loop counter 裡，會被漏掉（這個 bug 重構時犯過第二次，靠對抗式審查才抓到）

### in-memory 同批去重集不能在 savepoint 內先寫

- **現象**：兩筆相同內容，第一筆寫入時因並發標籤 UNIQUE 撞車回滾，第二筆被判「同批重複」略過——結果兩筆都沒進 DB，內容永久遺失
- **根因**：`ingest_note` 在 `db.flush()` 後、標籤 / 附件寫入前就 `seen_hashes.add(h)`。標籤 flush 撞 `Tag.name` UNIQUE 時 `begin_nested()` savepoint 回滾了 note INSERT，但 in-memory set 不會跟著回滾，殘留的 hash 讓後續相同內容誤判重複
- **做法**：hash 只在 savepoint **成功提交後**由呼叫端加。`ingest_note` 把 `content_hash` 放進 `IngestOutcome` 回傳，呼叫端在 `status==created` 分支才 `seen_hashes.add(outcome.content_hash)`
- **禁忌**：任何「非交易性副作用」（in-memory set、外部計數、發通知）都不要放在 savepoint / transaction 裡的可失敗點之前

---

## 🔴 DB / Migration

### 搬資料庫時，靠索引才快的函式變成每次全表掃（2026-11-15）

- **現象**：連結器每處理一則筆記，關鍵字召回就花 0.5 秒；Ctrl+K 每次搜尋 0.3 秒。沒有任何錯誤，只是慢，匯入上萬則時這一項就要跑上萬次
- **根因**：PG 時代 `similarity()` 背後有 GIN trigram 索引。2026-07 搬到 SQLite 時，為了讓 SQL 原封不動，把它改成 Python 註冊的 UDF。函式名字和結果都一樣，索引卻沒跟著過來，變成每次查詢對每一則筆記的 title、summary 各呼叫一次 Python、當場重切 trigram。搬家時的測試只驗「結果對不對」，沒驗速度，所以四個月沒人發現
- **做法**：
  - 換資料庫之前，先列出所有「靠索引才快」的查詢（trigram、向量、全文、JSON 索引），逐條確認新資料庫怎麼達到同樣的速度，不能只確認函式存在
  - 相容用的 UDF 可以當過渡，但要在真實資料量上量一次時間
  - 這次的解法是預先算好的側表，見 `docs/design.md` §5.1
- **參考**：commit d0a96e6；量測數字在 design.md §5.1
- **禁忌**：不要看到「SQL 一行都不用改」就當作搬完了

---

### Alembic migration 檔存在 ≠ 實際 DB 有跑過（search 500 半年沒人發現）

- **現象**：`/api/v1/search` 一直回 500（`function similarity(...) does not exist`）；查 DB 發現 0001 的 HNSW 向量索引、0004 的 pg_trgm extension 統統不存在，13k 筆的向量查詢一直在全表掃描
- **根因**：實際 DB 是靠 `init_db()` 的 `Base.metadata.create_all` 建表的，alembic migration 從未在這顆 DB 上執行；migration 檔看起來都在，但只是「紙上索引」
- **做法**：
  - 這個專案的 schema 事實來源是 `backend/app/db/session.py` 的 `init_db()`（extension、補欄位、索引都在 Step 0–3），不是 alembic
  - 新增 extension / 索引時往 `init_db()` 加（`IF NOT EXISTS`），alembic 檔可以同步維護但別假設它跑過
  - 懷疑索引沒生效時直接查：`SELECT indexname FROM pg_indexes WHERE tablename='notes'`
- **參考**：2026-07-03 已把 pg_trgm、兩顆 HNSW、created_at/updated_at、drafts 複合索引全部補進 `init_db()` 並對現行 DB 建齊
- **禁忌**：不要只看 `migrations/versions/` 有檔案就認定索引存在

---

### `git worktree remove` 順著 node_modules 連結刪掉主專案的套件（2026-11-09）

**現象**：清理一個乾淨、已併進 master 的舊 worktree，`git worktree remove` 報 `Invalid argument` 中途失敗。事後發現主專案 `frontend/node_modules` 少了 71 個套件（照字母順序從 `.bin`、`@alloc`、`@babel` 一路刪下去）。前端 dev server 因為程式已在記憶體裡照樣能開，一重啟就會壞。
**原因**：Claude 桌面版建的 worktree 會把 `frontend/node_modules` 做成 junction，指回主專案的 `frontend/node_modules`。git 刪 worktree 時把 junction 當一般資料夾往裡刪，刪的其實是主專案的檔案。
**修法**：`cmd /c rmdir <worktree>\frontend\node_modules`（不加 /s，只拆連結），再刪殘留資料夾；主專案 `npm ci` 照 lockfile 重裝。
**以後**：刪任何 `.claude/worktrees/*` 之前，先 `Get-ChildItem -Recurse -Force | ? Attributes -match ReparsePoint` 找出連結、逐一 `rmdir` 拆掉，才 `git worktree remove` 或刪資料夾。自己用 `git worktree add` 建的不會有 junction。

---

### 改 `backend/scripts/` 也會讓 dev 後端重載卡死（2026-11-09）

**現象**：重驗跑完後改了 `backend/scripts/linking_metrics.py`（只是一支唯讀腳本），dev 後端從此不回應，8000 port 堆了 135 條 CLOSE_WAIT，worker 進程的建立時間還是前一天——重載根本沒完成。
**原因**：`run_dev.py` 的 `reload=True` 監看整個 `backend/` 目錄，不只 `app/`。重載卡死是老問題（前端 SSE 長連線讓 graceful shutdown 永遠等不完）。
**修法**：砍整棵後端進程樹再開新的。這次後端是 bat 開的獨立視窗，`taskkill /PID <cmd 視窗 PID> /T /F` 後用 `~/.ainote/tools/start-backend.bat`（經 explorer 啟動，不綁會話）只重開後端。
**以後**：後端開著時要改 `backend/` 底下任何檔案（含 scripts、tests），改完就預期要重啟；長時間背景工作在跑時，改檔前先想清楚。

## 🔴 Config / 環境

### `~/.ainote/config.json` 是 bootstrap，不是次要設定

- API key、data_dir 存在這裡（不在專案 repo）
- 改 `config.py` 的 `_BOOTSTRAP_DIR` 會破壞舊使用者的設定
- 遷移 config 格式時要寫升級邏輯，不要假設新格式

### `data_dir` 可被使用者改

- 使用者可以在 UI 設定把資料夾搬到別處（例如 D:\）
- `get_paths()` 每次 call 都重新計算，不要快取
- 檔案路徑相關邏輯都用 `get_paths()["uploads_dir"]` 等輔助，不要自己拼

---

## 🟡 前端

### `frontend-legacy/` 不要動

- 舊版代碼，`.gitignore` 沒排除但也沒 track
- 讀了只會浪費 token
- 使用者可能哪天手動刪掉，不要在新代碼裡 import 它

---

## 📝 新增條目格式

```markdown
### 標題（現象的一句話總結）

- **現象**：具體觀察到什麼（錯誤訊息、行為）
- **根因**：為什麼會發生
- **做法**：怎麼做才對
- **參考**：commit hash / issue / doc URL（選）
- **禁忌**：什麼情況下千萬不要做（選）
```

條目按 `🔴 核心 / 🟡 邊緣` 分級。新條目加在對應分類**最上方**（新鮮的坑最容易踩第二次）。
