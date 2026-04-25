# lessons_learned.md — SeedNote 踩坑紀錄

> AI 的「免疫系統」。修過一次的坑、走過的彎路、絕對不要再踩的地雷。  
> 格式：**現象 → 根因 → 正確做法**。新條目加在對應分類最上方。

---

## 🔴 Model / API

### Anthropic 已下架 model ID → 404 `not_found_error`

- **現象**：以前預設的 `claude-3-5-haiku-20241022`、`claude-3-5-sonnet-20241022` 現在呼叫會回 404
- **根因**：Anthropic 定期下架舊 snapshot
- **做法**：
  - `config.py` 的 `_DEFAULT_*_MODEL` 改為現行 ID（目前 Haiku 4.5 / Sonnet 4.6）
  - 下架過的 ID 一律加進 `_LEGACY_MODEL_MARKERS`，讓 `_normalize_anthropic_model()` 自動把舊 config.json 裡的 legacy ID 替換掉
  - **絕對不要刪 legacy marker**，舊使用者的 config.json 還存著
- **參考**：<https://docs.anthropic.com/en/docs/about-claude/models>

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

## 🔴 Worker / 狀態機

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
