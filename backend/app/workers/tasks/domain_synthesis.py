"""
階層式綜述（Hierarchical Synthesis）：把同一 Leiden 領域底下的多篇子題文章
合成一篇「領域綜述」（draft_type='compilation'）。設計見 docs/design_hierarchical_synthesis.md。

核心想法：底層子題文章是已蒸餾的素材，往上合成的是「跨篇主線」，所以能長而不注水。
素材只餵骨架（標題 + lead + 小標大綱），不餵全文——模型看的是各篇在講什麼，
不會陷在細節裡重述，也天然避免綜述跟子題文章大段重複。

過期偵測（staleness）：綜述的 meta 記來源文章的 (draft_id, updated_at) 指紋。
子題文章重生 / 新增 / 刪除後指紋對不上 → 判定過期，前端顯示「可重新生成」。
因為錨定的是真實 draft row（不是易漂移的 Leiden 編號），重建聚類後也只會
乾淨地判定過期、不會靜默失效。
"""
import hashlib
import json
import logging
import re

from sqlalchemy import select, text

from app.db.session import AsyncSessionLocal

logger = logging.getLogger(__name__)

_SUB_MARKER_RE = re.compile(r"^leiden-(\d+)-sub-(\d+)$")
# 與 api/v1/drafts.py 的 _SOURCES_MD_RE 對齊：把自動附加的「來源筆記」區塊切掉再抽骨架
_SOURCES_MD_RE = re.compile(r"\n---\s*\n+\s*##\s*來源筆記\s*\n", re.IGNORECASE)
_LEAD_MAX_CHARS = 300  # 骨架 lead 上限：只要讓綜述知道這篇的開場論點，不是餵內文


def compilation_marker(domain_idx: int) -> str:
    return f"leiden-{domain_idx}-compilation"


def _strip_sources(content: str) -> str:
    m = _SOURCES_MD_RE.search(content or "")
    return content[: m.start()] if m else (content or "")


def extract_skeleton(title: str | None, content: str | None) -> dict:
    """從子題文章抽骨架：標題 + lead（第一個小標前的首段文字）+ 所有 ## 小標。

    純字串處理、零 LLM 成本（設計文件 §4 的方案 a）。"""
    body = _strip_sources(content or "")
    headings: list[str] = []
    lead_lines: list[str] = []
    lead_done = False
    for line in body.split("\n"):
        stripped = line.strip()
        if stripped.startswith("## "):
            headings.append(stripped[3:].strip())
            lead_done = True
            continue
        if lead_done or not stripped or stripped.startswith("#"):
            continue
        if sum(len(x) for x in lead_lines) < _LEAD_MAX_CHARS:
            lead_lines.append(stripped)
    lead = " ".join(lead_lines)[:_LEAD_MAX_CHARS]
    return {"title": (title or "").strip() or "未命名", "lead": lead, "headings": headings}


