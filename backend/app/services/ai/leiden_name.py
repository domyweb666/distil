"""
Plan B 階段 3a：Leiden 領域 / 子題自動命名。

把 leiden_communities 裡 name=NULL 的領域 / 子題，抽幾則代表筆記丟給 LLM
命名（4–8 字繁中）。LLM 一律走統一入口 run_once（CLAUDE.md 風格鐵律 #2），
模型用便宜的 analyzer_model（Haiku）。

兩個歷史教訓已包進正式流程：
  1. 子題按 (domain_idx, subtopic_idx) 配對抽代表筆記與定名——子題是獨立
     分割、會橫跨多個領域，全域抽樣會讓名字只代表最大領域那塊
     （實例：(4,82) 內容是「時機 Kairos」，卻掛全域名「社羣演算法與輿論心理」）。
  2. 命名完自動跑 dedupe_names()：每群獨立命名（Haiku 看不到隔壁）必然偶發
     撞名，撞名群整批丟給 draft_model（Sonnet）對比重命名，逼出有區別的名字。

兩種呼叫都關 extended thinking（max_thinking_tokens=0，2026-11-09 實測）：命名一次
從 9～22 秒、約 1,300 token 變 2～3 秒、約 15 token；撞名重命名從 33～71 秒、2,000～4,700 token
變 5～6 秒、約 60 token，名字品質相當。關掉後 Haiku 偶爾只描述一兩則筆記、偶爾在名字後面吐
換行＋零寬字元，所以提示詞要求「概括多數筆記共同的主題」、回覆一律過 _clean_name。

只動 leiden_communities.name 一欄；不碰 assignment、不碰舊 cluster / draft。
"""
import asyncio
import logging
import re
from collections import defaultdict

import zhconv
from sqlalchemy import text

from app.config import settings
from app.db.session import AsyncSessionLocal
from app.services.ai.claude_code_client import run_once

logger = logging.getLogger(__name__)

_NAME_SEM: "asyncio.Semaphore | None" = None
SAMPLE_NOTES = 6
DEDUPE_SAMPLE_NOTES = 10  # 對比重命名要看得出群與群的差異，樣本多一點


def _sem() -> asyncio.Semaphore:
    global _NAME_SEM
    if _NAME_SEM is None:
        _NAME_SEM = asyncio.Semaphore(5)
    return _NAME_SEM


_ZERO_WIDTH = re.compile(r"[​-‏⁠﻿]")
_NAME_STRIP = " \t「」『』\"'*#：:"


def _clean_name(raw: str | None) -> str:
    """LLM 回的名字只取第一個非空行，去零寬字元、引號與 markdown 符號，轉台灣繁體。

    用 zh-tw 不用 zh-hant：zh-hant 會把「群」「峰」「吃」寫成「羣」「峯」「喫」，台灣不這樣寫。"""
    t = _ZERO_WIDTH.sub("", raw or "")
    line = next((ln.strip() for ln in t.splitlines() if ln.strip()), "")
    return zhconv.convert(line.strip(_NAME_STRIP), "zh-tw")[:100]


def _name_prompt(level: str, lines: list[str]) -> str:
    kind = "領域（較大的主題範疇）" if level == "domain" else "子題（領域底下的細分主題）"
    return (
        f"以下是同一{kind}的筆記摘要，請用 4–8 個繁體中文字（台灣用字）為此群命名。"
        "名稱要概括多數筆記共同的主題，不要只描述其中一兩則。"
        "只回傳名稱一行，不加任何說明。禁止使用簡體字，若素材含簡體請轉為繁體再命名：\n\n"
        + "\n".join(lines)
    )


def _parse_numbered_names(raw: str) -> dict[int, str]:
    """解析 LLM 回的 {"編號": "名稱"} 配對。

    run_once 回傳的 JSON 格式非決定性（有時單一 dict、有時逐行多物件、
    有時夾雜說明文字），裸 json.loads 會 Extra data 爆掉；
    直接 regex 抓數字鍵配對最穩。"""
    pairs = re.findall(r'"?(\d+)"?\s*:\s*"([^"]+)"', raw or "")
    return {int(k): _clean_name(v) for k, v in pairs}


async def _sample_lines(db, level: str, idx: int,
                        domain_idx: int | None, k: int) -> list[str]:
    """抽社群代表筆記（title + summary 前 100 字）。

    子題一律帶 domain_idx 限定配對；domain_idx=None 僅為舊全域列的相容路徑。"""
    if level == "subtopic" and domain_idx is not None:
        where = "la.subtopic_idx = :idx AND la.domain_idx = :d"
        params = {"idx": idx, "d": domain_idx, "k": k}
    elif level == "subtopic":
        where = "la.subtopic_idx = :idx"
        params = {"idx": idx, "k": k}
    else:
        where = "la.domain_idx = :idx"
        params = {"idx": idx, "k": k}
    rows = (await db.execute(text(f"""
        SELECT n.title, n.summary
        FROM leiden_assignments la
        JOIN notes n ON n.id = la.note_id
        WHERE {where}
        ORDER BY (la.source = 'leiden') DESC
        LIMIT :k
    """), params)).all()
    return [f"- {(t or '(untitled)')}: {(s or '')[:100]}" for t, s in rows]


def _update_name_sql(domain_idx: int | None) -> str:
    cond = ("AND domain_idx = :d" if domain_idx is not None
            else "AND domain_idx IS NULL")
    return f"UPDATE leiden_communities SET name = :nm WHERE level = :lv AND idx = :idx {cond}"


