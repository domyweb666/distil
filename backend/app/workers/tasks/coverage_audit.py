"""領域覆蓋盤點：讓 Claude 從外部視角判斷『這個領域還缺哪些面向是使用者完全沒筆記的』。

on-demand 觸發（仿 learning_path），結果存進 SuperCluster.coverage_report。
"""
import json
import logging
from datetime import datetime

logger = logging.getLogger(__name__)


def _parse_coverage_json(raw: str) -> dict | None:
    """純函式：把 Claude 回傳的文字解析成覆蓋盤點 dict。

    預期格式：{"summary": str, "covered": [str], "missing": [{"topic": str, "why": str}]}
    解析失敗回 None。會自動去除 ```json 圍欄。
    """
    if not raw:
        return None
    text = raw.strip()
    if text.startswith("```"):
        text = "\n".join(text.split("\n")[1:])
        text = text.rstrip("`").strip()
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, AttributeError):
        return None
    if not isinstance(data, dict):
        return None

    summary = str(data.get("summary", "")).strip()
    covered = [str(x).strip() for x in (data.get("covered") or []) if str(x).strip()]
    missing: list[dict] = []
    for m in (data.get("missing") or []):
        if isinstance(m, dict):
            topic = str(m.get("topic", "")).strip()
            why = str(m.get("why", "")).strip()
            if topic:
                missing.append({"topic": topic, "why": why})
        elif str(m).strip():
            missing.append({"topic": str(m).strip(), "why": ""})

    if not summary and not covered and not missing:
        return None
    return {"summary": summary, "covered": covered, "missing": missing}


async def generate_coverage_audit(supercluster_id: str) -> None:
    try:
        await _generate_coverage_audit(supercluster_id)
    except Exception as exc:
        logger.error("generate_coverage_audit failed for %s: %s", supercluster_id[:8], exc)


async def _generate_coverage_audit(supercluster_id: str) -> None:
    from app.db.session import AsyncSessionLocal
    from app.models.supercluster import SuperCluster
    from app.models.cluster import TopicCluster
    from app.services.ai.claude_code_client import run_once
    from app.config import settings
    from sqlalchemy import select

    async with AsyncSessionLocal() as db:
        sc = (
            await db.execute(select(SuperCluster).where(SuperCluster.id == supercluster_id))
        ).scalar_one_or_none()
        if not sc:
            return

        # 取此領域底下【已命名】子叢集當作「已涵蓋的子題」清單
        named = (
            await db.execute(
                select(TopicCluster.name)
                .where(TopicCluster.supercluster_id == supercluster_id)
                .where(TopicCluster.name.isnot(None))
                .order_by(TopicCluster.concept_score.desc())
                .limit(60)
            )
        ).scalars().all()

        covered_text = "\n".join(f"- {n}" for n in named if n)
        if not covered_text:
            logger.info("coverage_audit: no named clusters for sc=%s", supercluster_id[:8])
            from app.services.notifications import notification_manager
            await notification_manager.broadcast({
                "type": "coverage_audit_skipped",
                "supercluster_id": supercluster_id,
                "reason": "no_named_clusters",
            })
            return

        domain_label = sc.name or "（未命名領域）"
        prompt = (
            f"我正在整理「{domain_label}」這個知識領域。以下是我目前已經有筆記、"
            "已經涵蓋到的子題：\n\n"
            f"{covered_text}\n\n"
            "請以一個熟悉這個領域的人的視角，判斷我這個領域『講透了沒』。具體做兩件事：\n"
            "1. 用 2-3 句說明我目前的涵蓋大致到什麼程度、整體偏向哪一塊。\n"
            "2. 列出這個主題在實務上通常還會包含、但我上面清單裡【完全沒出現】的重要面向"
            "（只列真正的缺口，不要硬湊；每個缺口附一句為什麼重要）。\n\n"
            "請用繁體中文，並以 JSON 格式回傳，格式如下：\n"
            '{"summary": "整體涵蓋程度的說明", '
            '"covered": ["我已經涵蓋的大方向1", "大方向2"], '
            '"missing": [{"topic": "缺的面向", "why": "為什麼重要"}]}\n\n'
            "只回傳 JSON，不要有額外說明。"
        )

        raw = await run_once(prompt, model=settings.coverage_audit_model, max_tokens=2048)
        report = _parse_coverage_json(raw or "")
        if report is None:
            logger.warning("coverage_audit: parse failed for sc=%s", supercluster_id[:8])
            return

        sc.coverage_report = report
        sc.coverage_generated_at = datetime.utcnow().isoformat()
        await db.commit()
        logger.info(
            "coverage_audit: sc=%s covered=%d missing=%d",
            supercluster_id[:8], len(report["covered"]), len(report["missing"]),
        )

        from app.services.notifications import notification_manager
        await notification_manager.broadcast({
            "type": "coverage_audit_ready",
            "supercluster_id": supercluster_id,
            "missing_count": len(report["missing"]),
        })
