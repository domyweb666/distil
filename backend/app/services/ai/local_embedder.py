"""本機語意模型（gte-multilingual-base，int8 ONNX）：下載、載入、推論、閒置卸載。

選它的理由與實測數字在 docs/local_embedding_evaluation_2026-12-28.md。
- 模型檔另外下載（約 357 MB），不進安裝包；由使用者按下才下載，不自動抓。
- 檔案釘死版本並核對 SHA-256：來源換檔或下載壞掉都不會被載入。
- 推論在單一執行緒的 executor 跑，不擋事件迴圈；閒置一陣子就卸載（載入後約占 0.6 GB）。
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import platform
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

logger = logging.getLogger(__name__)

MODEL_LABEL = "gte-multilingual-base"
DIM = 768
MAX_TOKENS = 1024           # 全庫只有 4% 的筆記更長；從 2048 降下來，記憶體峰值少約三成
IDLE_UNLOAD_SECONDS = 300.0

_REVISION = "2edbf5e672aab465f9ed4c154a8b61791c082c69"
_BASE_URL = f"https://huggingface.co/onnx-community/gte-multilingual-base/resolve/{_REVISION}/"
# 本機檔名 -> (遠端路徑, 大小, sha256)
FILES: dict[str, tuple[str, int, str]] = {
    "tokenizer.json": (
        "tokenizer.json", 17_082_734,
        "3a56def25aa40facc030ea8b0b87f3688e4b3c39eb8b45d5702b3a1300fe2a20"),
    "model_int8.onnx": (
        "onnx/model_int8.onnx", 340_318_797,
        "ab2bd164ebd8ca9003dc49a981b611e849b5d326f504c8873ba76e07fa6c0082"),
}
TOTAL_BYTES = sum(size for _r, size, _h in FILES.values())

_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="local-embed")
_model_lock = threading.Lock()
_session = None
_tokenizer = None
_last_used = 0.0
_unload_timer: threading.Timer | None = None

_download_task: asyncio.Task | None = None
_download: dict = {"state": "idle", "done_bytes": 0, "error": None}


def model_dir() -> Path:
    from app.config import _BOOTSTRAP_DIR
    return _BOOTSTRAP_DIR / "models" / "gte-multilingual-base-int8"


def unsupported_reason() -> str | None:
    """這台電腦不能跑本機模型的原因；能跑回 None。"""
    if platform.system() == "Darwin":
        try:
            if int(platform.mac_ver()[0].split(".")[0]) < 13:
                return "本機模型需要 macOS 13 以上"
        except (ValueError, IndexError):
            pass
    try:
        import onnxruntime  # noqa: F401
        import tokenizers  # noqa: F401
    except Exception as exc:
        logger.warning("本機模型執行元件載入失敗：%s", exc)
        return "這台電腦無法載入本機模型的執行元件"
    return None


def is_installed() -> bool:
    """檔案都在且大小正確。雜湊只在下載完成時算一次（340 MB 每次都算太慢）。"""
    d = model_dir()
    try:
        return all((d / name).stat().st_size == size for name, (_r, size, _h) in FILES.items())
    except OSError:
        return False


# ── 下載 ────────────────────────────────────────────────

def download_status() -> dict:
    return {**_download, "total_bytes": TOTAL_BYTES}


def _resume_point() -> int:
    """照下載順序，已經在硬碟上、這次不用再抓的位元組數。續傳時進度從這裡起算，不從 0。"""
    done = 0
    for name, (_r, size, _h) in FILES.items():
        target = model_dir() / name
        part = target.with_name(name + ".part")
        if target.exists() and target.stat().st_size == size:
            done += size
            continue
        have = part.stat().st_size if part.exists() else 0
        return done + (have if have <= size else 0)
    return done


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


async def _download_file(client, name: str, base_done: int) -> None:
    remote, size, digest = FILES[name]
    target = model_dir() / name
    part = target.with_name(name + ".part")
    if target.exists() and target.stat().st_size == size:
        return
    for attempt in range(4):
        have = part.stat().st_size if part.exists() else 0
        if have > size:
            part.unlink()
            have = 0
        _download["done_bytes"] = base_done + have      # 連線要等一下，先把續傳起點顯示出來
        try:
            if have < size:
                headers = {"Range": f"bytes={have}-"} if have else {}
                async with client.stream("GET", _BASE_URL + remote, headers=headers) as resp:
                    resp.raise_for_status()
                    if have and resp.status_code != 206:   # 伺服器不支援續傳就重頭來
                        have = 0
                    with open(part, "ab" if have else "wb") as out:
                        async for chunk in resp.aiter_bytes(256 * 1024):
                            await asyncio.to_thread(out.write, chunk)
                            have += len(chunk)
                            _download["done_bytes"] = base_done + have
            if have != size:
                raise OSError(f"{name} 下載不完整（{have}/{size}）")
            break
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if attempt == 3:
                raise
            logger.warning("下載 %s 中斷，續傳第 %d 次：%s", name, attempt + 1, exc)
            await asyncio.sleep(3 * (attempt + 1))
    if await asyncio.to_thread(_sha256, part) != digest:
        part.unlink(missing_ok=True)
        raise ValueError("模型檔核對失敗，已刪除，請再下載一次")
    os.replace(part, target)


async def _download_all() -> None:
    import httpx
    try:
        d = model_dir()
        d.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(d).free < TOTAL_BYTES + 200 * 1024 * 1024:
            raise OSError("磁碟空間不足，至少要空出 600 MB")
        done = 0
        timeout = httpx.Timeout(30.0, read=60.0)
        async with httpx.AsyncClient(follow_redirects=True, timeout=timeout) as client:
            for name, (_r, size, _h) in FILES.items():
                await _download_file(client, name, done)
                done += size
                _download["done_bytes"] = done
        _download.update(state="done", error=None)
        logger.info("本機語意模型下載完成")
    except asyncio.CancelledError:
        _download.update(state="idle", error=None)   # .part 留著，下次續傳
        raise
    except Exception as exc:
        logger.warning("本機語意模型下載失敗：%s", exc)
        msg = str(exc) if isinstance(exc, (ValueError, OSError)) and str(exc) else "連線中斷，請檢查網路後再試"
        _download.update(state="error", error=msg)


def start_download() -> None:
    global _download_task
    if is_installed():
        _download.update(state="done", done_bytes=TOTAL_BYTES, error=None)
        return
    if _download_task and not _download_task.done():
        return
    _download.update(state="downloading", done_bytes=_resume_point(), error=None)
    _download_task = asyncio.create_task(_download_all(), name="local-embedding-download")


async def cancel_download() -> None:
    if _download_task and not _download_task.done():
        _download_task.cancel()
        try:
            await _download_task
        except asyncio.CancelledError:
            pass


# ── 推論 ────────────────────────────────────────────────

def _load() -> None:
    global _session, _tokenizer
    if _session is not None:
        return
    import onnxruntime as ort
    from tokenizers import Tokenizer

    t0 = time.monotonic()
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = max(1, min(4, (os.cpu_count() or 2) // 2))   # 留一半給使用者
    d = model_dir()
    tok = Tokenizer.from_file(str(d / "tokenizer.json"))
    tok.no_padding()
    tok.enable_truncation(MAX_TOKENS)
    session = ort.InferenceSession(str(d / "model_int8.onnx"), opts, providers=["CPUExecutionProvider"])
    _tokenizer, _session = tok, session
    logger.info("本機語意模型載入完成（%.1f 秒）", time.monotonic() - t0)


def _unload_if_idle() -> None:
    global _session, _tokenizer, _unload_timer
    with _model_lock:
        _unload_timer = None
        if _session is None:
            return
        idle = time.monotonic() - _last_used
        if idle >= IDLE_UNLOAD_SECONDS:
            _session = _tokenizer = None
            logger.info("本機語意模型閒置，已卸載")
        else:
            _schedule_unload(IDLE_UNLOAD_SECONDS - idle)


def _schedule_unload(delay: float) -> None:
    global _unload_timer
    if _unload_timer is None:
        _unload_timer = threading.Timer(delay + 1.0, _unload_if_idle)
        _unload_timer.daemon = True
        _unload_timer.start()


def _discard_corrupt_files() -> None:
    """算失敗後核對雜湊，內容壞掉的檔案刪掉，讓狀態回到未下載。
    雜湊相符（例如記憶體不足）就不動檔案。在推論執行緒跑，不擋事件迴圈。"""
    global _session, _tokenizer
    for name, (_r, _size, digest) in FILES.items():
        path = model_dir() / name
        try:
            if _sha256(path) != digest:
                _session = _tokenizer = None
                path.unlink()
                logger.warning("本機模型檔 %s 內容損壞，已刪除，需要重新下載", name)
        except OSError as exc:
            logger.warning("本機模型檔 %s 核對失敗：%s", name, exc)


def _embed_sync(text: str) -> list[float]:
    with _model_lock:
        try:
            return _infer(text)
        except Exception:
            _discard_corrupt_files()
            raise


def _infer(text: str) -> list[float]:
    """呼叫端要先拿 _model_lock。"""
    global _last_used
    import numpy as np
    _load()
    ids = np.array([_tokenizer.encode(text).ids], dtype=np.int64)
    feed = {"input_ids": ids, "attention_mask": np.ones_like(ids)}
    if any(i.name == "token_type_ids" for i in _session.get_inputs()):
        feed["token_type_ids"] = np.zeros_like(ids)
    vec = _session.run(["token_embeddings"], feed)[0][0][0]   # gte 取第一個 token（CLS）
    vec = vec / np.linalg.norm(vec)
    _last_used = time.monotonic()
    _schedule_unload(IDLE_UNLOAD_SECONDS)
    if vec.shape != (DIM,) or not np.isfinite(vec).all():
        raise RuntimeError("本機模型回傳的向量異常")
    return vec.astype(np.float32).tolist()


async def embed(text: str) -> list[float]:
    return await asyncio.get_running_loop().run_in_executor(_executor, _embed_sync, text)