async def _name_one(level: str, idx: int, domain_idx: int | None = None) -> None:
    async with _sem():
        try:
            async with AsyncSessionLocal() as db:
                lines = await _sample_lines(db, level, idx, domain_idx, SAMPLE_NOTES)
                if not lines:
                    return

                raw = await run_once(_name_prompt(level, lines), model=settings.analyzer_model,
                                     max_tokens=32, max_thinking_tokens=0)
                name = _clean_name(raw)
                if not name:
                    return
                params = {"nm": name, "lv": level, "idx": idx}
                if domain_idx is not None:
                    params["d"] = domain_idx
                await db.execute(text(_update_name_sql(domain_idx)), params)
                await db.commit()
                logger.info("Leiden %s %s 命名: %s",
                            level, (domain_idx, idx) if level == "subtopic" else idx, name)
        except Exception as exc:
            logger.error("命名 %s %s/%s 失敗: %s", level, domain_idx, idx, exc)


async def _rename_group(level: str, old_name: str, members: list[dict]) -> dict[int, str]:
    """撞名群整批對比重命名。members 每項需含 idx / domain_idx / samples。

    回傳 {成員序位(1-based): 新名稱}，只含解析成功且群內不重複者。
    純 LLM + 解析，不碰 DB（好測）。"""
    kind = "領域" if level == "domain" else "子題"
    blocks = []
    for i, m in enumerate(members, start=1):
        blocks.append(f"=== 第 {i} 群 ===\n" + "\n".join(m["samples"]))
    prompt = (
        f"以下 {len(members)} 個{kind}群目前都被命名為「{old_name}」，太籠統、看不出差別。"
        "請仔細讀每一群的筆記，找出它們彼此的差異，為每一群各取一個 4-10 字的繁體中文（台灣用字）名稱，"
        "名稱要能反映這群跟其他群的區別，不可以再取成一樣或高度雷同。"
        '只回傳 JSON，格式 {"群編號": "名稱"}（群編號用上面的 1、2、3…），'
        "不要任何其他文字。禁止簡體字。\n\n"
        + "\n\n".join(blocks)
    )
    raw = await run_once(prompt, model=settings.draft_model,
                         max_tokens=max(300, 40 * len(members)), max_thinking_tokens=0)
    parsed = _parse_numbered_names(raw)
    # 只留：序位有效、名字非空、群內不互撞（撞的留舊名，下輪維護再重試）
    out: dict[int, str] = {}
    seen: set[str] = set()
    for pos in range(1, len(members) + 1):
        nm = (parsed.get(pos) or "").strip()
        if not nm or nm in seen:
            continue
        seen.add(nm)
        out[pos] = nm
    if not out:
        logger.warning("dedupe「%s」解析失敗，原始回應: %r", old_name, raw)
    return out


async def dedupe_names() -> int:
    """同名偵測 + 整群對比重命名（正式流程，命名後自動跑）。

    同一 level 內撞名的社群分組，每組帶各自的代表筆記丟 Sonnet 逼出有區別
    的名字。跨組殘留的撞名（模型偶發重取）留給下一輪維護收斂。
    回傳實際改名的社群數。"""
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(text(
            "SELECT level, idx, domain_idx, name FROM leiden_communities "
            "WHERE name IS NOT NULL"
        ))).all()

    groups: dict[tuple, list] = defaultdict(list)
    for lv, idx, d, nm in rows:
        groups[(lv, nm)].append((int(idx), None if d is None else int(d)))
    dup_groups = {k: sorted(v) for k, v in groups.items() if len(v) > 1}
    if not dup_groups:
        return 0

    renamed = 0
    for (level, old_name), keys in dup_groups.items():
        try:
            async with AsyncSessionLocal() as db:
                members = []
                for idx, d in keys:
                    samples = await _sample_lines(db, level, idx, d, DEDUPE_SAMPLE_NOTES)
                    members.append({"idx": idx, "domain_idx": d, "samples": samples})

            mapping = await _rename_group(level, old_name, members)

            async with AsyncSessionLocal() as db:
                for pos, new_name in mapping.items():
                    m = members[pos - 1]
                    params = {"nm": new_name, "lv": level, "idx": m["idx"]}
                    if m["domain_idx"] is not None:
                        params["d"] = m["domain_idx"]
                    await db.execute(text(_update_name_sql(m["domain_idx"])), params)
                    logger.info("Leiden dedupe %s %s: 「%s」→「%s」",
                                level, (m["domain_idx"], m["idx"]), old_name, new_name)
                    renamed += 1
                await db.commit()
        except Exception as exc:
            logger.error("dedupe「%s」(%s) 失敗: %s", old_name, level, exc)
    return renamed


async def name_all_communities(only_unnamed: bool = True, dedupe: bool = True) -> dict:
    """命名所有（或僅未命名的）領域 / 子題配對，完了預設接同名去重。

    回傳 {"named": 送去命名的社群數, "renamed_dupes": 因撞名被改名的社群數}。"""
    async with AsyncSessionLocal() as db:
        q = "SELECT level, idx, domain_idx FROM leiden_communities"
        if only_unnamed:
            q += " WHERE name IS NULL"
        rows = (await db.execute(text(q))).all()

    await asyncio.gather(*[
        _name_one(lv, int(idx), None if d is None else int(d))
        for lv, idx, d in rows
    ])

    renamed = await dedupe_names() if dedupe else 0
    return {"named": len(rows), "renamed_dupes": renamed}
