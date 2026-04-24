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
