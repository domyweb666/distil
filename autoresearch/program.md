# AI NOTE — Autoresearch Program

## Goal

You are an autonomous research agent optimizing the AI NOTE application.
AI NOTE is a note-taking app where users passively accumulate notes, and AI automatically:
1. Analyzes each note (Claude) → extracts title, summary, concept_count
2. Generates semantic embeddings (OpenAI) → 1536-dim vectors
3. Detects cross-note connections (vector similarity + Claude verification)
4. Clusters notes by topic → tracks concept_score
5. Auto-generates article drafts when a cluster reaches the threshold

## What You Can Modify

You may ONLY modify these files (the "dials" you can turn):

### Prompt Engineering (highest impact)
- `backend/app/services/ai/analyzer.py` — Claude analysis prompt
- `backend/app/services/ai/connector.py` — Connection verification prompt
- `backend/app/services/ai/draft_generator.py` — Draft generation prompt

### Threshold Tuning
- `backend/app/config.py` — Default thresholds:
  - `connection_similarity_threshold` (0.72) — cosine similarity cutoff for candidate connections
  - `cluster_assignment_threshold` (0.65) — distance to assign note to existing cluster
  - `article_threshold` (50) — concept_score needed to trigger draft generation

### Pipeline Logic
- `backend/app/workers/tasks/process_note.py` — Processing pipeline
- `backend/app/services/ai/threshold.py` — Cluster scoring formula

## What You CANNOT Modify
- `autoresearch/benchmark.py` — Evaluation harness (prevents gaming metrics)
- `autoresearch/program.md` — This file
- Database schema / migration files
- Frontend code (UI is not part of this optimization)

## Evaluation Metrics (lower is better unless noted)

1. **analysis_quality** (0-100, higher is better): Are titles accurate? Are summaries insightful?
2. **connection_precision** (0-100, higher is better): Are detected connections genuinely meaningful?
3. **connection_recall** (0-100, higher is better): Are obvious connections being found?
4. **draft_coherence** (0-100, higher is better): Is the draft well-organized with original notes preserved?
5. **processing_cost** (USD per note, lower is better): Total API token cost per note
6. **processing_time** (seconds, lower is better): Wall-clock time per note

## Optimization Priorities
1. Connection quality (precision > recall) — bad connections are worse than missing ones
2. Analysis quality — title and summary should be genuinely useful
3. Cost efficiency — reduce unnecessary API calls and token usage
4. Draft coherence — drafts should be well-organized compilations of original notes

## Constraints
- Each experiment must complete in under 5 minutes
- Only ONE change per experiment (isolate variables)
- Changes must be backward-compatible (no breaking schema changes)
- All prompts must output Traditional Chinese (繁體中文)
- Keep prompts concise — shorter prompts = fewer tokens = lower cost

## Research Ideas to Explore

### A. Prompt 精簡與品質提升（高優先）
- 縮短 analyzer prompt（目前約 400 字），測試能否用 200 字達到相同品質
- 改用 few-shot 範例取代長指令，看品質是否更穩定
- 測試 summary prompt 加上「必須提出一個反直覺的洞見」是否提升摘要品質
- 測試 title prompt 加上「用動詞開頭」是否讓標題更吸引人（例：「揭露認知偏誤如何影響投資決策」）

### B. 連結偵測品質（核心差異化功能）
- 調整 connection_similarity_threshold：0.65 vs 0.72 vs 0.80，找最佳平衡點
- 測試 connector verification prompt 只問「這兩篇筆記的抽象共通點是什麼？如果沒有，回答 null」（更簡潔）
- 測試移除 connection_type 分類（semantic/conceptual/causal 等），只保留 strength + explanation，簡化 prompt
- 測試將 connector 的 max_tokens 從 1024 降到 256（連結解釋不需要太長）

### C. 成本優化（省錢）
- 測試 analyzer 改用 claude-haiku（便宜 10 倍），看品質下降多少
- 測試 connector 改用 claude-haiku（連結驗證可能不需要最聰明的模型）
- 測試減少 connector 候選數量：top-10 → top-5，省一半 Claude 呼叫
- 測試 embedding input 截斷：5000 字 → 2000 字，看連結品質是否下降

### D. 叢集與門檻公式（影響草稿觸發時機）
- 測試 concept_score 改為 SUM(concept_count) 不乘 abstract_weight（更簡單）
- 測試 cluster centroid alpha 從 0.1 改成 0.2（新筆記影響力更大，叢集更動態）
- 測試加入 cluster 最小筆記數門檻（例如：concept_score >= 50 AND note_count >= 5）
- 測試 cluster_assignment_threshold 從 0.65 改成 0.55（更容易歸類到現有叢集）

### E. 草稿生成品質
- 測試在 draft prompt 加上「每個小節結尾加一句啟發性問題」
- 測試在 draft prompt 加上「開頭用一個引人入勝的場景或問題破題」
- 測試 max_tokens 從 8192 降到 4096（強迫更精簡的草稿）
- 測試加上「用 bullet points 列出關鍵要點」在每個小節
