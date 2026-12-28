# tuning.md — Distil 閾值與成本旋鈕

> 所有在 `backend/app/config.py` 的 `Settings` 裡、可影響 AI 品質或成本的參數一覽。  
> 改這些之前請先讀過副作用說明。  
> 相似度與距離門檻依語意引擎分兩套。§1、§1.1 表裡列的是 OpenAI 的值，本機引擎的 key 與值看 §1.3。

---

## 1. Threshold 參數

| 參數 | 預設值 | 作用 | 調高 | 調低 |
| --- | --- | --- | --- | --- |
| `article_threshold` | `10` | cluster.concept_score 達此值觸發 draft | draft 更少更精緻、省 Sonnet | draft 更頻繁、可能在概念不成熟時就產草稿 |
| `min_cluster_notes_for_draft` | `2` | 單 cluster 最少要幾篇 note 才能 draft | 避免「一篇即成文」、要求多視角 | 允許單篇也 draft（debug 時可用） |
| `analysis_min_notes` | `12` | 缺漏/矛盾分析的 note 下限（比文章高，見 §1.2） | 分析更少更有料 | 更容易硬湊出稀薄的缺漏/矛盾 |
| `connection_similarity_threshold` | `0.60`（2026-11-08 從 0.65 降） | 連結候選召回的向量相似度下限；誤連把關交給 LLM 驗證，門檻只管召回 | 候選變少、驗證器沒東西判（0.72 時三成一筆記零驗證邊） | 候選變多、每次驗證多幾百 token |
| `cluster_assignment_threshold` | `0.65` | note 被指派到既有 cluster 的 cosine 下限 | cluster 更純、note 容易孤立 | cluster 更雜、centroid 會漂移 |
| `supercluster_similarity_threshold` | `0.55`（clamp 0.30–0.95）| cluster centroid 併入既有 SuperCluster 的下限 | SuperCluster 更多、粒度更細 | SuperCluster 更少、領域更寬 |
| `max_connections_per_note` | `10`（2026-11-08 從 3 升） | 每篇送驗的候選數；驗證是一篇一次批次呼叫，候選多只多輸入 token、不多呼叫 | 邊更多、prompt 更長 | 圖變稀疏 |
| `draft_small_cluster_threshold` | `10` | note 數 < 此值的 cluster，draft 改用 Haiku | Haiku 使用面擴大、更省錢、品質略降 | Sonnet 使用面擴大、更貴但品質更穩 |
| `draft_debounce_minutes` | `10` | 同 cluster 上次產 draft 後多久才允許再產 | 更少重複 draft、等更久才有新版 | 更頻繁、耗 API |

### 1.2 缺漏/矛盾的「硬生」防呆（2026-07-07 新增）

背景：gap / contradiction 是 article 生成成功後**無條件接力**（Leiden 的 `_chain_analyses` / `backfill_analyses_for_pair`、舊路徑 `_generate_from_cluster`），而 `GAP` prompt 原本命令「請分析缺漏」、`CONTRADICTION` 命令「請找出矛盾」，沒有煞車 → 就算那 8 篇筆記同質、根本沒缺漏/矛盾，也會硬擠一篇出來。

兩道修正：

1. **門檻**：`analysis_min_notes`（預設 `12`，config.json 可覆寫，**未上設定頁 UI**）。缺漏/矛盾要比文章門檻（Leiden `DEFAULT_MIN_NOTES=8`）更多筆記才生，不足直接跳過。三處 gate：`leiden_draft.py` 的 `_chain_analyses`、`backfill_analyses_for_pair`，`generate_draft.py` 的 `_generate_from_cluster`。**article / insight 不受此限**（insight 另有 peer 條件與自身煞車）。
2. **prompt 煞車句**：`GAP` 補了「找不到有意義的缺漏就老實說、不要硬湊」（原本一句都沒有）；`CONTRADICTION` 強化既有的誠實句（寧可短也不要湊組數）。改完要重啟 backend（prompt 是模組載入時組好的字串）。

判斷用的是進 prompt 的筆記數（`len(notes_for_ai)`，上限 `MAX_NOTES_IN_PROMPT=72`）；因 12 < 72，等同於配對真實筆記數 ≥ 12。

### 1.3 兩套相似度門檻：OpenAI 與本機 gte（2026-12-29 新增）

語意引擎二選一（`embedding_provider`：`openai` / `local`，架構見 [`design.md`](design.md) §5）。兩個模型的分數刻度不同：隨機抽兩則筆記，相似度中位數 OpenAI 是 0.343，gte 是 0.630。把 OpenAI 的 0.60 拿給 gte 用，超過一半的隨機配對都會過關。所以兩套值分開存，本機用原 key 加 `_local`，由 `config.py` 的 `_vector_setting()` 依目前引擎挑。

