"""
AI NOTE Autoresearch — Autonomous Optimization Loop

Inspired by Karpathy's autoresearch pattern:
  1. Read program.md goals + current codebase
  2. AI proposes ONE targeted change
  3. Git commit the change
  4. Run benchmark to measure impact
  5. Keep if improved, revert if worse
  6. Repeat

Usage:
  cd "E:\\AI NOTE"
  python autoresearch/run.py [--max-iterations 30]

  **全真 benchmark（會呼叫 Anthropic／OpenAI，與 production 一致）：** 請勿加 `--theory`。
  **理論 benchmark（僅 proxy 字元、不扣外部 API）：** 加 `--theory`。

Requirements:
  - Backend must NOT be running (benchmark runs its own async loop)
  - Anthropic + OpenAI API keys must be set in ~/.ainote/config.json
  - 啟動時會建立 Git 分支 backup/autoresearch-<時間戳>（僅備份最後一次 commit）；未提交變更會先自動 commit
"""
import asyncio
import json
import logging
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

# Add backend and autoresearch to path
sys.path.insert(0, str(Path(__file__).parent.parent / "backend"))
sys.path.insert(0, str(Path(__file__).parent))

# Fix Windows console encoding — must be before any logging
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    datefmt="%H:%M:%S",
    handlers=[logging.StreamHandler(stream=sys.stdout)],
)
logger = logging.getLogger("autoresearch")

# Suppress noisy loggers
for name in ["httpcore", "httpx", "openai", "anthropic"]:
    logging.getLogger(name).setLevel(logging.WARNING)

# ─────────────────────────────────────────
# Configuration
# ─────────────────────────────────────────

REPO_ROOT = Path(__file__).parent.parent
PROGRAM_FILE = Path(__file__).parent / "program.md"
RESULTS_DIR = Path(__file__).parent / "results"
RESULTS_DIR.mkdir(exist_ok=True)

# Files the agent is allowed to modify
MODIFIABLE_FILES = [
    "backend/app/services/ai/llm_prompts.py",
    "backend/app/services/ai/analyzer.py",
    "backend/app/services/ai/connector.py",
    "backend/app/services/ai/draft_generator.py",
    "backend/app/services/ai/threshold.py",
    "backend/app/workers/tasks/process_note.py",
    "backend/app/config.py",
    "backend/app/services/vector_search.py",
]

EXPERIMENT_LOG = Path(__file__).parent / "experiment_log.jsonl"


# ─────────────────────────────────────────
# Git Helpers
# ─────────────────────────────────────────

