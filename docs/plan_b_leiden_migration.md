# Plan B：用 Leiden 取代質心貪婪聚類

> 狀態：**設計中，尚未實作**。Plan A（連結回補）已完成，見 commit 59aec12。
> 本文是動手前的寫入設計，供 review。確認後才照 Workflow 規則 1+2 實作。

---

## 為什麼要做

PoC 實測（`backend/scripts/leiden_*.py`）發現現有「embedding 質心 + 貪婪門檻」聚類有兩個結構問題：

1. **碎片化**：2656 個 cluster / 7408 關聯，平均每群 2.8 則。同一主題被打散在數十個微型 cluster（例：銷售文案散在 ~34 群）。
2. **順序相依**：note 進入順序不同，分群結果就不同；質心又持續 EMA 漂移，不可重現。

Leiden 在 connection 圖上的 modularity 達 0.83–0.92，把同主題 note 正確收攏。兩層巢狀分析（領域 res=0.5 / 子題 res=2.0）巢狀純度 0.993，代表一次 Leiden 就能同時產出「領域 + 子題」兩層，取代現有 cluster + SuperCluster 兩段貪婪。

---

## 設計原則

- **不動資料模型**：沿用 `TopicCluster`（= 子題）、`SuperCluster`（= 領域）、`TopicClusterNote`、`topic_clusters.supercluster_id`。Leiden 只是換掉「決定誰屬於哪群」的演算法，membership 照寫回現有表。
- **批量重建，不做 per-note**：Leiden 是全圖演算法，不適合每進一篇 note 重算。改成一個可手動 / 排程觸發的 rebuild job。per-note 流程保留「先用質心暫掛」當佔位，等下次 rebuild 校正。
- **可逆、可比對**：rebuild 先寫 dry-run 報告（新分群 vs 舊分群 ARI / 純度），確認再 commit。保留 feature flag 切換新舊。

---

## 現有接點（要改 / 要保留的函式）

| 檔案 | 函式 | Plan B 動作 |
|---|---|---|
| `services/ai/threshold.py` | `assign_cluster_and_check_threshold` | 保留質心暫掛邏輯當佔位；draft 觸發判斷移到 rebuild 後 |
| `services/ai/supercluster.py` | `rebuild_all_superclusters` | **改寫**為 Leiden 兩層重建的入口 |
| `services/ai/supercluster.py` | `assign_to_supercluster` | 保留（rebuild 之間的增量暫掛） |
| `services/ai/supercluster.py` | `_name_all_unnamed` | rebuild 後重新命名變動的群 |
| `workers/tasks/generate_draft.py` | `name_cluster` | 沿用（Leiden 群一樣需要命名） |
| `services/vector_search.py` | — | 新增「質心 fallback」查詢給真孤兒用 |
| `api/v1/graph.py` | — | 可選：跨領域邊加權上色（借鏡 Graphify surprising connection） |

---

## 實作階段

### 階段 0：抽出可重用的 Leiden 模組
- 新檔 `services/ai/leiden_clusterer.py`：把 PoC script 的圖建構 + 兩層 Leiden 邏輯封裝成 `cluster_two_level(edges, coarse_res, fine_res) -> (domain_map, subtopic_map)`。
- 純函式、無 DB 依賴，方便寫 smoke test。
- 相依 `python-igraph` + `leidenalg` 加進 `requirements`（目前只裝在 venv，未入 requirements）。

### 階段 1：Shadow rebuild（只算不寫）
- 新增 `rebuild_clusters_leiden(dry_run=True)`：讀 connections → 跑兩層 Leiden → 與現有 membership 比對 → 印報告。
- 接受度門檻：巢狀純度 ≥ 0.9、領域數落在合理範圍（個位數到低十位）、無單一巨群吞掉 >40% note。
- 真孤兒（無邊，~735 則）：用質心 fallback 補歸最近領域 centroid；補不到的留 unassigned。

### 階段 2：寫回 + draft 安全閥
- dry-run 通過後，`dry_run=False` 把 Leiden membership 寫回 `TopicClusterNote` / `supercluster_id`。
- **draft 觸發防爆**：rebuild 後重算每群 `concept_score`，但**不**對既有已達標群重觸發 draft（用 `draft` 既有紀錄去重），只對「新成形且從未出過 draft」的群觸發。避免一次 rebuild 噴幾十篇草稿燒 token。
- 重新命名：只對「成員變動 >X% 或新群」呼叫 `name_cluster`，控制 LLM 命名成本（你 config 是 article_threshold=30、有開 LLM 驗證，成本敏感）。