| key（OpenAI） | OpenAI 預設 | key（本機） | 本機預設 | clamp | 用在哪 |
| --- | --- | --- | --- | --- | --- |
| `connection_similarity_threshold` | `0.60` | `connection_similarity_threshold_local` | `0.74`；`skip_connector_llm_verification=True` 時 `0.77` | 0.0–1.0 | 連結候選召回（`connector.py`） |
| `cluster_assignment_threshold` | `0.65` | `cluster_assignment_threshold_local` | `0.80` | 0.0–1.0 | 筆記歸入舊質心叢集（`threshold.py`） |
| `supercluster_similarity_threshold` | `0.55` | `supercluster_similarity_threshold_local` | `0.74` | 0.30–0.95 | 叢集併入 SuperCluster（`supercluster.py`） |
| `dedup_similarity_floor` | `0.95` | `dedup_similarity_floor_local` | `0.93` | 0.80–1.0 | Stage 2 近重複判定（`dedup.py`） |
| `retrieval_similarity_threshold` | `0.40` | `retrieval_similarity_threshold_local` | `0.55` | 0.0–1.0 | 問問找筆記（`chat_rag.py`） |
| `topic_retrieval_threshold` | `0.35` | `topic_retrieval_threshold_local` | `0.55` | 0.0–1.0 | 主題寫作找筆記（`topic_writer.py`） |
| `related_draft_max_distance` | `0.50` | `related_draft_max_distance_local` | `0.28` | 0.0–1.0 | 相關草稿的叢集距離上限（`api/v1/drafts.py`） |
| `cross_domain_distance_min` | `0.30` | `cross_domain_distance_min_local` | `0.175` | 0.0–0.95 | 跨領域 peer 距離下限（`leiden_draft.py`、`generate_draft.py`） |
| `cross_domain_distance_max` | `0.55` | `cross_domain_distance_max_local` | `0.31` | 0.05–1.0 | 跨領域 peer 距離上限（同上） |
| `cross_domain_distance_relaxed` | `0.60` | `cross_domain_distance_relaxed_local` | `0.34` | 0.0–1.0 | 找不到 peer 時放寬到的上限，實際取它與 `distance_max` 較大者（同上） |

`*_distance_*` 是 cosine 距離（1 − 相似度），數字愈小愈像，調整方向跟相似度相反。

改的時候注意：

- 不要把一邊的值抄到另一邊。先用 `GET /api/v1/embedding` 的 `provider` 確認目前引擎，再改對應的 key。用本機引擎時改沒有 `_local` 的 key 不會有任何效果。
- 換引擎不用動門檻，程式會自動改讀另一套。
- 本機的值來自 [`local_embedding_evaluation_2026-12-28.md`](local_embedding_evaluation_2026-12-28.md)，多數是找「讓同樣比例的隨機配對過關」的分數。連結、近重複、檢索三類另外依實測調過，理由在報告的「門檻要怎麼改」。
- 只在一個筆記庫上量過。叢集與領域兩個值是用筆記配對推算的，沒有拿中心向量實跑；檢索的 0.55 也還沒用真實問句驗過。（待確認）
- 連結的 `strength` 一律存 OpenAI 刻度：本機分數先經 `connector.to_common_scale()` 換算，關鍵字分數和 Leiden 邊權重才接得上。改 `_LOCAL_SCALE` 會影響之後新建的邊。

本機引擎另有幾個寫死的常數（`local_embedder.py`）：

| 常數 | 值 | 作用 |
| --- | --- | --- |
| `MAX_TOKENS` | `1024` | 單則輸入上限。從 2048 降下來，記憶體峰值約少三成；評估用的庫只有約 4% 的筆記更長 |
| `IDLE_UNLOAD_SECONDS` | `300` | 閒置多久卸載模型，載入後約占 0.6 GB |
| `intra_op_num_threads` | CPU 執行緒數的一半，1～4 | 推論執行緒數，留資源給使用者 |

兩個引擎送出前都先截到 5,000 字元（`embedder.MAX_CHARS`）。

### 1.1 跨領域抽象連結（Insight 跨叢集版）

Insight 從舊版「單叢集內部的底層共鳴」改為「seed 叢集 + K 個不同 SuperCluster 的 peer 叢集」的跨領域分析。peer 挑選由向量距離 + SuperCluster 邊界決定，配對不理想時有自動降級路徑。

| 參數 | 預設值 | 作用 | 調高 | 調低 |
| --- | --- | --- | --- | --- |
| `cross_domain_distance_min` | `0.30` | peer 與 seed centroid 的 cosine 距離下限（clamp 0.0–0.95） | 排除越多「同主題重複」的候選 | 放進越多近親領域，但內容可能跟 article 重疊 |
| `cross_domain_distance_max` | `0.55` | peer 與 seed centroid 的 cosine 距離上限（clamp 0.05–1.0） | 放進越遠的領域，偶有神對應但也可能配不上 | peer 更同溫層，跨領域張力下降 |
| `cross_domain_peer_k` | `3` | 每個 seed 挑幾個 peer（不含 seed）（clamp 1–10） | 跨越更多領域、token 成本↑ | 分析更聚焦、成本↓ |
| `cross_domain_seed_notes_cap` | `8` | seed 叢集抽多少篇代表筆記（clamp 1–40） | seed 觀點更完整、token↑ | 更精簡 |
| `cross_domain_peer_notes_cap` | `4` | 每個 peer 抽多少篇代表筆記（clamp 1–20） | peer 視角更豐富、token↑ | 精簡，避免 peer 內容覆蓋 seed |

**降級路徑**（在 `generate_cross_domain_insight` 裡硬編碼，非旋鈕）：

1. 嚴格跨 SuperCluster + 要求 peer 有 article draft → 沒結果就
2. 放掉 SuperCluster 限制、`distance_max` 放寬到 max(設定值, `cross_domain_distance_relaxed`)（OpenAI 0.60、本機 0.34）、k 降 1 → 沒結果就
3. 再放掉「要求 article draft」→ 還是沒就 log `no_cross_domain_peer` 跳過

**必要前提**：seed 叢集必須有 centroid。若 `seed.supercluster_id IS NULL`，第一輪強制跨 SC 會 0 結果，直接走降級。若整個資料庫 SuperCluster 化比例低，建議先把 supercluster 流程跑飽（見 `backend/app/workers/tasks/supercluster_name.py`），否則跨領域保證變弱。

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

