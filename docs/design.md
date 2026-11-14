# design.md — Distil 系統藍圖

> 目的：讓 Claude 在動程式碼前，先看得懂「資料怎麼流、worker 怎麼分工」。  
> 本檔聚焦**邏輯骨架**，具體閾值與成本旋鈕在 [`tuning.md`](tuning.md)。

---

## 1. 核心實體（Domain Model）

```
Note  ──N:M──>  TopicCluster  ──N:1──>  SuperCluster
  │                │                        │
  │                ├── DraftVersion         └── LearningPath
  │                        （當 score 過門檻時觸發）
  └── Connection (note ↔ note，經驗證的語義關係)
```

| 實體 | 意義 | 關鍵欄位 |
| --- | --- | --- |
| `Note` | 使用者餵進來的原始筆記 | `raw_content` / `processed_text` / `summary` / `embedding(Vector 1536)` / `status` |
| `TopicCluster` | 語義相近的 note 集合（最小單位） | `centroid` / `concept_score` / `status("growing" / ...)` |
| `SuperCluster` | 領域層級聚合（例如「區塊鏈」「機器學習」） | `centroid` / `cluster_count` / `concept_score 加總` |
| `LearningPath` | AI 排序後的閱讀順序 | `ordered_draft_ids` / `step_explanations` |
| `Connection` | 經驗證的 note 對 note 連結 | `strength` |
| `DraftVersion` | 從 cluster 生成的結構化草稿 | iterative，同一 cluster 多版本 |
| `TopicClusterNote` | 中介表，帶 membership weight | `membership: float` |

---

## 2. Note 狀態機

```
pending ──(analyzer worker)──> processing ──> linking_pending
                                    │              │
                                    │              └──(connector worker)──> ready
                                    │
                                    └─(failure)─> error
                                    └─(policy)──> junk   (太短/無意義，skip 後續)
                                                   │
                                                   └─(stage 2 近重複)─> duplicate  (併進另一篇，skip 連結/分群)
```

- `junk`：`processed_text` < 100 字、純 URL 貼文、OCR 失敗等。不進 cluster。
- `duplicate`：Stage 2 算完 embedding 後，最近鄰相似度 ≥ 0.95 且正規化後一篇包含另一篇
  （`services/dedup.py`）。短的標 `duplicate`、`duplicate_of` 指向留下那篇；新筆記較長時反過來
  把舊的降為重複。保留原文與 embedding，還原只要改回 status；刪掉留下那篇時被併入的會自動還原。
  所有只看 `status='ready'` 的查詢自然排除它；`find_similar_notes` 另有 status 過濾。
- `error`：LLM 呼叫失敗 / embedding 失敗。由 `queue_manager` 的 mock window event 定期掃回 `pending` 重試。
- **不要直接砍 row**：卡住的 note 用 status 復原，不要 `DELETE`。

---

## 3. Worker 架構

`backend/app/workers/queue_manager.py` 啟動時 spawn 四個 async worker，彼此透過 DB status 欄位交接：

| Worker | 檔案 | 吃什麼 | 吐什麼 |
| --- | --- | --- | --- |
| **Analysis** | `tasks/process_note.py` | `status = pending` | 抽 summary / 概念分數 / embedding，status → `linking_pending` |
| **Linking** | (connector in `process_note.py` / dedicated) | `status = linking_pending` | 建 Connection、把 note 丟進 cluster，status → `ready` |
| **Draft** | `tasks/generate_draft.py` | cluster.concept_score 過 threshold | 產生 `DraftVersion`，寫回 cluster |
| **SuperCluster** | `tasks/supercluster_name.py` + `services/ai/supercluster.py` | 新 / 變動的 cluster | 重算 centroid、併入或新建 SuperCluster |
| **Relink** | `queue_manager._relink_worker` + `tasks/process_note.process_relink` | `status = ready` 且 `linking_version` 落後 | 刪未驗證邊、召回 0.60 取 10 候選、Haiku 批次驗證，成功才蓋 `linking_version`；額度警戒讓路，重驗沒跑完 Leiden 維護先等 |

另有：

- `tasks/prerequisite_analysis.py` — 分析 draft 之間的先修關係（`DraftPrerequisite`）
- `tasks/learning_path.py` — 用先修關係產生閱讀路徑

### Circuit Breaker