def source_fingerprint(sources: list[tuple[str, str]]) -> str:
    """來源文章指紋：sorted (draft_id, updated_at) 的 sha256。任何一篇重生
    （updated_at 變）、新增、刪除都會讓指紋改變。"""
    payload = json.dumps(sorted((str(i), str(u)) for i, u in sources), ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


async def _leiden_articles_by_domain(db, with_content: bool = False) -> dict[int, list]:
    """domain_idx -> 該領域的子題文章（Leiden article、未歸檔）。

    歸檔稿（被新文讓位的舊稿）不當素材，避免綜述吃到近重複的兩個版本。
    with_content=False 時不載 content 欄（stale 計算被前端輪詢放大，只需要
    id/updated_at/cluster_ids；載全文一次就是幾十萬字元）。"""
    from sqlalchemy.orm import load_only
    from app.models.draft import Draft
    stmt = (
        select(Draft)
        .where(Draft.cluster_id.is_(None))
        .where(Draft.cluster_ids.isnot(None))
        .where(Draft.draft_type == "article")
        .where(Draft.status != "archived")
    )
    if not with_content:
        stmt = stmt.options(load_only(
            Draft.id, Draft.title, Draft.status, Draft.draft_type,
            Draft.cluster_ids, Draft.updated_at, Draft.created_at,
        ))
    rows = (await db.execute(stmt)).scalars().all()
    out: dict[int, list] = {}
    for d in rows:
        for cid in (d.cluster_ids or []):
            m = _SUB_MARKER_RE.match(str(cid))
            if m:
                out.setdefault(int(m.group(1)), []).append(d)
                break
    return out


async def _domain_names(db) -> dict[int, str]:
    rows = (await db.execute(text(
        "SELECT idx, name FROM leiden_communities WHERE level = 'domain'"
    ))).all()
    return {int(i): (n or "") for i, n in rows}


async def _existing_compilations(db) -> dict[int, object]:
    """domain_idx -> 最新一篇 compilation draft（meta.domain_idx 定址）。

    排除 archived：讓位歸檔或使用者歸檔的舊綜述不是「現任」——否則使用者
    歸檔最新綜述後指紋未變會被 up_to_date 擋住重生、刪掉最新後舊稿又復活。"""
    from app.models.draft import Draft
    rows = (await db.execute(
        select(Draft)
        .where(Draft.cluster_id.is_(None))
        .where(Draft.draft_type == "compilation")
        .where(Draft.status != "archived")
        .where(Draft.meta.isnot(None))
        .order_by(Draft.created_at)
    )).scalars().all()
    out: dict[int, object] = {}
    for d in rows:  # created_at 升冪 → 後蓋前，留最新
        meta = d.meta or {}
        if isinstance(meta.get("domain_idx"), int):
            out[meta["domain_idx"]] = d
    return out


async def compilation_status() -> list[dict]:
    """每個「有子題文章」領域的綜述現況（唯讀，給前端入口與 stale 徽章用）。"""
    from app.config import settings
    min_articles = settings.compilation_min_articles
    async with AsyncSessionLocal() as db:
        by_domain = await _leiden_articles_by_domain(db)
        names = await _domain_names(db)
        existing = await _existing_compilations(db)

    out: list[dict] = []
    for d_idx, articles in sorted(by_domain.items(), key=lambda kv: -len(kv[1])):
        fp = source_fingerprint([(a.id, a.updated_at) for a in articles])
        comp = existing.get(d_idx)
        is_stale = bool(comp) and (comp.meta or {}).get("fingerprint") != fp
        out.append({
            "domain_idx": d_idx,
            "domain_name": names.get(d_idx, ""),
            "article_count": len(articles),
            "eligible": len(articles) >= min_articles,
            "compilation_draft_id": str(comp.id) if comp else None,
            "is_stale": is_stale,
        })
    return out


async def stale_map_for_drafts() -> dict[str, bool]:
    """compilation draft id -> 是否過期。給草稿清單批次標 is_stale 用（一次算完）。"""
    async with AsyncSessionLocal() as db:
        by_domain = await _leiden_articles_by_domain(db)
        existing = await _existing_compilations(db)
    out: dict[str, bool] = {}
    for d_idx, comp in existing.items():
        articles = by_domain.get(d_idx, [])
        fp = source_fingerprint([(a.id, a.updated_at) for a in articles])
        out[str(comp.id)] = (comp.meta or {}).get("fingerprint") != fp
    return out


# 正在合成中的領域（防同一領域被並發重複合成；與 leiden_draft 的認領機制同款）
_INFLIGHT_COMPILATIONS: set[int] = set()


async def generate_compilation_for_domain(domain_idx: int, dry_run: bool = False) -> dict:
    """為單一領域合成領域綜述。素材不足門檻回報 skipped；已有未過期綜述也 skipped。

    重生（來源已變）時直接生新的一篇，舊綜述自動歸檔讓位。"""
    from app.config import settings
    from app.services.ai.draft_generator import generate_compilation as ai_generate
    from app.services.token_tracker import token_tracker
    from app.workers.tasks.leiden_draft import _save_draft

    async with AsyncSessionLocal() as db:
        # 先不載全文：判門檻/指紋只需要 id/updated_at/title。過去這裡 with_content=True
        # 會把「所有領域」的文章全文載進來（幾十萬字元）只為了用其中一個領域，
        # dry_run 預覽也走同一條（2026-07-11 收斂為兩段式：確定要生成才載目標領域全文）。
        by_domain = await _leiden_articles_by_domain(db)
        names = await _domain_names(db)
        existing = await _existing_compilations(db)

    articles = by_domain.get(domain_idx, [])
    name = names.get(domain_idx, "")
    base = {"domain_idx": domain_idx, "domain_name": name, "articles": len(articles)}

    if len(articles) < settings.compilation_min_articles:
        return {**base, "generated": False,
                "skipped": f"articles<{settings.compilation_min_articles}"}

    fp = source_fingerprint([(a.id, a.updated_at) for a in articles])
    comp = existing.get(domain_idx)
    if comp and (comp.meta or {}).get("fingerprint") == fp:
        return {**base, "generated": False, "skipped": "up_to_date",
                "compilation_draft_id": str(comp.id)}
    if dry_run:
        return {**base, "generated": False, "dry_run": True,
                "stale": bool(comp)}

    if domain_idx in _INFLIGHT_COMPILATIONS:
        return {**base, "generated": False, "skipped": "inflight"}
    _INFLIGHT_COMPILATIONS.add(domain_idx)
    try:
        from app.workers.queue_manager import mark_topic_generating, clear_topic_generating
        gen_key = compilation_marker(domain_idx)
        mark_topic_generating(gen_key, f"領域綜述：{name or domain_idx}")
        try:
            # 確定要生成了，才只載這個領域這批文章的全文（骨架需要），保序不動指紋
            from app.models.draft import Draft as _Draft
            id_order = [a.id for a in articles]
            async with AsyncSessionLocal() as _db:
                full_rows = (await _db.execute(
                    select(_Draft).where(_Draft.id.in_(id_order))
                )).scalars().all()
            _by_id = {r.id: r for r in full_rows}
            articles = [_by_id[i] for i in id_order if i in _by_id]
            skeletons = [extract_skeleton(a.title, a.content) for a in articles]
            stats: dict = {}
            generated = await ai_generate(skeletons, name, token_stats=stats,
                                          model=settings.draft_model)
            if stats:
                token_tracker.record("draft", stats)
            if not generated:
                return {**base, "generated": False, "error": "empty_output"}

            source_lines = ["---", "", "## 來源文章", ""]
            source_lines += [f"{i}. 《{(a.title or '未命名')}》" for i, a in enumerate(articles, 1)]
            draft_id = await _save_draft(
                title=generated["title"],
                content=generated["content"] + "\n\n" + "\n".join(source_lines),
                draft_type="compilation",
                cluster_ids=[gen_key],
                meta={
                    "domain_idx": domain_idx,
                    "domain_name": name,
                    "source_draft_ids": [str(a.id) for a in articles],
                    "fingerprint": fp,
                },
            )
            # 舊綜述讓位歸檔（只動機生稿；使用者編輯過的不碰）
            if comp is not None and comp.status == "generated":
                from app.models.draft import Draft
                async with AsyncSessionLocal() as db:
                    old = await db.get(Draft, comp.id)
                    if old is not None and old.status == "generated":
                        old.status = "archived"
                        await db.commit()
            logger.info("領域綜述生成：%s（domain=%s, 來源 %d 篇）",
                        generated["title"], domain_idx, len(articles))
            return {**base, "generated": True, "title": generated["title"],
                    "draft_id": draft_id}
        finally:
            clear_topic_generating(gen_key)
    finally:
        _INFLIGHT_COMPILATIONS.discard(domain_idx)


async def pick_next_domain(exclude: set[int] | None = None) -> int | None:
    """挑最值得合成的領域：達門檻且（沒綜述 or 已過期）者中，子題文章最多的。

    `exclude`：還沒完工的領域（文章或真實分析待生）——自動排程傳入，
    避免對還在長的領域早合綜述、來源一變馬上過期又要重燒。
    """
    status = await compilation_status()
    skip = exclude or set()
    cands = [s for s in status
             if s["domain_idx"] not in skip
             and s["eligible"] and (not s["compilation_draft_id"] or s["is_stale"])]
    if not cands:
        return None
    return max(cands, key=lambda s: s["article_count"])["domain_idx"]