### `draft_total_chars_budget`（預設 `60000`，clamp 0–300000，2026-07-03 新增）

Draft prompt 的筆記正文**總預算**（字元）。`篇數 × draft_max_chars_per_note` 超出預算時，
按篇數攤薄每篇上限（下限 500 字）；小叢集（總量在預算內）完全不受影響。

- 背景：72 篇 × 2500 字最壞 18 萬字，會撞 context 上限直接生成失敗，也是全系統最大單筆成本
- 例：72 篇 × 2500 → 攤薄成每篇 833 字（60000 ÷ 72）；20 篇 × 2500 = 50000 ≤ 預算 → 維持 2500
- `0` = 不設限（回到舊行為，不建議）
- 適用 article / gap / contradiction / insight / cross-domain 全部草稿類 prompt
- 排序保證：進 prompt 的筆記本來就按 membership 降冪，攤薄砍的是每篇長度、不是篇數，注腳編號不受影響

### 生成單位與去重（2026-07-11 三層架構改版）

草稿生成單位仍是 Leiden (領域, 子題) 配對，但三件事改了：

1. **去重判準 = note 集合覆蓋，不再是 marker 字串**。每篇 Leiden 草稿的
   `Draft.meta.note_ids` 記它實際用掉的筆記。文章的判準是「配對**未覆蓋筆記數
   ≥ DEFAULT_MIN_NOTES(8)** 才 pending」，且生成時**只把未覆蓋的筆記**切塊成文
   ——已入文的筆記不會再進任何文章 prompt（從源頭杜絕重複），中斷重跑時未覆蓋的
   就是缺的塊、天然只補缺；配對微幅成長（新增 <8 則）不重生，成長夠一塊就補一篇
   增量文章。分析類（gap/contradiction/insight）用比例判準 `COVERAGE_DONE_RATIO`
   （0.8）：配對成長 >25% 會重分析，舊分析被新分析覆蓋 ≥90%（`SUPERSEDE_RATIO`）
   自動歸檔讓位（文章同理）。Leiden 重建後編號整批漂移也不會重複生成或誤判已生成；
   marker 只對「沒有 meta 的舊草稿」當 fallback（2026-07-11 用 `scripts/backfill_draft_meta.py` 回填過；腳本 11/09 已刪，要再用從 git 歷史拿）。
   歸檔稿不進草稿清單（`list_drafts` 預設排除 archived）。
2. **筆記選取有代表性**：`_fetch_pair_notes` 按「與配對質心的 cosine 距離」排序，
   超過上限時 `_stratified_sample` 均勻抽樣（核心＋邊緣都覆蓋），不再任取前 72。
3. **巨無霸配對切塊**：配對 > `MAX_NOTES_IN_PROMPT`（72）時先在 connections 子圖
   跑 Leiden 切成 ≤72 的主題塊（`services/ai/leiden_chunker.py`，決定性），每塊各生
   一篇文章（marker 相同、meta 記 part/parts_total）。中斷重跑只補「覆蓋率不足」的塊。
   分析類（gap/contradiction/insight）仍是配對層級，吃分層抽樣素材，
   meta 的 `covers_note_ids` 記整配對全集。

### `compilation_min_articles`（預設 `3`，clamp 2–10，2026-07-11 新增）

領域綜述（`draft_type=compilation`）門檻：同一 Leiden 領域底下至少幾篇子題文章
才值得往上合成一篇領域級長文。合成素材是各篇的**骨架**（標題＋lead＋小標大綱，
`domain_synthesis.extract_skeleton`），不餵全文——長而不注水，也不會跟子題文章重複。
過期偵測：meta 記來源文章 `(draft_id, updated_at)` 指紋，來源變了前端顯示
「來源已更新」徽章，按「生成領域綜述」重生（舊綜述自動歸檔）。來源沒變重按不燒 token。
入口：草稿頁「生成領域綜述」按鈕（自動挑文章最多且缺綜述/過期的領域）、
`POST /api/v1/drafts/generate-compilation {domain_idx?}`、`GET /api/v1/drafts/compilations/status`。

### `legacy_draft_auto_trigger`（預設 `True`，2026-07-02 新增）

舊質心路徑的草稿自動觸發開關（Stage 3 draft worker 每分鐘巡邏 concept_score ≥ article_threshold 的叢集）。

- `True`：維持舊行為，達標叢集自動生草稿
- `False`：巡邏停用，草稿改走 Leiden 路徑手動控量（`scripts/leiden_draft_trigger.py`）。
  前端「立即生成」的手動 API 不受影響，隨時可改回 `True`，60 秒內生效免重啟。

**使用者現況（2026-07-02 定案）**：設 `False`。Leiden 分群品質優於舊質心路徑，
雙軌並跑會對同批筆記重複生草稿、雙倍 token，故舊路徑落日。

### `processing_paused`（預設 `False`）

總開關：`True` 時暫停全部背景 worker（分析/連結/草稿/領域指派），API 照常。
臨時止血 token 用。放在 `~/.ainote/config.json`（不在 backend/config.json），10 秒內生效。
UI 對應：sidebar 系統狀態燈會顯示黃燈，「恢復處理」按鈕打 `POST /api/v1/system/resume` 一鍵解除。

### `auto_cluster_maintenance`（預設 `True`，2026-07-04 新增）

Supercluster worker（30 分鐘一輪）每輪先自動命名一批未命名叢集（≥2 篇、概念分高者優先），
再做領域指派。取代 /clusters 頁「AI 命名」按鈕的日常角色（按鈕保留當救援）。

