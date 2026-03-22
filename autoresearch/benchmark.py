"""
AI NOTE Autoresearch — Evaluation Harness

This file is IMMUTABLE. The autoresearch agent cannot modify it.
It measures the quality of AI NOTE's analysis, connections, and drafts.
"""
import asyncio
import json
import time
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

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

async def benchmark_analysis() -> dict:
    """Test the analyzer on the test dataset. Returns quality scores."""
    from app.services.ai.analyzer import analyze_note

    results = []
    total_time = 0
    total_input_chars = 0

    for note in TEST_NOTES:
        start = time.time()
        result = await analyze_note(note["content"])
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


async def benchmark_connections() -> dict:
    """Test connection detection quality."""
    from app.services.ai.embedder import generate_embedding

    # Generate embeddings for all test notes
    embeddings = {}
    for note in TEST_NOTES:
        emb = await generate_embedding(note["content"])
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


async def benchmark_draft() -> dict:
    """Test draft generation quality."""
    from app.services.ai.draft_generator import generate_draft

    # Use first 4 test notes as input
    notes_data = [
        {"raw_content": n["content"], "processed_text": n["content"], "summary": None}
        for n in TEST_NOTES[:4]
    ]

    start = time.time()
    result = await generate_draft(notes_data)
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


async def run_full_benchmark() -> dict:
    """Run all benchmarks and return aggregated results."""
    logger.info("=" * 60)
    logger.info("AUTORESEARCH BENCHMARK — START")
    logger.info("=" * 60)

    start = time.time()

    analysis = await benchmark_analysis()
    logger.info(f"Analysis quality: {analysis['analysis_quality']}/100")

    connections = await benchmark_connections()
    logger.info(f"Connection precision: {connections['connection_precision']}/100")
    logger.info(f"Connection recall: {connections['connection_recall']}/100")

    draft = await benchmark_draft()
    logger.info(f"Draft coherence: {draft['draft_coherence']}/100")

    total_time = time.time() - start

    # Composite score (weighted)
    composite = (
        analysis["analysis_quality"] * 0.3
        + connections.get("connection_precision", 0) * 0.25
        + connections.get("connection_recall", 0) * 0.15
        + draft["draft_coherence"] * 0.3
    )

    result = {
        "composite_score": round(composite, 1),
        "analysis": analysis,
        "connections": connections,
        "draft": draft,
        "total_time_seconds": round(total_time, 2),
    }

    logger.info(f"COMPOSITE SCORE: {composite:.1f}/100")
    logger.info(f"Total benchmark time: {total_time:.1f}s")
    logger.info("=" * 60)

    return result


# ─────────────────────────────────────────
# CLI Entry Point
# ─────────────────────────────────────────

if __name__ == "__main__":
    import sys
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
    print(f"Composite score: {result['composite_score']}/100")
