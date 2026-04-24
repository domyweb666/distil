# tuning.md — SeedNote 閾值與成本旋鈕

> 所有在 `backend/app/config.py` 的 `Settings` 裡、可影響 AI 品質或成本的參數一覽。  
> 改這些之前請先讀過副作用說明。

---

## 1. Threshold 參數

| 參數 | 預設值 | 作用 | 調高 | 調低 |
| --- | --- | --- | --- | --- |
| `article_threshold` | `10` | cluster.concept_score 達此值觸發 draft | draft 更少更精緻、省 Sonnet | draft 更頻繁、可能在概念不成熟時就產草稿 |
| `min_cluster_notes_for_draft` | `2` | 單 cluster 最少要幾篇 note 才能 draft | 避免「一篇即成文」、要求多視角 | 允許單篇也 draft（debug 時可用） |
| `connection_similarity_threshold` | `0.65` | 候選 Connection 的向量相似度下限 | 候選變少 → Claude 驗證次數↓、省 API；可能漏連 | 候選變多 → API 燒得兇、誤連率↑ |
| `cluster_assignment_threshold` | `0.65` | note 被指派到既有 cluster 的 cosine 下限 | cluster 更純、note 容易孤立 | cluster 更雜、centroid 會漂移 |
| `supercluster_similarity_threshold` | `0.55`（clamp 0.30–0.95）| cluster centroid 併入既有 SuperCluster 的下限 | SuperCluster 更多、粒度更細 | SuperCluster 更少、領域更寬 |
| `max_connections_per_note` | `3` | 每篇 note 最多幾條 Connection | 每篇 Stage2 最多呼叫 N 次 Claude 驗證 | 驗證次數↓、圖會變稀疏 |
| `draft_small_cluster_threshold` | `10` | note 數 < 此值的 cluster，draft 改用 Haiku | Haiku 使用面擴大、更省錢、品質略降 | Sonnet 使用面擴大、更貴但品質更穩 |
| `draft_debounce_minutes` | `10` | 同 cluster 上次產 draft 後多久才允許再產 | 更少重複 draft、等更久才有新版 | 更頻繁、耗 API |

---

## 2. 成本旋鈕

### `skip_connector_llm_verification`（預設 `True`）

- `True`：Connection 只靠向量相似度建立，**不呼叫 Claude 逐對驗證**
  - ✅ 省錢（省一輪 Haiku）
  - ⚠️ 誤連風險高，可能連到「向量近但語義無關」的對
- `False`：每對候選 Connection 都讓 Haiku 判斷是否確有語義關係
  - ✅ 連結品質高
  - ⚠️ 每新 note 最多燒 `max_connections_per_note` 次 Haiku

**預設 True 的理由**：訂閱週限額稀缺，多數使用者不希望每新一篇都燒驗證。改動預設值前請先討論。

### `draft_max_chars_per_note`（預設 `2500`，clamp 500–20000）

Draft prompt 內每篇 note 的正文上限（字元）。例如 72 篇長文進 draft，若不截，單次 token 會爆。

- 調高 → draft 上下文更完整，token 成本線性上升
- 調低 → 省 token，但 Claude 可能漏掉細節

---

## 3. Analyzer 輸入截斷

**寫死在 `backend/app/services/ai/analyzer.py`**，非 config。

- 目前：`processed_text` 傳給 analyzer 前截到 **3000 字元**（commit `42dcf84`）
- 歷史：曾是 4000，concept_score 被稀釋，降到 3000 後改善

🔴 **不要放寬回 4000**，這是實驗驗證過的值。

---

## 4. Short-note 跳過規則

**寫死**，非 config。

- `processed_text` 長度 < 100 字 → 跳過 Claude analyzer，走規則式給低分
- 目的：避免為「今天天氣真好」這種 note 也燒一次 API

🔴 **不要拿掉這條**。

---

## 5. Model 設定

| config key | 預設 | 用途 |
| --- | --- | --- |
| `analyzer_model` | `claude-haiku-4-5-20251001` | Stage 1 抽 concept / summary |
| `connector_model` | `claude-haiku-4-5-20251001` | Connection 驗證（若啟用） |
| `draft_model` | `claude-sonnet-4-6` | 大 cluster 的 draft 生成 |
| `draft_small_cluster_model` | `claude-haiku-4-5-20251001` | 小 cluster 的 draft |
| `chat_model` | `claude-haiku-4-5-20251001` | `/chat` 介面 |

所有模型字串都經過 `_normalize_anthropic_model()`。若使用者 config.json 仍寫著已下架的 legacy ID（如 `claude-3-5-haiku-20241022`），會自動映射到現行預設。Legacy ID 清單在 `config.py` 的 `_LEGACY_MODEL_MARKERS`，未來下架新 ID 時請往這裡加。

---

## 6. Circuit Breaker

由 `queue_manager.py` 實作。具體閾值在程式碼中（非使用者可調 config）。

- 觀察對象：每個 worker 的連續失敗數、rate-limit 錯誤頻率
- 觸發後：該 worker 暫停 N 秒，其他 worker 繼續跑
- 恢復：backoff 過後自動拉起，若仍失敗再次斷路

改動 breaker 邏輯時請一併更新本節。

---

## 7. 調參建議流程

1. 先在**本機**改，跑一輪完整 pipeline（塞 20 篇測試 note）
2. 觀察：Claude API 用量、cluster 純度、draft 是否過早觸發
3. 記錄在 [`lessons_learned.md`](lessons_learned.md) 或本檔
4. 若是改預設值 → 同步更新 `config.py` 裡的字串 + 本檔的「預設」欄

---

## 8. 未涵蓋

- OpenAI embedding cost（目前沒有旋鈕，全量算）
- 前端的 polling interval / SSE retry（見 `frontend/` 代碼，暫無中央控制）
- Alembic migration 策略（見 `backend/alembic.ini`）