- `True`：新叢集不需手動介入即可進領域（`auto_assign_unassigned` 只吃已命名叢集，這是領域品質硬約束）
- `False`：回到純手動命名
- 命名一次 = 一次小型 Claude 呼叫（5 篇摘要 × 100 字），熔斷開啟或 `processing_paused` 時自動中斷

### `auto_name_batch_per_cycle`（預設 `20`，clamp 1–100，2026-07-04 新增）

自動命名每輪上限。調高 → 未命名庫存消化更快、單輪 Claude 呼叫更多；調低 → 更省但消化慢。
以預設 20/30min 計，上限約 960 次/天（庫存清完就歸零）。

---

### 自動生成排程：三型並行、各自就緒就跑（2026-07-17 拆掉全域閘門）

`run_auto_generation` 每輪配額＝`draft_article_batch` 篇文章＋`draft_analysis_batch` 篇分析
＋1 篇領域綜述，三型同輪混跑、共用 `draft_generation_concurrency` 並發上限：

- 文章：素材未被覆蓋的成熟配對
- 分析（缺漏/矛盾/連結）：**自己**已有文章的配對就補，不等其他配對追平
- 領域綜述：**自己**完工（文章齊＋真實 gap/contradiction 齊）的領域就合；
  還在長的領域進 `pick_next_domain(exclude=...)` 排除名單，避免早合馬上過期重燒。
  排除判定刻意不看 insight（無跨領域 peer 的配對永遠生不出 insight，看了會永久卡住）

舊版是全域三階段（分析要等 221 個配對的文章「全部」追平才開始），
資源配比想調就動兩個 batch 旋鈕。smoke test 在 `tests/test_auto_generation_interleave.py`。

### extended thinking 是隱形的額度與時間黑洞（2026-11-08 實測）

Claude Code CLI 對每次 `run_once` 預設開 extended thinking。一次「判 10 對筆記有沒有關聯」的小任務：

| | 耗時 | output tokens（含 thinking） |
| --- | --- | --- |
| CLI 預設（thinking 開） | 70 秒 | 8,654 |
| `max_thinking_tokens=0` | 3.9 秒 | 207 |

判斷結果看不出差別。`run_once` 現在接 `max_thinking_tokens`，連結驗證傳 0。寫文章的草稿生成留預設。

2026-11-09 analyzer 與 Leiden 命名也量過、也關了（同樣樣本開／關各跑一次）：

| 呼叫 | 模型 | thinking 開 | `max_thinking_tokens=0` |
| --- | --- | --- | --- |
| 命名（`leiden_name._name_one`） | Haiku | 9～22 秒、588～1,984 token | 2～3 秒、10～18 token |
| 撞名重命名（`_rename_group`） | Sonnet | 33～71 秒、2,035～4,670 token | 5～6 秒、57～63 token |
| 筆記分析（`analyzer.analyze_note`） | Haiku | 17～40 秒、1,680～4,186 token | 4～5 秒、198～236 token |

品質：分析的標題、標籤、摘要相當，`concept_count` 少一兩個（只餵舊質心路徑）。撞名重命名名字一樣好、甚至更具體。
命名關掉後 5 個樣本有 1 個只描述了一兩則筆記、1 個名字後面多了換行＋零寬字元；提示詞加「概括多數筆記共同的主題」、
回覆一律過 `_clean_name`（取第一行、去零寬字元與引號、轉 zh-tw）後，同樣樣本各跑兩次都正常。
順帶：名字原本用 zhconv `zh-hant`，會寫成「社羣」「峯終定律」，改 `zh-tw`；既有 13 個名字已就地修正
（舊名備份 `~/.ainote/data/leiden-names-zhtw.bak-*.json`）。

### 連結重驗（relink worker，2026-11-08 新增）

| 旋鈕 | 預設 | 說明 |
| --- | --- | --- |
| `relink_enabled` | `true` | 重驗 worker 開關。`connector.LINKING_VERSION` 升版後，`linking_version` 落後的 ready 筆記由它低優先逐篇重跑連結器（reverify：先刪該篇未驗證的邊，驗證過的留著）。只想停它、不停其他背景處理就設 false，30 秒內生效 |
| `relink_concurrency` | `1`（1～3） | worker 路數，啟動時讀一次。每多一路多一個 claude.exe 跟互動搶額度 |
| `LINKING_VERSION` | `2`（常數，`services/ai/connector.py`） | 連結規則版本。改了召回或驗證規則就 +1，全庫自己慢慢重驗；不要為了「重跑一次」去改它，用 `scripts/relink_kickoff.py --reset` |

讓路：`draft_pause_on_usage_warning` 同一套判準（警戒且 utilization ≥ 0.8 就停）、`processing_paused` 一樣停；撞額度上限照草稿冷卻。單則連續失敗 3 次蓋戳跳過，心跳 `last_error` 看得到。重驗沒跑完時 Leiden 維護（啟動與週期）都先等，免得半驗證的圖切出過渡態地圖。

### Leiden 分群參數（2026-11-08 連結層重做第 3 步）