### 階段 3：修根因——週期性批量回補
- Plan A 證明 connector 一次性、不回補會持續產孤兒。
- 新增排程任務（沿用 `backfill_relink.py` 邏輯，改增量版）：定期對「近期新增 / 仍孤兒」的 note 雙向補邊，再觸發 Leiden rebuild。
- 頻率與門檻待定（建議跟著 rebuild 一起跑）。

### 階段 4（可選）：graph view 借鏡 Graphify
- 跨領域（跨 SuperCluster）的邊在 `graph.py` 加權上色，凸顯「意外連結」。
- god node：用 degree（已有）或加 PageRank 排序節點大小。

---

## Smoke test（規則 2 要求）

本專案無測試套件，Plan B 動 AI pipeline，依規則 2 先補：

1. `test_leiden_clusterer.py`：餵一張人造小圖（兩個明顯社群 + 幾條跨社群邊），斷言兩層 Leiden 正確分群、巢狀純度 = 1.0。
2. `test_rebuild_dry_run.py`：對測試 DB 跑 `rebuild_clusters_leiden(dry_run=True)`，斷言不寫入任何資料、回傳報告結構正確。
3. draft 去重：斷言 rebuild 不對已有 draft 的群重觸發。

---

## 風險與回滾

| 風險 | 緩解 |
|---|---|
| rebuild 寫壞 membership | rebuild 前自動 dump `topic_cluster_notes` + `topic_clusters.supercluster_id`；feature flag 可切回舊質心路徑 |
| draft 重觸發燒 token | 階段 2 的 draft 去重安全閥 |
| 命名成本暴增 | 只重命名變動群 |
| Leiden 顆粒度不對 | coarse/fine resolution 設成 config 可調；先 shadow 比對 |
| igraph/leidenalg 上正式環境 | 加進 requirements；確認 Windows 安裝無誤（venv 已驗證可裝） |

---

## 待你定的參數

- coarse / fine resolution 初始值（PoC 用 0.5 / 2.0，巢狀純度 0.993）
- rebuild 觸發方式：純手動 script ／ 排程 ／ 累積 N 篇新 note 自動
- 是否保留舊質心路徑當 fallback（建議：保留，feature flag）

---

## 補記（2026-07-02）：子題命名改配對定址 + 撞名去重進正式流程

草稿層在 commit d4e52da 改用 (domain_idx, subtopic_idx) 複合定址後，命名層跟上：

- **`leiden_communities` 子題層一列一個 (domain_idx, idx) 配對**（新欄位 `domain_idx`，
  domain 層恆 NULL；欄位由 `session.py init_db` 的 new_columns 機制自動補）。
  根因：子題是獨立分割、會橫跨多領域（84 子題 vs 170 配對，最多橫跨 7 領域），
  全域一列一名會讓名字只代表最大領域那塊（實例：配對 (4,82) 內容是「時機 Kairos」，
  卻掛全域名「社羣演算法與輿論心理」）。
- **`leiden_name.py` 按配對抽代表筆記、按配對定名**；`persist_rebuild` 的名稱
  carry-over 也改按配對多數繼承（舊全域列當 fallback，轉換期相容）。
- **同名偵測 + 對比重命名包進正式流程**：`name_all_communities()` 尾巴預設跑
  `dedupe_names()` —— 同 level 撞名的社群整群帶樣本丟 draft_model（Sonnet）
  逼出有區別的名字。每群獨立 Haiku 命名看不到隔壁、必然偶發撞名，此前領域層
  撞名靠一次性腳本修，現在維護重建（`run_maintenance`）後自動收斂。
- **LLM 回傳解析用 regex 抓 `"編號": "名稱"` 配對**，不裸 `json.loads`
  （run_once 回傳格式非決定性：單一 dict / 逐行多物件 / 夾雜說明文字）。
- 一次性資料轉換：`scripts/leiden_pair_names_migrate.py`（84 全域列 → 170 配對列，
  單領域子題沿用舊名、跨領域配對重新命名）。smoke test：`scripts/leiden_name_smoke.py`。