`queue_manager` 觀察連續失敗率，達閾值時暫停對應 worker 一段時間（避免 API rate limit 黑洞）。恢復後自動拉起。詳見 [`tuning.md`](tuning.md#circuit-breaker)。

---

## 4. LLM 呼叫路徑

**統一入口**：`backend/app/services/ai/claude_code_client.py` 的 `run_once()`

```
worker / service
    └─> claude_code_client.run_once(prompt, model=...)
            ├─ token_tracker（計帳、扣額度）
            ├─ Claude Agent SDK CLI（不是 anthropic.Messages）
            └─ 失敗 → raise → worker 捕捉 → circuit breaker
```

不要繞過這層直接 `from anthropic import Anthropic`。

### 模型路由決策樹

```
是 analyzer / connector / chat？      → analyzer_model / connector_model / chat_model (Haiku 4.5)
是 draft？
    └── cluster.note_count < draft_small_cluster_threshold (10)？
              是 → draft_small_cluster_model (Haiku)
              否 → draft_model (Sonnet 4.6)
```

所有模型 ID **必經** `_normalize_anthropic_model()`，已下架的 legacy ID 會自動映射到現行預設。

---

## 5. Embedding 策略

- 模型：OpenAI `text-embedding-3-small`（1536 維）
- 寫入時機：analyzer worker 完成 `processed_text` 後立刻算 embedding。
- Centroid 重算時機：
  - cluster 有新 note 加入 / 移除時
  - supercluster 掃描時（整批 cluster centroid 做 cosine）
- 存儲：pgvector 欄位，`ivfflat` 索引。

### 5.1 關鍵字相似度：trigram 側表（2026-11-15）

連結器的關鍵字通道和 Ctrl+K 搜尋都要算「查詢字串和每則筆記 title／summary 的 trigram 相似度」。搬到 SQLite 之後 `similarity()` 是 Python UDF、沒有索引，每次查詢都把全表的文字重切一遍。現在改成預先把每則筆記的 trigram 存進側表，查詢時在 SQL 裡聚合。分數公式和 pg_trgm 一樣（共同 trigram 數 ÷ 聯集數），切 trigram 一律用 `vector_sqlite._trigrams()`，所以算出來的分數和舊 UDF 相同。

兩張表，模型在 `app/models/note_trigram.py`，由 `init_db` 的 `create_all` 建立：

| 表 | 欄位 | 用途 |
|---|---|---|
| `note_trigram_keys` | `key`（整數主鍵）、`note_id`、`src_hash`、`n_title`、`n_summary` | 把長字串的 `note_id` 換成小整數；記每個欄位的 trigram 個數（算分母用）；`src_hash` 是 title＋summary 的雜湊，用來判斷側表有沒有過期 |
| `note_trigrams` | `tri`、`key`、`field`（0＝title，1＝summary） | 一列代表某則筆記的某個欄位含有某個 trigram。`WITHOUT ROWID`，主鍵 `(tri, key, field)`，資料本身就照 trigram 排好 |

`note_trigrams` 另外有一個 `key` 的索引，只給「刪掉某則筆記的舊列」用，沒有它每次改筆記都要掃整張表。代價是側表大一倍：13,483 則筆記約 119 萬列、49 MB。

維護和查詢都在 `app/services/note_trigram_index.py`。側表靠三層保持最新，後面的替前面兜底：

1. **Note 的 ORM 事件**（`after_insert` / `after_update` / `after_delete`）。筆記走 ORM 寫入時，側表在同一個 transaction 裡跟著改，worker 和 API 的寫入點不用各自呼叫。`src_hash` 沒變就直接跳過，所以只改 status 的 flush 幾乎沒有成本。事件裡出錯只記 log，不會擋住筆記寫入。
2. **繞過 ORM 的批次刪除**。`api/v1/notes.py` 的單筆與批量刪除用 `sql_delete`，不會觸發事件，那兩處明確呼叫 `remove_note_trigrams`。以後新增任何用原生 SQL 刪筆記、或直接 `UPDATE notes SET title/summary` 的路徑，都要自己呼叫 `remove_note_trigrams` / `refresh_note_trigrams`。
3. **啟動同步**。`main.py` 的 lifespan 在背景跑 `sync_all_note_trigrams`：補上沒有 key 的筆記、重算 `src_hash` 對不上的、刪掉筆記已經不存在的。每 500 則一批。首次建表約 17 秒，之後每次啟動約 2 秒。

同步跑完之前 `is_ready()` 是 False，`find_notes_by_keyword` 和 `hybrid_search` 會退回舊的 UDF 算法，結果相同只是慢。所以 `similarity()` / `greatest()` 的註冊要留著，它同時是測試的標準答案（`tests/test_note_trigram_index.py` 逐筆比對新舊分數）。

查詢用 `SCORED_CTE`，有一個地方不能改：`q CROSS JOIN note_trigrams` 的 `CROSS JOIN`。SQLite 看到 `CROSS JOIN` 會固定 join 順序；寫成普通 `JOIN` 時規劃器會選全表掃 `note_trigrams`，規格階段在假資料上量到慢三百多倍（0.21 秒對 0.0006 秒）。

Ctrl+K 的做法是 trigram 分數走側表、子字串命中照舊走 `LIKE`，兩邊的結果在 Python 合併排序。改完之後 Ctrl+K 剩下的時間幾乎都花在對 `raw_content` 做 `LIKE`（11,276 則約 0.1 秒），想再快要從那裡下手。

真資料庫副本上的量測（13,483 則筆記）：連結器單次關鍵字查詢從 0.54 秒降到 0.0045 秒，Ctrl+K 從 0.32 秒降到 0.12 秒。

---

## 6. Draft 觸發條件

### 6.1 現役：Leiden 三層架構（2026-07-11）

```
Note → connections（圖的邊）→ Leiden 硬分割
  領域 domain（粗，~60）
    └ 子題 (domain_idx, subtopic_idx) 配對（細，~170，互斥）
        ├ 配對 ≥ DEFAULT_MIN_NOTES(8) → article（小文章）
        │    └ 配對 > MAX_NOTES_IN_PROMPT(72) → leiden_chunker 切主題塊，每塊一篇
        └ 配對層級接力：gap / contradiction / 跨領域 insight
  領域內子題文章 ≥ compilation_min_articles(3)
    → compilation 領域綜述（骨架合成，不餵全文）——「大文章」
```

- **去重**：note 集合覆蓋率（`Draft.meta.note_ids`，門檻 0.8），不吃 Leiden 重建
  的編號漂移；被新文覆蓋 ≥90% 的舊機生稿自動歸檔。marker（`leiden-{d}-sub-{s}`）
  只做顯示與無 meta 舊稿的 fallback。
- **選材**：配對筆記按質心距離排序；超上限走分層抽樣（分析類）或切塊（文章）。
- **過期**：compilation 的 meta 記來源文章 `(draft_id, updated_at)` 指紋，
  來源變了標 `is_stale`，使用者按鈕重生。
- 核心檔：`workers/tasks/leiden_draft.py`（配對掃描/生成/去重）、
  `services/ai/leiden_chunker.py`（切塊）、`workers/tasks/domain_synthesis.py`（綜述）。
- **維護（2026-11-08 連結層重做第 3 步後）**：`services/ai/leiden_maintain.run_maintenance`
  = `persist_rebuild`（暖啟動）→ 只命名沿用不到舊名的新社群。暖啟動：重建前讀上一版
  `leiden_assignments` 餵 `leidenalg` 的 `initial_membership`，舊筆記只在圖逼它搬時才搬、
  新筆記各起一個社群再被吸收；`_carry_over_names` 多數決繼承名字保留當保險（Leiden 輸出會重新編號）。
  邊權重 = strength + `leiden_tag_weight` × 標籤 Jaccard；resolution 讀 config
  （`leiden_coarse_resolution` / `leiden_fine_resolution`）。連結重驗（Relink worker）沒跑完時
  維護先等，不在半驗證的圖上重建。孤兒不再補純向量邊，交給 Relink 走有驗證的連結器。

### 6.2 舊質心路徑（落日中，`legacy_draft_auto_trigger=False`）

`cluster.concept_score` 是該 cluster 內所有 note concept 分數加權總和。觸發條件同時滿足：

1. `concept_score >= article_threshold`（預設 10）
2. `cluster.note_count >= min_cluster_notes_for_draft`（預設 2）
3. 距上次為此 cluster 產 draft 已超過 `draft_debounce_minutes`（預設 10 分鐘）

滿足後進 draft 佇列，由 Draft worker 處理。

---

## 7. API 層

`backend/app/api/v1/` 下每個主題一個 router：

- `notes.py` — CRUD + 上傳 + re-process
- `clusters.py` / `superclusters.py` / `graph.py` — 視覺化與導覽
- `drafts.py` — 草稿列表 / 版本 / 編輯 / 匯出
- `search.py` — 向量語義搜尋
- `chat.py` — 針對筆記庫的 RAG 對話
- `settings.py` — threshold / API key / data_dir 的 UI 端管理

全部走 async；SSE 推播在 `main.py` 掛載。

### 7.1 統一匯入層（5 入口 → `ingest_note`）

所有筆記入庫只走一條路：`backend/app/services/ingestion/ingest.py` 的 `ingest_note()`。五個入口全呼叫它，不各自寫入庫邏輯：

| 入口 | 檔案 | 說明 |
| --- | --- | --- |
| 批量檔案匯入 | `api/v1/import_notes.py` | ZIP / ENEX / JSON / CSV，逐檔一個 savepoint |
| 單筆速記 | `api/v1/capture.py` | Telegram / 擴充 / Shortcuts webhook |
| 手動建立 | `api/v1/notes.py` | UI 新增 |
| 檔案 / URL 上傳 | `api/v1/uploads.py` | 佔位 note，抽取在 `process_note` |
| Notion / Readwise 同步 | `workers/tasks/sync_*.py` | worker 定期拉 |

`ingest_note()` 負責：清洗（`clean_text`）、垃圾判定（`is_garbage`，選用）、content_hash 去重、標籤 / 附件、寫入 `status=pending`。回傳 `IngestOutcome(status=created|duplicate|skipped, content_hash, heavily_cleaned, ...)`。

- **去重契約**：`Note.content_hash`（`dedup_key` v2 取 sha256：NFKC、轉繁體、去標點空白、小寫；
  演算法版本記在 `PRAGMA user_version`，`init_db` 落後就分批重算全部）是主要去重鍵，擋「正規化後完全相同」；
  差幾個字的近重複由 Stage 2 的 `resolve_near_duplicate` 擋（見 §2 狀態機 `duplicate`）。`dedup_by_url` 只給同步來源用（URL 即身分）；手動 / 速記關掉它，因為同一網址可以帶不同段落。**同批去重集（`seen_hashes`）只在 savepoint 成功提交後由呼叫端 `add`**，不可在 `ingest_note` 內先加——回滾殘留會讓後續相同內容被誤判重複而遺失（見 [`lessons_learned.md`](lessons_learned.md#匯入--ingestion)）。
- **透明化契約**：parser 一律回 `ParseResult(notes, dropped: list[DropRecord])`，`DropRecord` 帶 `reason`（unsupported_ext / empty_content / parse_error / duplicate / nested_truncated / junk …）。`ImportResult.total_found` 是**使用者實際提交數**（`imported + 所有 dropped`），不是 parser 存活數；每個沒進來的檔都有具名理由回傳前端，不靜默消失。計數桶全部從 `by_reason` 導出，保證加總一致。
- **格式覆蓋**：`bulk_import.py` 支援 md / txt / html / pdf / docx / rtf / csv / 圖片(OCR) + 巢狀 ZIP 遞迴（`MAX_ZIP_DEPTH` + 解壓總量 budget 擋 zip bomb）。HTML / ENML 保留連結網址與表格結構。
- **同步游標**：Readwise 只在零錯誤時推進 `last_cursor`（否則暫時失敗的書會被永久跳過）；Notion 用 `last_edited_time` 浮水印增量同步，掃到浮水印就早停，尾端未掃完時不推進、誠實回報。

---

## 8. 前端（簡述）

詳細前端架構待寫（若需要可新建 `docs/frontend.md`）。目前重點：

- Next.js 14 App Router
- 狀態管理走 React Query v5（server state）
- 樣式全部 Tailwind，不寫額外 CSS 檔
- SSE 訂閱通知 → 更新 React Query cache
- `frontend-legacy/` 是舊版，不要動

### 8.1 編輯器儲存格式（硬約束）

兩個編輯器的儲存格式有約束，動之前先看清楚：

| 編輯器 | 元件 | 技術 | 存什麼 |
| --- | --- | --- | --- |
| 草稿 | `app/drafts/page.tsx` | TipTap + `tiptap-markdown` | **markdown** |
| 筆記 | `components/notes/NoteMarkdownEditor.tsx` | CodeMirror 6 | **純文字 markdown** |

- **草稿改存 markdown**（早期版本存 HTML）：`DraftVersion.content` 寫回 markdown，不是 `editor.getHTML()`。舊草稿仍是 HTML，`splitDraftContent` / `markdownToHtmlBody` 對兩種格式都相容，使用者下次存檔時才漸進轉成 markdown，不需一次性轉檔。唯讀檢視頁（gaps / contradictions / insights）走 `markdownToHtmlBody`，不受影響。
- 正文 `[n]` 來源註腳用 ProseMirror **decoration** 標記（`lib/footnoteRefs.ts`），不寫進文件——否則序列化會污染成 `[1](#source-ref-1)`。序列化時 `editorMarkdown()` 把 tiptap-markdown 跳脫的 `\[n\]` 還原成 `[n]`。
- **筆記永遠存純文字 markdown，不可改成富文本 HTML**：`Note.raw_content` 直接餵 analyzer / embedding，存 HTML 會讓 pipeline 吃到標籤。
- 自動儲存共用 `lib/useAutosave.ts`（debounce + 失焦 / unmount flush）。

---

## 9. 延伸閱讀

- [`tuning.md`](tuning.md) — 所有 threshold / 成本旋鈕
- [`lessons_learned.md`](lessons_learned.md) — 已知地雷
- [`../CLAUDE.md`](../CLAUDE.md) — 風格鐵律、工作守則