| 旋鈕 | 預設 | 說明 |
| --- | --- | --- |
| `leiden_coarse_resolution` | `1.0` | 領域層 resolution，值小領域少而大。只在圖大改後用 `scripts/leiden_resolution_scan.py` 重掃一次再定，平常別動：每動一次就是一次全庫重切 |
| `leiden_fine_resolution` | `2.0` | 子題層 resolution，值大子題多而小。目標是成熟 (領域, 子題) 配對的中位數落在 20～40 則、住在 ≥72 則巨型配對的筆記明顯低於審查基準 83%。2.0 是 7 千條邊時挑的。**多米的庫 2026-11-09 重掃後設 20**（圖 6.4 萬條驗證邊；住巨型 85%→37%、成熟中位 27 則），程式預設仍是 2.0，小庫邊少用 2.0 才不會切太碎 |
| `leiden_tag_weight` | `1.0` | 邊權重 = 連結 strength + 係數 × 兩篇標籤的 Jaccard（標籤先用 `dedup_key` 正規化成繁體、去標點）。審查實驗顯示只小賺穩定度，設 0 關閉 |

暖啟動不是旋鈕、是預設行為：`persist_rebuild` 重建前讀上一版 `leiden_assignments` 當 Leiden 的起點（`initial_membership`），舊筆記只在圖真的逼它搬時才搬，新筆記各自起一個社群再被鄰居吸收。報告會印「上一版 N 則、領域 ARI、搬家 %」。要看冷啟動對照就跑 `scripts/leiden_rebuild_shadow.py --cold`（唯讀）。

重掃與驗收怎麼跑（都唯讀）：`leiden_resolution_scan.py` 掃一排 resolution 印領域層與配對層的表；`linking_metrics.py` 一次算完審查報告「做完怎麼驗」的六項並抽 30 條 0.60～0.70 帶的新邊給人眼看（`--out` 寫 markdown）。選定值寫 config 後跑 `scripts/leiden_maintain.py` 才真的重建。

### 近重複合併門檻（2026-11-08 新增，常數在 `services/dedup.py`）

| 常數 | 值 | 作用 |
| --- | --- | --- |
| `SIM_FLOOR` | `0.95` | 最近鄰 cosine 下限，OpenAI 刻度。Stage 2 實際讀 `dedup_similarity_floor`，本機引擎是 `0.93`（§1.3）；這個常數只剩離線腳本當預設。實測 ≥ 0.95 的配對八成是機械性重複（截斷、簡繁、標點），再低會開始碰到同一段的改寫版 |
| `LEN_RATIO_FLOOR` | `0.5` | 短的至少要有長的一半長，防「一句話被包含在長文裡」誤判 |
| `NEAREST_K` | `5` | Stage 2 檢查最近的幾個鄰居（最近那個可能是改寫版，再看下一個） |

後兩個刻意不進 config：改了會讓同一庫前後判準不一致。相似度下限因為要分引擎，2026-12-29 起可由 config 覆寫，但同樣的理由，平常別動。真的要動，改完重跑 `scripts/dedup_near_duplicates.py`，並用 `--sim` 帶入同一個值：腳本預設固定 0.95，用本機引擎的庫要自己寫 `--sim 0.93`。

## 2.6 生成「開了卻不出文章」排查（2026-07-07 現場定案）

症狀：自動生成開著、狀態顯示 running，但 done 長時間不動、無文章冒出。真因是**多重疊加**，排查 SOP 與旋鈕：

**排查順序**（照 [`lessons_learned`](lessons_learned.md) / 記憶的 SOP）：
1. **先數 python 後端進程**——`run_dev.py` 可能有兩個（舊的沒殺乾淨，用舊 code 在背景 worker 狂 spawn claude.exe 互搶）。只留佔 8000 的那個，其餘整棵 `taskkill /T`（用 `Stop-Process` 亦可，別誤殺 explorer 底下那棵互動 Claude Code）。
2. **看單一 `run_once` 會不會過**——`.venv/Scripts/python -X utf8 -c "...run_once('只回:ok', model=settings.draft_model)"`。秒回＝認證/CLI/model 都好，問題在並發或草稿大小。
3. **量真草稿耗時**——直接 `generate_draft_for_leiden_subtopic(d,s,dry_run=False,chain=False)`。

**關鍵旋鈕**：

| 旋鈕 | 建議 | 說明 |
| --- | --- | --- |
| `draft_generation_concurrency` | `3` | 併發不是卡死的原因（一度誤判）。真兇是殭屍後端 + 沒逾時。乾淨狀態下實測 3 併發順順生、零卡死。只有在你同時**大量互動使用 Claude Code**、機器已很忙時，才考慮降到 1-2 讓路。 |
| `claude_call_timeout_seconds` | `1800`（=30 分） | 單次 Claude 呼叫逾時＝**防凍住的保險絲**（`run_once` 用 `anyio.move_on_after`，非 `asyncio.wait_for`——後者包 anyio SDK 會 deadlock，見 [[lesson_waitfor_anyio_deadlock]]）。分辨「慢」vs「卡死」：只砍真的當掉的進程、不碰慢慢寫的長文。**必須 ≥ 最長草稿的耗時**，否則會在長文快完成時砍掉它。0=不設限（不建議，一個卡死就凍住整批＝踩過 5 次的坑）。 |

**篇幅：自動 vs 固定（`draft_auto_length`，使用者現選「自動」）**

| 模式 | `draft_auto_length` | 行為 |
| --- | --- | --- |
| **自動（推薦，現用）** | `True` | 篇幅依筆記數在 `[word_target_min, word_target_max]` 帶內線性插值（`_length_hints` 的 auto 分支，MIN_NOTES 8 ~ MAX_NOTES 72）。素材多→靠上限、素材少→靠下限，永遠維持健康的蒸餾比例，自動避開「筆記少硬拉長=灌水」與「筆記多寫太短=浪費」。|
| **固定** | `False` | 不管筆記數，一律照 min/max 固定範圍。|