def git(cmd: str) -> str:
    """Run a git command and return stdout. Safe on Windows."""
    try:
        result = subprocess.run(
            ["git"] + cmd.split(),
            cwd=str(REPO_ROOT),
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        return (result.stdout or "").strip()
    except Exception as exc:
        logger.warning(f"git command failed: git {cmd} -> {exc}")
        return ""


def git_is_clean() -> bool:
    return git("status --porcelain") == ""


def git_commit(message: str):
    """Commit all changes with a safe message."""
    # Sanitize message for command line safety
    safe_msg = "".join(
        c for c in message if c.isalnum() or c in " .,;:!?-_()/'="
    )[:80] or "autoresearch change"
    git("add -A")
    # Use subprocess directly to avoid shell escaping issues
    try:
        subprocess.run(
            ["git", "commit", "-m", safe_msg],
            cwd=str(REPO_ROOT),
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
    except Exception as exc:
        logger.warning(f"git commit failed: {exc}")


def git_revert_last():
    git("reset --hard HEAD~1")


def git_current_hash() -> str:
    return git("rev-parse --short HEAD") or "unknown"


def git_create_backup_branch() -> str:
    """在 Autoresearch 開始前建立備份分支（指向目前 HEAD 最後一次 commit）。"""
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    name = f"backup/autoresearch-{ts}"
    git(f"branch {name} HEAD")
    return name


# ─────────────────────────────────────────
# Read Modifiable Files
# ─────────────────────────────────────────

def read_modifiable_files() -> str:
    """Read all modifiable files into a single string for the agent."""
    parts = []
    for rel_path in MODIFIABLE_FILES:
        full_path = REPO_ROOT / rel_path
        if full_path.exists():
            content = full_path.read_text(encoding="utf-8")
            parts.append(f"### {rel_path}\n```python\n{content}\n```")
    return "\n\n".join(parts)


# ─────────────────────────────────────────
# Agent: Propose a Change
# ─────────────────────────────────────────

async def propose_change(
    program: str,
    code: str,
    history: list[dict],
    baseline_score: float,
    baseline_token_units: int,
    baseline_draft: float,
    baseline_analysis: float,
) -> dict | None:
    """Ask Claude to propose ONE change to improve the system (品質 + 降 token)。"""
    import anthropic
    from app.config import settings

    client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)

    history_text = ""
    if history:
        history_text = "\n\n## Previous Experiments\n"
        for h in history[-10:]:  # Last 10 experiments
            status = "KEPT" if h.get("kept") else "REVERTED"
            delta = h.get("delta")
            delta_str = f"{delta:+.1f}" if isinstance(delta, (int, float)) else "?"
            score = h.get("score", "?")
            history_text += f"- [{status}] {h.get('hypothesis', '?')} -> score {score} (delta {delta_str})\n"

    prompt = f"""You are an autoresearch agent optimizing the AI NOTE application.

## Program (Your Goals)
{program}

## Current Baselines (benchmark)
- Composite score: {baseline_score:.1f}/100
- Token units (lower is better): {baseline_token_units}
- Draft coherence (do NOT drop more than ~5 vs this): {baseline_draft:.1f}/100
- Analysis quality (do NOT drop more than ~5 vs this): {baseline_analysis:.1f}/100

## Current Code
{code}
{history_text}

## Your Task
Propose exactly ONE small, targeted change. **Primary goal:** reduce total token units (shorter prompts, lower max_tokens where safe, fewer redundant instructions) **without** hurting draft coherence or analysis quality beyond the floors above.

Respond with a JSON object:
{{
  "hypothesis": "<one sentence describing what you're testing>",
  "file": "<relative path of the file to modify>",
  "old_code": "<exact string to find and replace — must match the file exactly>",
  "new_code": "<replacement string>",
  "expected_impact": "<e.g. fewer input tokens on analyzer / connector / draft; which metric>"
}}

Rules:
- Only modify files listed in the program
- Make ONE change at a time (isolate variables)
- old_code must be an EXACT substring of the current file
- Keep changes small and testable
- **Do NOT change any LLM model ID** (no edits to settings.analyzer_model / connector_model / draft_model defaults or literals; keep model=settings.* as-is)
- Prefer architecture: shorter prompts, lower max_tokens, shorter snippets sent to verify, fewer candidates, truncation — not model switching
- All text output must be in Traditional Chinese
- If you can't think of a good change, return {{"skip": true, "reason": "..."}}

Respond with ONLY the JSON object."""

    try:
        message = await client.messages.create(
            model="claude-sonnet-4-5",
            max_tokens=2048,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = message.content[0].text.strip()

        # Extract JSON
        start = raw.find("{")
        end = raw.rfind("}") + 1
        if start == -1 or end <= start:
            logger.warning(f"No JSON in agent response: {raw[:200]}")
            return None

        return json.loads(raw[start:end])
    except Exception as exc:
        logger.error(f"Agent proposal failed: {exc}")
        return None


# ─────────────────────────────────────────
# Apply Change
# ─────────────────────────────────────────

def apply_change(change: dict) -> bool:
    """Apply the proposed change to the codebase."""
    file_rel = change.get("file", "")
    file_path = REPO_ROOT / file_rel
    if not file_path.exists():
        logger.error(f"File not found: {file_rel}")
        return False

    # Security check: only allow modifiable files
    if file_rel not in MODIFIABLE_FILES:
        logger.error(f"File not in modifiable list: {file_rel}")
        return False

    content = file_path.read_text(encoding="utf-8")
    old_code = change.get("old_code", "")

    if not old_code or old_code not in content:
        logger.error(f"old_code not found in {file_rel}")
        logger.debug(f"Looking for: {old_code[:100]}...")
        return False

    new_content = content.replace(old_code, change.get("new_code", ""), 1)
    file_path.write_text(new_content, encoding="utf-8")
    return True


# ─────────────────────────────────────────
# Main Loop
# ─────────────────────────────────────────

async def run_experiment_loop(max_iterations: int = 30, min_improvement: float = 0.5):
    """Run the autoresearch loop."""
    from benchmark import run_full_benchmark

    DRAFT_FLOOR = 5.0
    ANALYSIS_FLOOR = 5.0
    COMPOSITE_SLACK = 0.25
    TOKEN_IMPROVE_RATIO = 0.98

    program = PROGRAM_FILE.read_text(encoding="utf-8")
    history: list[dict] = []

    # Load existing history
    if EXPERIMENT_LOG.exists():
        text = EXPERIMENT_LOG.read_text(encoding="utf-8").strip()
        if text:
            for line in text.split("\n"):
                line = line.strip()
                if line:
                    try:
                        history.append(json.loads(line))
                    except json.JSONDecodeError:
                        pass

    # Step 1: Establish baseline (baseline_token_units=None → token 分數固定 100)
    logger.info("=" * 60)
    logger.info("ESTABLISHING BASELINE...")
    logger.info("=" * 60)
    baseline = await run_full_benchmark(baseline_token_units=None)
    baseline_score = baseline["composite_score"]
    token_baseline = int(baseline["tokens"]["total_units"])
    baseline_draft = float(baseline["draft"]["draft_coherence"])
    baseline_analysis = float(baseline["analysis"]["analysis_quality"])
    best_units = token_baseline
    logger.info(f"Baseline composite: {baseline_score}/100 | token units: {token_baseline}")
    logger.info(f"Baseline draft: {baseline_draft:.1f} | analysis: {baseline_analysis:.1f}")

    # Save baseline
    baseline_file = RESULTS_DIR / f"baseline_{time.strftime('%Y%m%d_%H%M%S')}.json"
    baseline_file.write_text(json.dumps(baseline, indent=2, ensure_ascii=False), encoding="utf-8")

    improvements = 0
    for iteration in range(1, max_iterations + 1):
        logger.info("")
        logger.info("=" * 60)
        logger.info(f"EXPERIMENT {iteration}/{max_iterations}")
        logger.info(f"Current baseline: {baseline_score:.1f}/100 | best token units: {best_units}")
        logger.info("=" * 60)

        try:
            # Step 2: Read current code
            code = read_modifiable_files()

            # Step 3: Ask agent for a proposal
            logger.info("Asking agent for proposal...")
            change = await propose_change(
                program,
                code,
                history,
                baseline_score,
                token_baseline,
                baseline_draft,
                baseline_analysis,
            )

            if not change:
                logger.warning("Agent returned no proposal, skipping...")
                continue

            if change.get("skip"):
                logger.info(f"Agent skipped: {change.get('reason', 'no reason')}")
                break

            hypothesis = change.get("hypothesis", "unknown")
            logger.info(f"Hypothesis: {hypothesis}")
            logger.info(f"File: {change.get('file')}")

            # Step 4: Apply change
            if not apply_change(change):
                logger.warning("Failed to apply change, skipping...")
                history.append({
                    "iteration": iteration,
                    "hypothesis": hypothesis,
                    "kept": False,
                    "error": "apply_failed",
                    "timestamp": datetime.utcnow().isoformat(),
                })
                continue

            # Step 5: Commit
            git_commit(f"autoresearch: {hypothesis}")
            logger.info(f"Committed: {git_current_hash()}")

            # Step 6: Benchmark（與第一次 baseline 的 token 總量對照）
            logger.info("Running benchmark...")
            try:
                result = await run_full_benchmark(baseline_token_units=token_baseline)
                new_score = result["composite_score"]
            except Exception as exc:
                logger.error(f"Benchmark failed: {exc}")
                git_revert_last()
                logger.info("Reverted due to benchmark failure")
                history.append({
                    "iteration": iteration,
                    "hypothesis": hypothesis,
                    "kept": False,
                    "error": str(exc)[:200],
                    "timestamp": datetime.utcnow().isoformat(),
                })
                continue

            delta = new_score - baseline_score
            new_units = int(result["tokens"]["total_units"])
            dq = float(result["draft"]["draft_coherence"])
            aq = float(result["analysis"]["analysis_quality"])
            draft_ok = dq >= baseline_draft - DRAFT_FLOOR
            analysis_ok = aq >= baseline_analysis - ANALYSIS_FLOOR
            strong_composite = new_score >= baseline_score + min_improvement
            token_better = new_units <= best_units * TOKEN_IMPROVE_RATIO
            acceptable_composite = new_score >= baseline_score - COMPOSITE_SLACK
            keep = draft_ok and analysis_ok and (strong_composite or (token_better and acceptable_composite))

            # Step 7: Keep or revert
            entry = {
                "iteration": iteration,
                "hypothesis": hypothesis,
                "file": change.get("file"),
                "score": round(new_score, 1),
                "baseline": round(baseline_score, 1),
                "delta": round(delta, 1),
                "total_units": new_units,
                "draft_ok": draft_ok,
                "analysis_ok": analysis_ok,
                "details": {
                    "analysis": result["analysis"]["analysis_quality"],
                    "precision": result["connections"].get("connection_precision", 0),
                    "recall": result["connections"].get("connection_recall", 0),
                    "draft": result["draft"]["draft_coherence"],
                    "token_units": new_units,
                    "token_score": result["tokens"].get("token_score"),
                },
                "timestamp": datetime.utcnow().isoformat(),
            }

            if keep:
                logger.info(
                    f"KEEPING: composite {baseline_score:.1f} -> {new_score:.1f} (delta {delta:+.1f}), "
                    f"units {new_units} (best was {best_units})"
                )
                baseline_score = new_score
                best_units = min(best_units, new_units)
                entry["kept"] = True
                improvements += 1
            else:
                logger.info(
                    f"REVERTING: composite {baseline_score:.1f} -> {new_score:.1f}, "
                    f"draft_ok={draft_ok} analysis_ok={analysis_ok} units={new_units}"
                )
                git_revert_last()
                entry["kept"] = False

            history.append(entry)

            # Append to log
            with open(EXPERIMENT_LOG, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")

            # Save detailed result
            result_file = RESULTS_DIR / f"exp_{iteration:03d}_{time.strftime('%H%M%S')}.json"
            result_file.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")

        except Exception as exc:
            # Catch-all: don't let one bad iteration kill the whole loop
            logger.error(f"EXPERIMENT {iteration} crashed: {type(exc).__name__}: {exc}")
            # Try to revert any partial changes
            if not git_is_clean():
                git("checkout -- .")
            continue

    # Summary
    logger.info("")
    logger.info("=" * 60)
    logger.info("AUTORESEARCH COMPLETE")
    logger.info(f"Iterations: {max_iterations}")
    logger.info(f"Improvements kept: {improvements}")
    logger.info(f"Final composite: {baseline_score:.1f}/100 | best token units: {best_units}")
    logger.info("=" * 60)


# ─────────────────────────────────────────
# CLI
# ─────────────────────────────────────────

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="AI NOTE Autoresearch")
    parser.add_argument("--max-iterations", type=int, default=30, help="Max experiment iterations")
    parser.add_argument("--min-improvement", type=float, default=0.5, help="Min score improvement to keep a change")
    parser.add_argument(
        "--theory",
        action="store_true",
        help="Benchmark 使用理論模式（不呼叫外部 LLM／Embedding）；propose_change 仍會用 Anthropic",
    )
    args = parser.parse_args()

    if args.theory:
        os.environ["AUTORESEARCH_THEORY_MODE"] = "1"
        logger.info(
            "理論模式已啟用：每次 benchmark 不扣 Anthropic／OpenAI；"
            "若只要量測 baseline 可搭配 --max-iterations 0；"
            "迭代時 propose_change 仍可能產生費用。"
        )
    else:
        # 避免 shell／IDE 殘留的理論模式變數讓 benchmark 永遠用 proxy、token 不變而無法保留實驗
        os.environ.pop("AUTORESEARCH_THEORY_MODE", None)

    backup = git_create_backup_branch()
    logger.info(
        "已建立 Git 備份分支 %s（指向目前 HEAD）。還原範例：git reset --hard %s",
        backup,
        backup,
    )
    print(f"Git 備份分支: {backup}（僅包含已提交內容；未提交變更請先自行 commit 或 stash）\n")

    if not git_is_clean():
        print("Auto-committing uncommitted changes...")
        git_commit("pre-autoresearch snapshot")
        print("Done.\n")

    asyncio.run(run_experiment_loop(
        max_iterations=args.max_iterations,
        min_improvement=args.min_improvement,
    ))
