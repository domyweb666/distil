"""
Claude-powered article draft generation from a topic cluster.
"""
import logging
import re

from app.config import settings
from app.services.ai.claude_code_client import run_once, _record_llm_tokens, ClaudeUsageLimitError
from app.services.ai.llm_prompts import (
    DRAFT_GENERATION_PROMPT,
    GAP_ANALYSIS_PROMPT,
    CONTRADICTION_ANALYSIS_PROMPT,
    INSIGHT_ANALYSIS_PROMPT,
    CROSS_DOMAIN_INSIGHT_PROMPT,
    COMPILATION_PROMPT,
    MAX_NOTES_IN_PROMPT,
    _compilation_length_hints,
    _length_hints,
    _truncate_for_draft,
)

logger = logging.getLogger(__name__)


def _effective_body_cap(n_notes: int, per_note_cap: int, total_budget: int) -> int:
    """兩層字數預算：每篇上限 per_note_cap；n_notes × per_note_cap 超出
    total_budget 時按篇數攤薄（下限 500 字）。total_budget=0 表示不設限。"""
    if total_budget <= 0 or n_notes <= 0 or n_notes * per_note_cap <= total_budget:
        return per_note_cap
    return max(500, total_budget // n_notes)


# LLM 有時不寫文章，而是「對使用者說話」（要求補資料、道歉、能力聲明），
# 例：「我注意到您提供的筆記中有多個 Google Docs 連結。為了寫出…我需要看到…」。
# 這種輸出落庫後會以正常草稿的樣子混進列表（2026-07 實錄）。開頭是對話語氣
# 且沒有 H1 標題就判定為對話回覆，比照空輸出不落庫。
_REFUSAL_OPENERS = (
    "我注意到", "很抱歉", "抱歉", "對不起", "我無法", "我需要",
    "請提供", "請先", "您好", "你好，", "你好、",
)


def _looks_like_refusal(raw: str) -> bool:
    text = (raw or "").lstrip()
    if text.startswith("# "):
        return False
    return text.startswith(_REFUSAL_OPENERS)


def _extract_title_and_body(raw: str) -> tuple[str, str]:
    """從模型輸出取標題 + 乾淨正文，容錯 agent 模式殘留。

    常見三種雜訊：
      (a) 正文開頭就是 H1 標題（理想）→ 拿掉 H1 當標題；
      (b) H1 前有 agent 殘留（如「沒有寫檔權限，直接貼在對話裡。」）或分隔線 → 連同一起丟；
      (c) H1 後緊跟殘留水平分隔線（--- / ***）→ 去掉。
    抓開頭附近（前 8 行內）第一個 H1 當標題、其前所有內容丟掉；找不到近開頭 H1
    時保留全文、標題退回前 30 字。最後清掉開頭殘留的水平線與空白。
    舊版只砍「位置 0 的 H1」，(b)(c) 兩種會整段洩進正文（Leiden 大配對草稿實測踩到）。
    """
    text = (raw or "").strip()
    lines = text.split("\n")
    h1_idx = next((i for i, l in enumerate(lines) if l.startswith("# ")), None)
    if h1_idx is not None and h1_idx <= 8:
        title = lines[h1_idx].lstrip("#").strip() or "未命名草稿"
        body = "\n".join(lines[h1_idx + 1:])
    else:
        title = (text[:30].replace("\n", " ").strip() + "…") if text else "未命名草稿"
        body = text
    body = re.sub(r"^\s*(?:[-*_]{3,}[ \t]*\n+)+", "", body).strip()
    return title, body


async def generate_draft(
    notes: list[dict],
    token_stats: dict | None = None,
    *,
    model: str | None = None,
) -> dict | None:
    return await _generate_with_prompt(DRAFT_GENERATION_PROMPT, "Draft", notes, token_stats, model=model)


async def _generate_with_prompt(
    prompt_template: str,
    label: str,
    notes: list[dict],
    token_stats: dict | None = None,
    *,
    model: str | None = None,
) -> dict | None:
    """Shared generation logic for draft / gap / contradiction analysis.

    `model` overrides settings.draft_model (used by the small-cluster Haiku path).
    """
    cap = min(len(notes), MAX_NOTES_IN_PROMPT)
    notes_slice = notes[:cap]
    hints = _length_hints(
        len(notes_slice),
        word_cap=settings.draft_word_target_max,
        word_floor=settings.draft_word_target_min,
        auto=settings.draft_auto_length,
    )

    body_cap = _effective_body_cap(
        len(notes_slice), settings.draft_max_chars_per_note, settings.draft_total_chars_budget
    )
    notes_text = "\n\n---\n\n".join(
        f"【筆記 {i+1}】{n.get('title', '')}\n"
        f"{_truncate_for_draft(n.get('raw_content') or n.get('processed_text') or n.get('summary', '') or '', body_cap)}"
        for i, n in enumerate(notes_slice)
    )

    try:
        prompt = prompt_template.replace("{notes_text}", notes_text)
        for k, v in hints.items():
            prompt = prompt.replace("{" + k + "}", str(v))

        effective_model = model or settings.draft_model
        # 輸出上限跟著字數目標動態放大，否則 word_max 只是提示、實際會被 max_tokens 砍斷。
        # 繁中約 1 字 ≥ 1 token，抓 1.8 倍留餘裕；32000 是防暴衝的安全頂，非內容上限。
        max_out = min(32000, int(hints["word_max"] * 1.8) + 1200)
        content = await run_once(
            prompt,
            model=effective_model,
            tier="high",
            max_tokens=max_out,
            token_stats=token_stats,
        )
        # run_once 可能「沒拋例外但回空字串」（逾時、circuit breaker、CLI 空回應）。
        # 若不擋，_extract_title_and_body("") 會給出「未命名草稿」+ 空正文，
        # 呼叫端 `if not generated` 擋不到真值 dict，就落庫成空殼草稿。→ 回 None。
        if not (content or "").strip():
            logger.warning(
                "%s generation got empty output (notes_in_prompt=%d, model=%s) — 不落庫空殼",
                label, len(notes_slice), effective_model,
            )
            return None
        if _looks_like_refusal(content):
            logger.warning(
                "%s generation returned a conversational reply, not an article — 不落庫 (head=%r)",
                label, content[:80],
            )
            return None
        title, content = _extract_title_and_body(content)

        logger.info(
            "%s generated: %s (notes_in_prompt=%d, model=%s)",
            label, title, len(notes_slice), effective_model,
        )
        return {"title": title, "content": content}
    except (ClaudeUsageLimitError, TimeoutError) as exc:
        # 額度耗盡 / 逾時要往上拋，讓 worker 記進心跳（last_error）並對額度冷卻。
        # 吞成 None 的話，前台只看得到「永遠 running、草稿數不動」卻無從得知原因
        # （2026-07-08~11 額度耗盡三天查不到根因的主因）。呼叫端皆有 try/except 隔離。
        logger.error(f"{label} generation failed: {exc}")
        raise
    except Exception as exc:
        logger.error(f"{label} generation failed: {exc}")
        return None


async def generate_gap_analysis(
    notes: list[dict],
    token_stats: dict | None = None,
    *,
    model: str | None = None,
) -> dict | None:
    return await _generate_with_prompt(GAP_ANALYSIS_PROMPT, "Gap analysis", notes, token_stats, model=model)


async def generate_contradiction_analysis(
    notes: list[dict],
    token_stats: dict | None = None,
    *,
    model: str | None = None,
) -> dict | None:
    return await _generate_with_prompt(CONTRADICTION_ANALYSIS_PROMPT, "Contradiction analysis", notes, token_stats, model=model)


async def generate_insight_analysis(
    notes: list[dict],
    token_stats: dict | None = None,
    *,
    model: str | None = None,
) -> dict | None:
    return await _generate_with_prompt(INSIGHT_ANALYSIS_PROMPT, "Insight analysis", notes, token_stats, model=model)


async def generate_compilation(
    skeletons: list[dict],
    domain_name: str,
    token_stats: dict | None = None,
    *,
    model: str | None = None,
) -> dict | None:
    """領域綜述：把同一 Leiden 領域底下的多篇子題文章骨架合成一篇領域級長文。

    `skeletons` 是 list of {"title", "lead", "headings": [...]}（由 domain_synthesis
    抽好，只餵骨架不餵全文——素材已是蒸餾過的文章，綜述寫「跨篇主線」不重貼血肉）。
    """
    if len(skeletons) < 2:
        logger.warning("compilation: need ≥ 2 skeletons, got %d", len(skeletons))
        return None

    sections: list[str] = []
    for i, sk in enumerate(skeletons, 1):
        headings = " / ".join(h for h in sk.get("headings", []) if h) or "（無小標）"
        lead = (sk.get("lead") or "").strip()
        sections.append(f"【文章 {i}】《{sk.get('title') or '未命名'}》\n大綱：{headings}\n{lead}")
    articles_text = "\n\n---\n\n".join(sections)

    hints = _compilation_length_hints(
        len(skeletons),
        word_floor=settings.draft_word_target_min,
        word_cap=settings.draft_word_target_max,
    )

    try:
        prompt = COMPILATION_PROMPT.replace("{articles_text}", articles_text)
        prompt = prompt.replace("{domain_name}", domain_name or "（未命名領域）")
        prompt = prompt.replace("{article_count}", str(len(skeletons)))
        for k, v in hints.items():
            prompt = prompt.replace("{" + k + "}", str(v))

        effective_model = model or settings.draft_model
        max_out = min(32000, int(hints["word_max"] * 1.8) + 1200)
        content = await run_once(
            prompt,
            model=effective_model,
            tier="high",
            max_tokens=max_out,
            token_stats=token_stats,
        )
        if not (content or "").strip():
            logger.warning("Compilation got empty output (articles=%d, model=%s) — 不落庫空殼",
                           len(skeletons), effective_model)
            return None
        if _looks_like_refusal(content):
            logger.warning("Compilation returned a conversational reply, not an article — 不落庫 (head=%r)",
                           content[:80])
            return None
        title, content = _extract_title_and_body(content)
        logger.info("Compilation generated: %s (articles=%d, model=%s)",
                    title, len(skeletons), effective_model)
        return {"title": title, "content": content}
    except (ClaudeUsageLimitError, TimeoutError) as exc:
        logger.error(f"Compilation generation failed: {exc}")
        raise
    except Exception as exc:
        logger.error(f"Compilation generation failed: {exc}")
        return None


async def generate_cross_domain_insight(
    domains: list[dict],
    token_stats: dict | None = None,
    *,
    model: str | None = None,
) -> dict | None:
    """跨叢集抽象連結。

    `domains` 是 list of {"code": "A", "name": "叢集名", "notes": [...]}，按字母排序。
    每個 note 是 {title, summary/processed_text/raw_content, id}。
    回傳 {"title", "content", "flat_notes"}，flat_notes 是線性化的 note list（附
    domain_code / local_idx），供來源區塊使用。
    """
    total_note_count = sum(len(d.get("notes", [])) for d in domains)
    body_cap = _effective_body_cap(
        total_note_count, settings.draft_max_chars_per_note, settings.draft_total_chars_budget
    )

    # 線性化 + 編號
    flat_notes: list[dict] = []
    sections: list[str] = []
    linear_idx = 0
    for d in domains:
        code = d["code"]
        name = d.get("name") or "(未命名)"
        notes = d.get("notes", [])
        if not notes:
            continue
        block_lines = [f"### 領域 {code}：{name}"]
        for n in notes:
            linear_idx += 1
            body = _truncate_for_draft(
                n.get("raw_content") or n.get("processed_text") or n.get("summary") or "",
                body_cap,
            )
            title = (n.get("title") or "").strip()
            block_lines.append(f"[{linear_idx}] 【{name}】{title}\n{body}")
            flat_notes.append({
                **n,
                "domain_code": code,
                "domain_name": name,
                "linear_idx": linear_idx,
            })
        sections.append("\n\n".join(block_lines))

    if len(flat_notes) < 2 or len([d for d in domains if d.get("notes")]) < 2:
        logger.warning("cross_domain_insight: need ≥ 2 domains with notes, got flat=%d", len(flat_notes))
        return None

    notes_text = "\n\n---\n\n".join(sections)
    hints = _length_hints(
        len(flat_notes),
        word_cap=settings.draft_word_target_max,
        word_floor=settings.draft_word_target_min,
    )
    domain_count = len([d for d in domains if d.get("notes")])

    try:
        prompt = CROSS_DOMAIN_INSIGHT_PROMPT.replace("{notes_text}", notes_text)
        prompt = prompt.replace("{domain_count}", str(domain_count))
        for k, v in hints.items():
            prompt = prompt.replace("{" + k + "}", str(v))

        effective_model = model or settings.draft_model
        # 輸出上限跟著字數目標動態放大，否則 word_max 只是提示、實際會被 max_tokens 砍斷。
        # 繁中約 1 字 ≥ 1 token，抓 1.8 倍留餘裕；32000 是防暴衝的安全頂，非內容上限。
        max_out = min(32000, int(hints["word_max"] * 1.8) + 1200)
        content = await run_once(
            prompt,
            model=effective_model,
            tier="high",
            max_tokens=max_out,
            token_stats=token_stats,
        )
        # run_once 可能「沒拋例外但回空字串」（逾時、circuit breaker、CLI 空回應）。
        # 若不擋，_extract_title_and_body("") 會給出「未命名草稿」+ 空正文，
        # 呼叫端 `if not generated` 擋不到真值 dict，就落庫成空殼草稿。→ 回 None。
        if not (content or "").strip():
            logger.warning(
                "Cross-domain insight got empty output (notes=%d, model=%s) — 不落庫空殼",
                len(flat_notes), effective_model,
            )
            return None
        if _looks_like_refusal(content):
            logger.warning(
                "Cross-domain insight returned a conversational reply, not an article — 不落庫 (head=%r)",
                content[:80],
            )
            return None
        title, content = _extract_title_and_body(content)

        logger.info(
            "Cross-domain insight generated: %s (domains=%d, notes=%d, model=%s)",
            title, domain_count, len(flat_notes), effective_model,
        )
        return {"title": title, "content": content, "flat_notes": flat_notes}
    except (ClaudeUsageLimitError, TimeoutError):
        # 額度耗盡 / 逾時要往上拋，讓 backfill → _guarded 設 usage_limited、觸發冷卻，
        # 不要吞成 None（否則回到 2026-07-08「每輪白燒、前台顯示正常」的舊病）。
        raise
    except Exception as exc:
        logger.error(f"Cross-domain insight generation failed: {exc}")
        return None