現用帶 `3000/8000`（config.json），實測配比：8 篇→3000、30 篇→~5000、72 篇→8000 字。想更長就把 `draft_word_target_max` 拉高（但受 `max_out` 32000 token ≈ 2 萬多字硬頂 + 素材撐不起就灌水）。

**其他相關旋鈕**：`MAX_NOTES_IN_PROMPT`（`llm_prompts.py` 常數，現 72）＝素材上限，決定最長草稿的天花板；`claude_call_timeout_seconds` 要 ≥ 最長草稿（72 篇→8000 字→約 5-8 分鐘）的耗時，現 1800s 綽綽有餘。`analysis_min_notes`(12) 與自動/固定皆相容。

**注**：背景批量生成與使用者互動用的 Claude Code 共用同一個 Max/Pro 訂閱，同時跑多個 claude.exe 會互相拖慢。機器閒時（沒在互動用 Claude）生成最快。

**額度防護旋鈕（2026-07-11 新增，起因：額度耗盡三天零產出）**：

| 旋鈕 | 預設 | 說明 |
| --- | --- | --- |
| `draft_pause_on_usage_warning` | `true` | CLI 回報額度警戒時自動生成整輪讓路，把剩餘額度留給互動工作。讓路條件：`rejected`（真撞牆），或 `allowed_warning` 且 `utilization ≥ 0.8`；兩者都要求加購額度不是 allowed。utilization 門檻是 2026-07-11 加的——CLI 在七日額度只用 29% 時也發過 allowed_warning，只信 status 字串會平白停到下週重置。警戒判斷靠最近一次 RateLimitEvent 快照（`get_rate_limit_snapshot`），重置時間過了自動解除。設 `false` 恢復「燒到撞牆為止」。 |
| `_USAGE_WARNING_UTILIZATION` | `0.8`（常數，`queue_manager.py`） | allowed_warning 要同時達到的 utilization 門檻才讓路。調低更早讓路（保守省額度）、調高更晚讓路（多生成）。 |
| `_USAGE_LIMIT_COOLDOWN` | `1800`（常數） | 撞額度上限後的冷卻秒數（快照沒有 resets_at 時用）。有 resets_at 改精準冷卻：睡到重置時間，上限 1h 再確認一次。 |

額度撞牆的症狀與排查 SOP 見 `docs/lessons_learned.md`「訂閱額度耗盡」條目。

---

## 2.5 混合召回（向量 + pg_trgm 關鍵字）

借鑑 CodeGraph：向量召回擅長語意相近，但會把專有名詞／書名／人名平滑掉；pg_trgm（字元三連）字面召回補這塊。連結器候選改為「兩通道 RRF 融合」，搜尋框（`GET /api/v1/search`）改為 trigram 排序 + 精確子字串加權。**純資料庫查詢，零額外 API 成本。**

中文無空格，`tsvector` 斷詞不可靠，故選 trigram 而非全文索引。PG 時代靠 `pg_trgm` 的 GIN 索引；搬到 SQLite 後改用 trigram 側表（2026-11-15，見 `docs/design.md` §5.1），分數公式與門檻的意義都沒變。

| 旋鈕 | 預設 | 作用 | 調高 | 調低 |
| --- | --- | --- | --- | --- |
| `connector_hybrid_keyword` | `True` | 連結器是否加關鍵字召回通道（RRF 融合） | — | 設 `False` 退回純向量召回（舊行為） |
| `connector_keyword_threshold` | `0.12` | 關鍵字通道的 trigram 相似度下限（clamp 0.0–1.0） | 候選更乾淨、可能漏字面共現 | 召回更多、噪音連結↑ |

- **成本影響有限**：候選最終仍截斷到 `max_connections_per_note`，LLM 驗證次數不變；`skip_connector_llm_verification=True`（預設）時只是多幾條向量/字面連結。
- 純關鍵字命中（向量為 0）的連結 `connection_type="keyword"`、strength 取較低值，標註「依字面共現建立」。
- 搜尋框的語意向量搜尋自 2026-04 起停用（省 OpenAI），此次升級**不恢復向量**，只把 ILIKE 換成 trigram 排序，仍為零 API 成本。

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

預設值分兩套，由 `ai_mode` 決定（`config.py` 的 `_model_default()`）：CLI 訂閱模式給別名，其餘給完整 ID。

| config key | CLI 模式預設 | API 模式預設 | 用途 |
| --- | --- | --- | --- |
| `analyzer_model` | `haiku` | `claude-haiku-4-5-20251001` | Stage 1 抽 concept / summary |
| `connector_model` | `haiku` | `claude-haiku-4-5-20251001` | Connection 驗證（若啟用） |
| `draft_model` | `sonnet` | `claude-sonnet-4-6` | 大 cluster 的 draft 生成 |
| `draft_small_cluster_model` | `haiku` | `claude-haiku-4-5-20251001` | 小 cluster 的 draft |
| `chat_model` | `haiku` | `claude-haiku-4-5-20251001` | `/chat` 介面 |
| `writing_style_model` | `sonnet` | `claude-sonnet-4-6` | 風格潤稿：萃取風格畫像 + 潤飾草稿。風格改寫吃品質，用 Sonnet 等級 |
| `transform_model` | `sonnet` | `claude-sonnet-5` | 草稿頁「快速動作」改寫選取段落 |
| `coverage_audit_model` | `sonnet` | `claude-sonnet-4-6` | 領域覆蓋盤點 |

