"""SQLite 版向量欄位與連線初始化（取代 pgvector）。

設計目標：讓既有 ORM 查詢零改動——
- ``Vector(1536)`` 欄位改存 float32 BLOB（TypeDecorator）
- comparator 提供 ``.cosine_distance()``，編譯成 ``vec_distance_cosine(col, :blob)``
- 距離函式優先用 sqlite-vec C extension；載入失敗時退回 numpy 純 Python 實作
  （打包環境或系統 Python 禁用 loadable extension 時的保險）
- 同時註冊 pg_trgm 相容的 ``similarity()`` 與 ``greatest()``，
  讓 keyword_search / search API 的 SQL 原封不動

單人桌面 app、數千筆規模：暴力掃描 + C 函式即可，毋須 ANN 索引（vec0 虛擬表）。
"""
from __future__ import annotations

import logging
import struct

import numpy as np
from sqlalchemy.types import LargeBinary, TypeDecorator
from sqlalchemy import func

logger = logging.getLogger(__name__)


# ── 序列化 ──────────────────────────────────────────────

def serialize_vector(value: list[float]) -> bytes:
    """list[float] → float32 little-endian BLOB（sqlite-vec 的原生格式）。"""
    return struct.pack(f"<{len(value)}f", *(float(v) for v in value))


def deserialize_vector(blob: bytes) -> list[float]:
    n = len(blob) // 4
    return list(struct.unpack(f"<{n}f", blob))


# ── ORM 型別 ────────────────────────────────────────────

class Vector(TypeDecorator):
    """pgvector.sqlalchemy.Vector 的 SQLite 對應版。

    Python 側進出都是 list[float]，DB 側是 float32 BLOB。
    ``Note.embedding.cosine_distance(q)`` 照舊可用。
    """

    impl = LargeBinary
    cache_ok = True

    def __init__(self, dim: int | None = None):
        super().__init__()
        self.dim = dim

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if isinstance(value, (bytes, bytearray)):
            return bytes(value)
        return serialize_vector(list(value))

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return deserialize_vector(value)

    class Comparator(TypeDecorator.Comparator):
        def cosine_distance(self, other):
            if isinstance(other, (list, tuple, np.ndarray)):
                other = serialize_vector(list(other))
            return func.vec_distance_cosine(self.expr, other)

    comparator_factory = Comparator


# ── Python 端距離／質心（raw SQL 改寫後的共用工具）─────────

def cosine_distance_py(a, b) -> float:
    va = np.asarray(a, dtype=np.float32)
    vb = np.asarray(b, dtype=np.float32)
    na, nb = np.linalg.norm(va), np.linalg.norm(vb)
    if na == 0.0 or nb == 0.0:
        return 1.0
    return float(1.0 - np.dot(va, vb) / (na * nb))


def mean_vector(vectors) -> list[float] | None:
    """對齊 pgvector 的 AVG(embedding)：逐維算術平均。空集合回 None。"""
    mats = [np.asarray(v, dtype=np.float32) for v in vectors if v is not None]
    if not mats:
        return None
    return np.mean(mats, axis=0).tolist()


# ── 連線初始化（engine "connect" 事件呼叫）────────────────

def _py_vec_distance_cosine(a, b) -> float | None:
    if a is None or b is None:
        return None
    return cosine_distance_py(
        np.frombuffer(a, dtype=np.float32), np.frombuffer(b, dtype=np.float32)
    )


def _trigrams(s: str) -> set[str]:
    """pg_trgm 語意的 trigram 集合：每個詞前補兩空格、後補一空格。"""
    out: set[str] = set()
    for word in (s or "").lower().split():
        padded = f"  {word} "
        out.update(padded[i:i + 3] for i in range(len(padded) - 2))
    return out


def _py_similarity(a, b) -> float:
    """pg_trgm similarity() 相容：trigram 交集 / 聯集。"""
    ta, tb = _trigrams(a or ""), _trigrams(b or "")
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def _py_greatest(*args):
    vals = [v for v in args if v is not None]
    return max(vals) if vals else None


_extension_loaded: bool | None = None


def setup_sqlite_connection(dbapi_connection, _connection_record=None) -> None:
    """SQLAlchemy engine 的 connect 事件 handler。

    1. pragmas：WAL（讀寫不互鎖）＋ busy_timeout（多 worker 寫入排隊不炸）
    2. 載 sqlite-vec；失敗則註冊 numpy 版 vec_distance_cosine
    3. 註冊 similarity() / greatest()（SQLite 原生沒有）
    """
    global _extension_loaded

    # async 引擎下 dbapi_connection 是 AsyncAdapt_aiosqlite_connection，
    # driver_connection 是 aiosqlite.Connection，其 _conn 才是 sqlite3.Connection
    raw = getattr(dbapi_connection, "driver_connection", dbapi_connection)
    raw = getattr(raw, "_conn", raw)

    cur = raw.cursor()
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA busy_timeout=15000")
    cur.execute("PRAGMA synchronous=NORMAL")
    cur.close()

    loaded = False
    try:
        raw.enable_load_extension(True)
        import sqlite_vec
        sqlite_vec.load(raw)
        raw.enable_load_extension(False)
        loaded = True
    except Exception as exc:
        raw.create_function("vec_distance_cosine", 2, _py_vec_distance_cosine, deterministic=True)
        if _extension_loaded is not False:
            logger.warning("sqlite-vec 載入失敗（%s），改用 numpy 純 Python 距離函式", exc)
    if _extension_loaded is None:
        logger.info("SQLite 向量支援：%s", "sqlite-vec extension" if loaded else "numpy fallback")
    _extension_loaded = loaded

    raw.create_function("similarity", 2, _py_similarity, deterministic=True)
    raw.create_function("greatest", -1, _py_greatest, deterministic=True)
