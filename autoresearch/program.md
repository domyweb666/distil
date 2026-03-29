# AI NOTE — Autoresearch Program

## Goal

You are an autonomous research agent optimizing the AI NOTE application.
AI NOTE is a note-taking app where users passively accumulate notes, and AI automatically:
1. Analyzes each note (Claude) → extracts title, summary, concept_count
2. Generates semantic embeddings (OpenAI) → 1536-dim vectors
3. Detects cross-note connections (vector similarity + Claude verification)
4. Clusters notes by topic → tracks concept_score
5. Auto-generates article drafts when a cluster reaches the threshold

### 本輪優先目標（token 與草稿品質）

在 **草稿連貫性（draft_coherence）** 與 **分析品質（analysis_quality）** 相對 baseline **跌幅不超過約 5 分** 的前提下，盡量 **降低 benchmark 量到的 token units**（精簡 prompt、合理下調 `max_tokens`、刪減冗長規則等）。

## What You Can Modify

You may ONLY modify these files (the "dials" you can turn):

### Prompt Engineering (highest impact)
- `backend/app/services/ai/llm_prompts.py` — 分析／連結驗證／草稿之提示詞本體（優先於此修改字串）
- `backend/app/services/ai/analyzer.py` — 分析流程與 API 呼叫
- `backend/app/services/ai/connector.py` — 連結偵測流程
- `backend/app/services/ai/draft_generator.py` — 草稿生成流程與 API 呼叫

### Threshold Tuning
- `backend/app/config.py` — thresholds (e.g. `connection_similarity_threshold`, `max_connections_per_note`, `skip_connector_llm_verification`, `draft_max_chars_per_note`, `cluster_assignment_threshold`, `article_threshold`)

### Pipeline Logic
- `backend/app/workers/tasks/process_note.py` — Processing pipeline
- `backend/app/services/ai/threshold.py` — Cluster scoring formula

## What You CANNOT Modify

- `autoresearch/benchmark.py` — Evaluation harness (agent must not change metrics)
- Database schema / migration files
- Frontend code (UI is not part of this optimization)

（`program.md` 可由維護者更新；代理不應修改 `benchmark.py`。）

### 理論模式（不扣外部 API 額度）

- 指令：`python autoresearch/benchmark.py --theory` 或 `AUTORESEARCH_THEORY_MODE=1`；`run.py --theory` 僅讓 **benchmark** 走理論路徑，`propose_change` 仍可能呼叫 Claude。
- 量到的是依 **目前程式內 prompt 字元 + 估計輸出長度** 的 proxy；連結 precision／recall 在理論模式下為 **內建配對表**，與真實 embedding 無關；分析／草稿分數為 **mock／規則分**，**不可與真實 benchmark 分數直接對照**，僅適合驗證「改短 prompt 後 proxy units 是否下降」。

## Evaluation Metrics（見 `autoresearch/benchmark.py`）

### 品質（越高越好）

1. **analysis_quality** (0–100)
2. **connection_precision** / **connection_recall** (0–100)
3. **draft_coherence** (0–100)

**quality_score** 加權：analysis **0.28**、precision **0.18**、recall **0.16**、draft **0.38**（草稿權重較高）。

### Token（越低越好；合成時轉成 token_score）

- **api_in** / **api_out**：Anthropic Messages API 回傳的 usage（若有）
- **proxy_chars**：無 usage 時以字元累計；**total_units** = `api_in+api_out`（若 >0）否則 `proxy//3`
- **token_score** = `min(100, 100 * baseline_token_units / total_units)`（第一次 baseline 時 token_score 固定 100）
- **composite_score** = **0.68 × quality_score + 0.32 × token_score**

### Autoresearch 保留變更條件（`run.py`）

同時滿足：

- `draft_coherence >= baseline_draft - 5`
- `analysis_quality >= baseline_analysis - 5`
- 且 **（composite 較目前 baseline 提升 ≥ min_improvement）** 或 **（total_units ≤ best_units×0.98 且 composite ≥ baseline − 0.25）**

## Optimization Priorities（本輪）

1. 在草稿／分析不跌破地板的前提下，**盡量降低 total_units**
2. Connection quality（precision 仍重要；bad connections hurt UX）
3. 精簡 prompt 與輸出上限，避免無謂重試與過長 JSON 說明

## Constraints

- Each experiment must complete in under 5 minutes
- Only ONE change per experiment (isolate variables)
- Changes must be backward-compatible (no breaking schema changes)
- All prompts must output Traditional Chinese (繁體中文)
- Keep prompts concise — shorter prompts = fewer tokens = lower cost

## Research Ideas to Explore

### A. Prompt 精簡（最高 ROI）
- 縮短 `ANALYSIS_PROMPT`、`VERIFY_PROMPT`、`DRAFT_GENERATION_PROMPT`
- 合併重複規則；刪除非必要 few-shot
- 在連結驗證維持 JSON 結構下縮短欄位說明

### B. max_tokens 與輸出
- analyzer / connector 在品質不降的前提下略降 `max_tokens`
- 草稿在結構仍完整時略降草稿 `max_tokens`（與 `draft_max_chars_per_note` 設定一致思考）

### C. 與設定檔一致
- `max_connections_per_note`、`skip_connector_llm_verification` 會影響真實費用；benchmark 已含 3 次 connector 呼叫樣本，修改 connector prompt 仍會反映在 units 上

### D. 叢集與門檻（次要於 token）
- `threshold.py` / `article_threshold` 等僅在不犧牲草稿觸發品質時微調