所有模型字串都經過 `_normalize_anthropic_model()`。若使用者 config.json 仍寫著已下架的 legacy ID（如 `claude-3-5-haiku-20241022`），會自動映射到現行預設（CLI 模式映射成別名）。Legacy ID 清單在 `config.py` 的 `_LEGACY_MODEL_MARKERS`，未來下架新 ID 時請往這裡加。

### 5.0 自動跟上最新模型（2026-07-26 新增）

三種 provider 能做到的程度不一樣，寫死型號的地方會愈放愈舊，處理方式各自不同。

CLI 訂閱模式用別名。 `claude --model` 收 `haiku` / `sonnet` / `opus`，由 CLI 解析成該系列當下的最新版（`claude --help` 原文：Provide an alias for the latest model）。出 Opus 5、Sonnet 6 都不用回來改 config。訂閱模式吃的是額度池不是 token 計費，所以自動升版不會有帳單意外。

API 模式不吃別名，送 `sonnet` 會 404，預設維持完整 ID。這條路有真正的偵測端點：`POST /api/v1/settings/detect-models` 會打 Anthropic 的 `/v1/models`（或 OpenAI 相容端點的 `/models`）拿現行清單，回傳新→舊排序的 `models` 與各檔位建議值 `suggestion`。設定頁的「偵測最新模型」按鈕就是打這支，偵測完直接把型號填進欄位，使用者確認後按儲存。

實作在 `custom_api_client.list_models()` 與 `suggest_tiers()`。挑選邏輯是「清單已排序，第一個含 haiku / sonnet / opus 的就是該系列最新版」；非 Claude 端點（DeepSeek 之類）挑不到就回空 dict，只列清單讓使用者自己選。

Codex 沒有列模型的指令（`codex --help` 只有 exec / login / mcp / doctor 這些），所以 `codex_model_low/mid/high` 預設留空。留空時 `codex_cli_client._argv()` 不帶 `-m`，由 codex CLI 用它自己的預設模型，跟著 codex 版本更新。代價是三個 tier 都會落在同一個模型上，分級只剩 `model_reasoning_effort`（low → low、mid/high → medium）。要恢復分級就自己在設定頁填三個型號，填了就照填的走。

注意 config.json 會凍結預設值。 設定頁按儲存時，會把畫面上顯示的值一起寫回 config.json，而畫面上顯示的正是當時的預設。存過一次之後，那些 key 就變成「使用者指定值」，之後改預設對這台機器就沒用了。2026-07-26 這次改動時，實機的 config.json 就有五個這樣的殘留（`draft_small_cluster_model`、`chat_model`、`codex_model_low/mid/high`），手動刪掉才回到新預設。以後遇到「改了預設卻沒生效」，先 `cat ~/.ainote/config.json` 看有沒有被凍結。

### 5.1 自訂 API 進階分層（2026-07-07 新增）

上表左欄是 Claude Code 模式（`ai_mode=claude_code`）的分工。自訂 API 模式（`ai_mode=api`）預設所有工作共用單一 `api_model`；開 `api_advanced=True` 後拆成三檔，設定頁「進階模式」toggle 對應。

| config key | 對應工作 | tier |
| --- | --- | --- |
| `api_model_low` | 筆記分析、連結驗證、叢集命名（高頻雜活） | `low` |
| `api_model_mid` | 對話（寫作夥伴） | `mid` |
| `api_model_high` | 長文草稿、缺漏/矛盾/連結分析（吃品質） | `high` |

- tier 由各 AI 呼叫點傳給 `run_once/run_stream` 的 `tier` 參數，經 `claude_code_client` → `custom_api_client`，最後 `settings.api_model_for_tier(tier)` 選模型。
- 任一檔留空自動退回：該檔 → `api_model` → `mid` → `high` → `low`，確保永遠有模型可用（不會因漏填某檔而報錯）。
- Claude Code 模式**完全忽略 tier**，仍走上表的 `analyzer_model` / `chat_model` / `draft_model`。

---

## 6. Circuit Breaker

由 `queue_manager.py` 實作。具體閾值在程式碼中（非使用者可調 config）。

- 觀察對象：每個 worker 的連續失敗數、rate-limit 錯誤頻率
- 觸發後：該 worker 暫停 N 秒，其他 worker 繼續跑
- 恢復：backoff 過後自動拉起，若仍失敗再次斷路

改動 breaker 邏輯時請一併更新本節。

---

## 7. Draft prompt 內建去 AI 味鐵律

5 個產出文章的 prompt（`DRAFT` / `GAP` / `INSIGHT` / `CONTRADICTION` / `CROSS_DOMAIN`）都在「請直接輸出」指令前注入了去 AI 味鐵律，常數是 `llm_prompts.py` 的 `ANTI_AI_VOICE_RULES`。

- 注入點只有一處：`llm_prompts.py` 底部把 `_ANTI_BLOCK` 透過 `.replace()` 塞進 5 個 prompt。新增產文章 prompt 時記得一起注入。
- 規則涵蓋：禁用詞、禁用句型、用詞/結構/語氣慣性，核心是「抽取，不重寫」。
- 源頭規則維護在 `~/.claude/skills/domi-longform-to-notion/references/anti-ai-voice.md`，後端這份是隨程式部署的濃縮副本，**兩邊改動要同步**。
- 非文章 prompt（`ANALYSIS` / `CHAT` / `VERIFY`）不注入，不影響聚類與連結判斷。
- 改完要重啟 backend 才生效（prompt 是模組載入時組好的字串）。

---

## 7.5 覆蓋盤點旋鈕

