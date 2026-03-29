"""
AI NOTE Autoresearch — Evaluation Harness

This file is IMMUTABLE. The autoresearch agent cannot modify it.
It measures the quality of AI NOTE's analysis, connections, and drafts.

理論模式（AUTORESEARCH_THEORY_MODE=1 或 --theory）：不呼叫 Anthropic／OpenAI，
以程式內實際組出的 prompt 字元 + 估計輸出長度累計 proxy；連結分數用內建配對相似度表；
分析／草稿品質為啟發式 mock，僅供驗證「改 prompt 後 token  proxy 是否下降」，與真實 benchmark 不可直接比較。
"""
import asyncio
import json
import os
import time
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

# Autoresearch：品質權重（草稿權重較高）與 token 權重
QUALITY_WEIGHTS = {
    "analysis": 0.28,
    "precision": 0.18,
    "recall": 0.16,
    "draft": 0.38,
}
TOKEN_WEIGHT_IN_COMPOSITE = 0.32
QUALITY_WEIGHT_IN_COMPOSITE = 0.68


def new_token_stats() -> dict:
    return {"api_in": 0, "api_out": 0, "proxy": 0}


def total_units(stats: dict) -> int:
    """可比較的單一數字：優先 API token，否則字元 proxy // 3。"""
    api = int(stats.get("api_in", 0)) + int(stats.get("api_out", 0))
    if api > 0:
        return max(1, api)
    p = int(stats.get("proxy", 0))
    return max(1, p // 3)


def quality_score_from_parts(
    analysis_quality: float,
    connection_precision: float,
    connection_recall: float,
    draft_coherence: float,
) -> float:
    return (
        analysis_quality * QUALITY_WEIGHTS["analysis"]
        + connection_precision * QUALITY_WEIGHTS["precision"]
        + connection_recall * QUALITY_WEIGHTS["recall"]
        + draft_coherence * QUALITY_WEIGHTS["draft"]
    )


def is_theory_mode() -> bool:
    return os.environ.get("AUTORESEARCH_THEORY_MODE", "").strip().lower() in (
        "1",
        "true",
        "yes",
    )


# 理論模式：模擬向量餘弦（僅用於 EXPECTED_* 配對，與實際 embedding 無關）
# 須高於多數設定之 connection_similarity_threshold（含 0.75）；負例須明顯低於門檻
_THEORY_PAIR_SIM = {
    frozenset({"test-1", "test-2"}): 0.88,
    frozenset({"test-1", "test-4"}): 0.84,
    frozenset({"test-3", "test-4"}): 0.86,
    frozenset({"test-1", "test-5"}): 0.38,
    frozenset({"test-3", "test-5"}): 0.36,
}

# 分析：估計單次 JSON 回覆字元（與實際輸出同數量級，用於 proxy）
_THEORY_ANALYSIS_OUT_CHARS = 520
# 連結驗證：估計單次回覆字元
_THEORY_VERIFY_OUT_CHARS = 130
# 草稿：估計輸出字元上限（與 max_tokens 同級保守估）
_THEORY_DRAFT_OUT_CHARS = 3200


def composite_from_quality_and_tokens(
    quality: float,
    total_u: int,
    baseline_units: int | None,
) -> tuple[float, float]:
    """回傳 (composite, token_score)。baseline 為 None 時 token 分數固定 100。"""
    if baseline_units is None or baseline_units <= 0:
        token_score = 100.0
    else:
        token_score = min(100.0, 100.0 * float(baseline_units) / float(max(total_u, 1)))
    composite = QUALITY_WEIGHT_IN_COMPOSITE * quality + TOKEN_WEIGHT_IN_COMPOSITE * token_score
    return round(composite, 1), round(token_score, 1)


# ─────────────────────────────────────────
# Test Dataset: Real note pairs with known connections
# ─────────────────────────────────────────

TEST_NOTES = [
    {
        "id": "test-1",
        "content": "丹尼爾·康納曼在《快思慢想》中提出系統一和系統二的思維模式。系統一是快速、直覺、自動化的思考，而系統二是緩慢、深思熟慮的分析。大多數認知偏誤來自於我們過度依賴系統一。",
        "expected_title_keywords": ["康納曼", "思維", "系統"],
        "expected_concept_count_range": [2, 6],
    },
    {
        "id": "test-2",
        "content": "設計師在做 UI 設計時，會利用人類的認知捷徑（heuristics）來引導用戶行為。例如，把重要按鈕放在右下角，因為人們習慣從左上到右下閱讀。這本質上是在利用系統一的自動化反應。",
        "expected_title_keywords": ["設計", "認知", "UI"],
        "expected_concept_count_range": [2, 5],
    },
    {
        "id": "test-3",
        "content": "巴菲特說投資最重要的是「不要虧錢」。這看似簡單，但背後的邏輯是：虧損50%需要100%的漲幅才能回本。數學上的不對稱性使得防守比進攻更重要。",
        "expected_title_keywords": ["巴菲特", "投資", "虧損"],
        "expected_concept_count_range": [2, 5],
    },
    {
        "id": "test-4",
        "content": "行為經濟學發現，人們對損失的敏感度大約是獲利的2.5倍，這叫做「損失趨避」(loss aversion)。這解釋了為什麼投資人往往在該賣的時候不賣，在該買的時候不買。",
        "expected_title_keywords": ["損失", "行為經濟", "趨避"],
        "expected_concept_count_range": [2, 5],
    },
    {
        "id": "test-5",
        "content": "今天天氣很好，我去公園跑步了。跑了三公里，感覺不錯。晚餐吃了牛肉麵。",
        "expected_title_keywords": ["跑步", "日記"],
        "expected_concept_count_range": [0, 2],
    },
]

# Expected connections (note pairs that SHOULD be connected)
EXPECTED_CONNECTIONS = [
    ("test-1", "test-2", "both about cognitive heuristics / System 1 thinking"),
    ("test-3", "test-4", "both about loss aversion in investing / behavioral economics"),
    ("test-1", "test-4", "both about cognitive biases / behavioral psychology"),
]

# Expected NON-connections (note pairs that should NOT be connected)
EXPECTED_NON_CONNECTIONS = [
    ("test-1", "test-5", "cognitive science vs daily life diary"),
    ("test-3", "test-5", "investing vs daily life diary"),
]


# ─────────────────────────────────────────
# Benchmark Functions
# ─────────────────────────────────────────

async def benchmark_analysis(token_stats: dict | None = None) -> dict:
    """Test the analyzer on the test dataset. Returns quality scores."""
    from app.services.ai.analyzer import analyze_note

    results = []
    total_time = 0
    total_input_chars = 0

    for note in TEST_NOTES:
        start = time.time()
        result = await analyze_note(note["content"], token_stats=token_stats)
        elapsed = time.time() - start
        total_time += elapsed
        total_input_chars += len(note["content"])

        # Score title quality
        title = result.get("title") or ""
        title_hit = any(kw in title for kw in note["expected_title_keywords"])

        # Score concept_count accuracy
        cc = result.get("concept_count", 0)
        cc_min, cc_max = note["expected_concept_count_range"]
        cc_accurate = cc_min <= cc <= cc_max

        # Score summary quality (not empty, not just copying first sentence)
        summary = result.get("summary") or ""
        summary_quality = (
            len(summary) >= 20
            and summary != note["content"][:len(summary)]
            and not summary.startswith(note["content"][:20])
        )

        results.append({
            "note_id": note["id"],
            "title": title,
            "summary": summary,
            "title_relevant": title_hit,
            "concept_count": cc,
            "concept_count_accurate": cc_accurate,
            "summary_quality": summary_quality,
            "time_seconds": round(elapsed, 2),
        })

    # Aggregate scores
    n = len(results)
    title_score = sum(1 for r in results if r["title_relevant"]) / n * 100
    concept_score = sum(1 for r in results if r["concept_count_accurate"]) / n * 100
    summary_score = sum(1 for r in results if r["summary_quality"]) / n * 100
    avg_time = total_time / n

    return {
        "analysis_quality": round((title_score + concept_score + summary_score) / 3, 1),
        "title_score": round(title_score, 1),
        "concept_score": round(concept_score, 1),
        "summary_score": round(summary_score, 1),
        "avg_time_seconds": round(avg_time, 2),
        "total_input_chars": total_input_chars,
        "details": results,
    }


async def benchmark_connections(
    analysis_details: list[dict] | None = None,
    token_stats: dict | None = None,
) -> dict:
    """Test connection detection quality."""
    from app.services.ai.embedder import generate_embedding

    # Build a lookup of analysis results (title + summary) for enriched embeddings
    analysis_lookup = {}
    if analysis_details:
        for detail in analysis_details:
            analysis_lookup[detail["note_id"]] = detail

    # Generate embeddings for all test notes (enriched with AI analysis, matching production)
    embeddings = {}
    for note in TEST_NOTES:
        parts = []
        info = analysis_lookup.get(note["id"], {})
        if info.get("title"):
            parts.append(info["title"])
        if info.get("summary"):
            parts.append(info["summary"])
        parts.append(note["content"])
        enriched_text = "\n".join(parts)
        if token_stats is not None:
            token_stats["proxy"] = token_stats.get("proxy", 0) + len(enriched_text)

        emb = await generate_embedding(enriched_text)
        if emb:
            embeddings[note["id"]] = emb

    if len(embeddings) < 3:
        return {
            "connection_precision": 0,
            "connection_recall": 0,
            "error": "Not enough embeddings generated",
        }

    # Compute cosine similarities
    def cosine_sim(a, b):
        dot = sum(x * y for x, y in zip(a, b))
        norm_a = sum(x * x for x in a) ** 0.5
        norm_b = sum(x * x for x in b) ** 0.5
        return dot / (norm_a * norm_b) if norm_a and norm_b else 0

    from app.config import settings
    threshold = settings.connection_similarity_threshold

    # Check expected connections
    true_positives = 0
    false_negatives = 0
    for id_a, id_b, reason in EXPECTED_CONNECTIONS:
        if id_a in embeddings and id_b in embeddings:
            sim = cosine_sim(embeddings[id_a], embeddings[id_b])
            if sim >= threshold:
                true_positives += 1
            else:
                false_negatives += 1
                logger.info(f"MISSED connection: {id_a}-{id_b} (sim={sim:.3f} < {threshold}): {reason}")

    # Check expected non-connections
    true_negatives = 0
    false_positives = 0
    for id_a, id_b, reason in EXPECTED_NON_CONNECTIONS:
        if id_a in embeddings and id_b in embeddings:
            sim = cosine_sim(embeddings[id_a], embeddings[id_b])
            if sim < threshold:
                true_negatives += 1
            else:
                false_positives += 1
                logger.info(f"FALSE connection: {id_a}-{id_b} (sim={sim:.3f} >= {threshold}): {reason}")

    total_expected = true_positives + false_negatives
    total_detected = true_positives + false_positives

    precision = (true_positives / total_detected * 100) if total_detected > 0 else 0
    recall = (true_positives / total_expected * 100) if total_expected > 0 else 0

    return {
        "connection_precision": round(precision, 1),
        "connection_recall": round(recall, 1),
        "threshold_used": threshold,
        "true_positives": true_positives,
        "false_positives": false_positives,
        "false_negatives": false_negatives,
        "true_negatives": true_negatives,
    }


async def benchmark_connector_llm(token_stats: dict, id_to_blurb: dict[str, str]) -> None:
    """3 次與 production 相同的連結驗證呼叫，納入 token 計量。"""
    import anthropic

    from app.config import settings
    from app.services.ai.analyzer import _record_llm_tokens
    from app.services.ai.llm_prompts import VERIFY_PROMPT

    if not settings.anthropic_api_key:
        return

    client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)
    pairs = [("test-1", "test-2"), ("test-3", "test-4"), ("test-1", "test-4")]

    for a, b in pairs:
        ta = (id_to_blurb.get(a) or "")[:500]
        tb = (id_to_blurb.get(b) or "")[:500]
        prompt = VERIFY_PROMPT.replace("{note_a}", ta).replace("{note_b}", tb)
        msg = await client.messages.create(
            model=settings.connector_model,
            max_tokens=256,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = msg.content[0].text.strip()
        _record_llm_tokens(token_stats, prompt, raw, msg)


async def benchmark_draft(token_stats: dict | None = None) -> dict:
    """Test draft generation quality."""
    from app.services.ai.draft_generator import generate_draft

    # Use first 4 test notes as input
    notes_data = [
        {"raw_content": n["content"], "processed_text": n["content"], "summary": None}
        for n in TEST_NOTES[:4]
    ]

    start = time.time()
    result = await generate_draft(notes_data, token_stats=token_stats)
    elapsed = time.time() - start

    if not result:
        return {"draft_coherence": 0, "error": "Draft generation returned None"}

    content = result.get("content", "")
    title = result.get("title", "")

    # Score draft quality
    has_title = bool(title) and len(title) > 5
    has_sections = content.count("## ") >= 2
    preserves_content = sum(
        1 for note in TEST_NOTES[:4]
        if any(phrase in content for phrase in note["content"].split("。")[:2] if len(phrase) > 10)
    )
    content_preservation_rate = preserves_content / 4 * 100
    reasonable_length = 500 <= len(content) <= 10000
    is_chinese = sum(1 for c in title if '\u4e00' <= c <= '\u9fff') > len(title) * 0.3

    scores = [
        has_title * 20,
        has_sections * 20,
        content_preservation_rate * 0.3,
        reasonable_length * 15,
        is_chinese * 15,
    ]
    coherence = min(100, sum(scores))

    return {
        "draft_coherence": round(coherence, 1),
        "has_title": has_title,
        "title": title,
        "has_sections": has_sections,
        "content_length": len(content),
        "content_preservation_rate": round(content_preservation_rate, 1),
        "is_chinese": is_chinese,
        "time_seconds": round(elapsed, 2),
    }


def _theory_pair_sim(id_a: str, id_b: str) -> float:
    return _THEORY_PAIR_SIM.get(frozenset((id_a, id_b)), 0.22)


def _theory_mock_analyze_result(note: dict) -> dict:
    """與 analyze_note 回傳欄位對齊，供既有評分邏輯使用（非真實 LLM）。"""
    content = note["content"]
    kws = note["expected_title_keywords"]
    pick = next((k for k in kws if k in content), kws[0] if kws else "筆記")
    title = f"{pick}之要點整理"
    lo, hi = note["expected_concept_count_range"]
    cc = min(hi, max(lo, 2))
    mid = max(0, len(content) // 3)
    summary = content[mid : mid + 100].strip()
    if len(summary) < 22 or summary.startswith(content[:25]):
        summary = f"此則圍繞「{pick}」延伸，與預期關鍵詞呼應之摘要說明（理論模式）。"

    return {"title": title, "concept_count": cc, "summary": summary}


async def benchmark_analysis_theory(token_stats: dict) -> dict:
    from app.services.ai.llm_prompts import ANALYSIS_PROMPT

    results = []
    total_time = 0.0
    total_input_chars = 0

    for note in TEST_NOTES:
        t0 = time.time()
        text = note["content"]
        prompt = ANALYSIS_PROMPT.replace("{text}", text[:4000])
        token_stats["proxy"] = (
            token_stats.get("proxy", 0) + len(prompt) + _THEORY_ANALYSIS_OUT_CHARS
        )
        result = _theory_mock_analyze_result(note)
        elapsed = time.time() - t0
        total_time += elapsed
        total_input_chars += len(text)

        title = result.get("title") or ""
        title_hit = any(kw in title for kw in note["expected_title_keywords"])
        cc = result.get("concept_count", 0)
        cc_min, cc_max = note["expected_concept_count_range"]
        cc_accurate = cc_min <= cc <= cc_max
        summary = result.get("summary") or ""
        summary_quality = (
            len(summary) >= 20
            and summary != note["content"][: len(summary)]
            and not summary.startswith(note["content"][:20])
        )

        results.append(
            {
                "note_id": note["id"],
                "title": title,
                "summary": summary,
                "title_relevant": title_hit,
                "concept_count": cc,
                "concept_count_accurate": cc_accurate,
                "summary_quality": summary_quality,
                "time_seconds": round(elapsed, 4),
            }
        )

    n = len(results)
    title_score = sum(1 for r in results if r["title_relevant"]) / n * 100
    concept_score = sum(1 for r in results if r["concept_count_accurate"]) / n * 100
    summary_score = sum(1 for r in results if r["summary_quality"]) / n * 100

    return {
        "analysis_quality": round((title_score + concept_score + summary_score) / 3, 1),
        "title_score": round(title_score, 1),
        "concept_score": round(concept_score, 1),
        "summary_score": round(summary_score, 1),
        "avg_time_seconds": round(total_time / n, 4),
        "total_input_chars": total_input_chars,
        "details": results,
        "theory_note": "mock 分析輸出，僅供流程／token proxy 測試",
    }


async def benchmark_connections_theory(
    analysis_details: list[dict] | None,
    token_stats: dict,
) -> dict:
    from app.config import settings

    threshold = float(settings.connection_similarity_threshold)
    analysis_lookup = {}
    if analysis_details:
        for detail in analysis_details:
            if detail.get("note_id"):
                analysis_lookup[detail["note_id"]] = detail

    for note in TEST_NOTES:
        parts = []
        info = analysis_lookup.get(note["id"], {})
        if info.get("title"):
            parts.append(str(info["title"]))
        if info.get("summary"):
            parts.append(str(info["summary"]))
        parts.append(note["content"])
        enriched = "\n".join(parts)
        token_stats["proxy"] = token_stats.get("proxy", 0) + len(enriched)

    embeddings_ok = {n["id"] for n in TEST_NOTES}

    true_positives = false_negatives = 0
    for id_a, id_b, reason in EXPECTED_CONNECTIONS:
        if id_a in embeddings_ok and id_b in embeddings_ok:
            sim = _theory_pair_sim(id_a, id_b)
            if sim >= threshold:
                true_positives += 1
            else:
                false_negatives += 1
                logger.info(
                    f"[theory] MISSED connection: {id_a}-{id_b} (sim={sim:.3f}): {reason}"
                )

    true_negatives = false_positives = 0
    for id_a, id_b, reason in EXPECTED_NON_CONNECTIONS:
        if id_a in embeddings_ok and id_b in embeddings_ok:
            sim = _theory_pair_sim(id_a, id_b)
            if sim < threshold:
                true_negatives += 1
            else:
                false_positives += 1
                logger.info(
                    f"[theory] FALSE connection: {id_a}-{id_b} (sim={sim:.3f}): {reason}"
                )

    total_expected = true_positives + false_negatives
    total_detected = true_positives + false_positives
    precision = (true_positives / total_detected * 100) if total_detected > 0 else 0
    recall = (true_positives / total_expected * 100) if total_expected > 0 else 0

    return {
        "connection_precision": round(precision, 1),
        "connection_recall": round(recall, 1),
        "threshold_used": threshold,
        "true_positives": true_positives,
        "false_positives": false_positives,
        "false_negatives": false_negatives,
        "true_negatives": true_negatives,
        "theory_note": "內建配對相似度，非 embedding API",
    }



async def benchmark_connector_llm_theory(token_stats: dict, id_to_blurb: dict[str, str]) -> None:
    from app.services.ai.llm_prompts import VERIFY_PROMPT

    pairs = [("test-1", "test-2"), ("test-3", "test-4"), ("test-1", "test-4")]
    for a, b in pairs:
        ta = (id_to_blurb.get(a) or "")[:500]
        tb = (id_to_blurb.get(b) or "")[:500]
        prompt = VERIFY_PROMPT.replace("{note_a}", ta).replace("{note_b}", tb)
        token_stats["proxy"] = (
            token_stats.get("proxy", 0) + len(prompt) + _THEORY_VERIFY_OUT_CHARS
        )


async def benchmark_draft_theory(token_stats: dict) -> dict:
    from app.config import settings
    from app.services.ai.llm_prompts import (
        DRAFT_GENERATION_PROMPT,
        _length_hints,
        _truncate_for_draft,
    )

    notes_data = [
        {"raw_content": n["content"], "processed_text": n["content"], "summary": None}
        for n in TEST_NOTES[:4]
    ]
    cap = min(len(notes_data), 72)
    notes_slice = notes_data[:cap]
    hints = _length_hints(len(notes_slice))
    body_cap = settings.draft_max_chars_per_note
    notes_text = "\n\n---\n\n".join(
        f"【筆記 {i+1}】{n.get('title', '')}\n"
        f"{_truncate_for_draft(n.get('raw_content') or n.get('processed_text') or n.get('summary', '') or '', body_cap)}"
        for i, n in enumerate(notes_slice)
    )
    prompt = DRAFT_GENERATION_PROMPT.replace("{notes_text}", notes_text)
    for k, v in hints.items():
        prompt = prompt.replace("{" + k + "}", str(v))
    est_out = min(_THEORY_DRAFT_OUT_CHARS, 600 + len(notes_text) // 2)
    token_stats["proxy"] = token_stats.get("proxy", 0) + len(prompt) + est_out

    lines = []
    for i, note in enumerate(TEST_NOTES[:4]):
        frag = note["content"].split("。")[0]
        if len(frag) < 12:
            frag = note["content"][:80]
        lines.append(f"## 主題{i + 1}\n{frag}。")
    content = "\n\n".join(lines)
    title = "多筆筆記概念整合（理論模式）"
    elapsed = 0.0

    has_title = bool(title) and len(title) > 5
    has_sections = content.count("## ") >= 2
    preserves_content = sum(
        1
        for note in TEST_NOTES[:4]
        if any(
            phrase in content
            for phrase in note["content"].split("。")[:2]
            if len(phrase) > 10
        )
    )
    content_preservation_rate = preserves_content / 4 * 100
    reasonable_length = 500 <= len(content) <= 10000
    is_chinese = sum(1 for c in title if "\u4e00" <= c <= "\u9fff") > len(title) * 0.3
    scores = [
        has_title * 20,
        has_sections * 20,
        content_preservation_rate * 0.3,
        reasonable_length * 15,
        is_chinese * 15,
    ]
    coherence = min(100, sum(scores))

    return {
        "draft_coherence": round(coherence, 1),
        "has_title": has_title,
        "title": title,
        "has_sections": has_sections,
        "content_length": len(content),
        "content_preservation_rate": round(content_preservation_rate, 1),
        "is_chinese": is_chinese,
        "time_seconds": round(elapsed, 2),
        "theory_note": "未呼叫草稿 API；coherence 為規則分數",
    }


async def run_full_benchmark(baseline_token_units: int | None = None) -> dict:
    "Run all benchmarks; baseline_token_units for token score; AUTORESEARCH_THEORY_MODE=1 skips external APIs."
    theory = is_theory_mode()
    logger.info("=" * 60)
    if theory:
        logger.info("AUTORESEARCH BENCHMARK — THEORY MODE（無 Anthropic／OpenAI 呼叫）")
    else:
        logger.info("AUTORESEARCH BENCHMARK — START")
    logger.info("=" * 60)

    start = time.time()
    token_stats = new_token_stats()

    if theory:
        analysis = await benchmark_analysis_theory(token_stats)
        connections = await benchmark_connections_theory(
            analysis_details=analysis.get("details"),
            token_stats=token_stats,
        )
    else:
        analysis = await benchmark_analysis(token_stats=token_stats)
        connections = await benchmark_connections(
            analysis_details=analysis.get("details"),
            token_stats=token_stats,
        )

    logger.info(f"Analysis quality: {analysis['analysis_quality']}/100")
    logger.info(f"Connection precision: {connections['connection_precision']}/100")
    logger.info(f"Connection recall: {connections['connection_recall']}/100")

    id_to_blurb: dict[str, str] = {}
    for row in analysis.get("details") or []:
        nid = row.get("note_id")
        if not nid:
            continue
        parts = []
        if row.get("title"):
            parts.append(str(row["title"]))
        if row.get("summary"):
            parts.append(str(row["summary"]))
        id_to_blurb[nid] = "\n".join(parts) if parts else ""
    for n in TEST_NOTES:
        if not id_to_blurb.get(n["id"]):
            id_to_blurb[n["id"]] = n["content"][:500]

    if theory:
        await benchmark_connector_llm_theory(token_stats, id_to_blurb)
    else:
        await benchmark_connector_llm(token_stats, id_to_blurb)

    if theory:
        draft = await benchmark_draft_theory(token_stats)
    else:
        draft = await benchmark_draft(token_stats=token_stats)

    logger.info(f"Draft coherence: {draft['draft_coherence']}/100")

    total_time = time.time() - start
    units = total_units(token_stats)

    q = quality_score_from_parts(
        float(analysis["analysis_quality"]),
        float(connections.get("connection_precision", 0)),
        float(connections.get("connection_recall", 0)),
        float(draft.get("draft_coherence", 0)),
    )
    composite, token_score = composite_from_quality_and_tokens(q, units, baseline_token_units)

    tokens_block = {
        "api_in": int(token_stats.get("api_in", 0)),
        "api_out": int(token_stats.get("api_out", 0)),
        "proxy_chars": int(token_stats.get("proxy", 0)),
        "total_units": int(units),
        "token_score": token_score,
    }

    result = {
        "composite_score": composite,
        "quality_score": round(q, 1),
        "theory_mode": theory,
        "tokens": tokens_block,
        "analysis": analysis,
        "connections": connections,
        "draft": draft,
        "total_time_seconds": round(total_time, 2),
    }

    logger.info(f"QUALITY SCORE: {q:.1f}/100 | TOKEN UNITS: {units} | TOKEN SCORE: {token_score}/100")
    logger.info(f"COMPOSITE SCORE: {composite:.1f}/100")
    logger.info(f"Total benchmark time: {total_time:.1f}s")
    logger.info("=" * 60)

    return result


# ─────────────────────────────────────────
# CLI Entry Point
# ─────────────────────────────────────────

if __name__ == "__main__":
    import argparse
    import sys

    parser = argparse.ArgumentParser(description="Autoresearch benchmark harness")
    parser.add_argument(
        "--theory",
        action="store_true",
        help="理論模式：不呼叫 Anthropic／OpenAI，僅依 prompt 字元與估計輸出累計 proxy",
    )
    args = parser.parse_args()
    if args.theory:
        os.environ["AUTORESEARCH_THEORY_MODE"] = "1"

    sys.path.insert(0, str(Path(__file__).parent.parent / "backend"))

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    result = asyncio.run(run_full_benchmark())

    # Save results
    results_dir = Path(__file__).parent / "results"
    results_dir.mkdir(exist_ok=True)

    timestamp = time.strftime("%Y%m%d_%H%M%S")
    result_file = results_dir / f"benchmark_{timestamp}.json"
    result_file.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nResults saved to: {result_file}")
    print(f"Theory mode: {result.get('theory_mode', False)}")
    print(f"Composite score: {result['composite_score']}/100")
    print(f"Token units: {result['tokens']['total_units']}")