| 旋鈕 | 預設 | 說明 |
|------|------|------|
| `coverage_audit_model` | `claude-sonnet-4-6` | 領域覆蓋盤點（`POST /superclusters/{id}/coverage`）用的模型。需較廣世界知識判斷「還缺哪些面向」，預設 Sonnet 等級。 |

> 註：`domain_graph_similarity_threshold`（領域鳥瞰圖連邊門檻）已隨「砍圖譜視覺層」移除。

---

## 7.6 風格潤稿旋鈕

使用者貼自己的文稿 → Claude 萃取「風格畫像」→ 在草稿一鍵改寫成該風格。沒有真正的模型訓練，「進度%」是代理指標。

| 旋鈕 | 預設 | clamp | 說明 |
|------|------|-------|------|
| `writing_style_model` | `claude-sonnet-4-6` | — | 萃取畫像與潤飾草稿的模型（見上表）。 |
| `writing_style_target_chars` | `3000` | ≥ 500 | 視為「樣本量已足夠」的目標字數。進度的「樣本量分」以此為分母。 |
| `writing_style_max_chars` | `20000` | 2000–60000 | 單次送進 LLM 的字數上限：樣本萃取超過則截斷、草稿潤飾超過則拒絕（不截使用者內容），防 token 暴衝。 |
| `writing_style_call_timeout_seconds` | `600` | ≥ 30 | 潤飾單次 LLM 呼叫逾時（2026-07-16 新增；2026-07-17 修正：`run_once` 在 claude_code 模式先前無聲忽略此參數、實際吃全域 1800s，已修；2026-07-26 240→600：實測 2500 字草稿單次改寫就要 ~240s，貼線逾時是改寫失誤率高的主因之一）。潤飾已改背景 job + SSE，前端不再長等，此值只決定單次呼叫最多耗多久（忠實最壞 2 次、強風格最壞 3 次）。訓練那條（樣本萃取）另外硬編 100s，對齊前端 train 的 120s。 |

**進度公式**（`writing_style_service.compute_readiness`）：
`readiness = 0.5 × min(100, 樣本字數 / target_chars × 100) + 0.5 × Claude 回報的 confidence`。
兩者都是 0–100，取加權平均。Claude 的 confidence 反映「特徵夠不夠鮮明、可否被模仿」，樣本量分反映「量夠不夠」。

**endpoint 型態**（2026-07-17 改版）：訓練（`POST /writing-styles/{id}/train`）仍是同步等待 LLM；潤飾（`POST /drafts/{id}/apply-style`）改為入列即回（202）＋背景 asyncio task＋SSE 通知（`style_polish_done` / `style_polish_failed`），前端可用 `GET /drafts/apply-style/jobs/{job_id}` 輪詢兜底（純記憶體註冊表、重啟歸零）。同一篇草稿潤飾中再按會回 409。潤飾期間使用者若編輯過草稿，結果不套用（避免蓋掉新修改）。刻意不走 worker 狀態機，只用獨立 asyncio task（仿 topic_writer）。

**模式與版本**（2026-07-17 拍板）：UI 只提供強風格（`mode=strong`，改寫＋聲音校對兩段），`faithful` 僅保留為 API 相容選項、schema 預設已改 strong。潤飾成功會存兩版：`before_style_polish`（潤飾前原稿，徽章「潤飾前備份」）與 `style_polished`（成品，徽章直接顯示風格名），成品從此不再只活在下一個動作的備份裡。

**固定規則與內容保護**（2026-07-16 改版）：使用者親訂的固定規則存 `writing_styles.user_rules` 獨立欄位（不在 `style_profile` 裡，重新訓練、整批換樣本都不會洗掉；舊資料讀取時自動搬遷），並在改寫與校對 prompt 中以「使用者硬性規則」區塊置頂，優先於畫像。內容保護（`validate_polished_draft`）比對網址/書名/數字/註腳/標題層級/清單數，數字比對前先正規化（全形轉半形、去空白），純格式差異不觸發重試；2026-07-17 起保護改單向——原文的保護項目不能遺失，但改寫新增的數字（「三個」→「3 個」）不罰，雙向相等會把正常改寫誤殺、逼模型愈改愈小。另外「輸出與原文完全相同」視為失敗（模型原樣吐回＝沒改寫，會觸發重試而不是默默寫回）。強風格的聲音校對若弄壞保護項目，先退回第一次改寫，不多燒重試呼叫。

- **缺口聚合**（`GET /superclusters/{id}/gaps`）純讀現有 gap/contradiction draft，無旋鈕、不觸發生成。
- **覆蓋盤點**走 on-demand（仿 learning-path），結果存 `superclusters.coverage_report`（JSON）。⚠️ supercluster rebuild 會重建領域、id 變動，coverage_report 隨之失效，屬預期行為——rebuild 後需重新觸發盤點。

---

## 8. 調參建議流程

1. 先在**本機**改，跑一輪完整 pipeline（塞 20 篇測試 note）
2. 觀察：Claude API 用量、cluster 純度、draft 是否過早觸發
3. 記錄在 [`lessons_learned.md`](lessons_learned.md) 或本檔
4. 若是改預設值 → 同步更新 `config.py` 裡的字串 + 本檔的「預設」欄

---

## 9. 未涵蓋

- Embedding 成本（沒有旋鈕，全量算）。OpenAI 按用量計費，換到 OpenAI 時全庫重算一次；本機引擎不花錢，花的是 CPU 時間
- 前端的 polling interval / SSE retry（見 `frontend/` 代碼，暫無中央控制）
- Alembic migration 策略（見 `backend/alembic.ini`）
