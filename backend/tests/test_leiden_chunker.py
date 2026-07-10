"""
Smoke test：巨無霸配對切塊器（leiden_chunker.split_into_chunks）。

純函式，不需 DB / 不需 LLM：
  1. 不超過上限 → 原封一塊
  2. 超過上限 → 每塊 ≤ max_size、全部筆記都有歸屬、無重複
  3. 決定性：同輸入兩次結果一致
  4. 無邊（孤立點爆多）→ 退回等份切片仍滿足上限
  5. 碎塊併入後不會生出 < min_size 的塊（塊數 ≥ 2 時）
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.ai.leiden_chunker import split_into_chunks


def _mk_ids(n):
    return [f"n{i:04d}" for i in range(n)]


def _two_cliques(ids, split_at):
    """兩個內部全連通的社群，中間無邊。"""
    edges = []
    a, b = ids[:split_at], ids[split_at:]
    for grp in (a, b):
        for i in range(len(grp)):
            for j in range(i + 1, min(i + 4, len(grp))):  # 稀疏帶狀連接即可成社群
                edges.append((grp[i], grp[j], 1.0))
    return edges


def _emb(ids, dim=4):
    # 前半靠向量 (1,0,..)、後半靠 (0,1,..)，給就近併入用
    out = {}
    for i, nid in enumerate(ids):
        v = [0.0] * dim
        v[0 if i < len(ids) // 2 else 1] = 1.0
        v[2] = i * 0.001
        out[nid] = v
    return out


def test_small_pair_untouched():
    ids = _mk_ids(30)
    chunks = split_into_chunks(ids, [], {}, max_size=72)
    assert chunks == [ids]


def test_oversized_pair_all_assigned_no_dup():
    ids = _mk_ids(200)
    edges = _two_cliques(ids, 100)
    chunks = split_into_chunks(ids, edges, _emb(ids), max_size=72, min_size=8)
    flat = [n for c in chunks for n in c]
    assert sorted(flat) == sorted(ids)          # 不漏不重
    assert all(len(c) <= 72 for c in chunks)    # 每塊 ≤ 上限
    assert len(chunks) >= 2


def test_deterministic():
    ids = _mk_ids(150)
    edges = _two_cliques(ids, 60)
    emb = _emb(ids)
    a = split_into_chunks(ids, edges, emb, max_size=72, min_size=8)
    b = split_into_chunks(ids, edges, emb, max_size=72, min_size=8)
    assert a == b


def test_no_edges_falls_back_to_slices():
    ids = _mk_ids(100)
    chunks = split_into_chunks(ids, [], _emb(ids), max_size=72, min_size=8)
    flat = [n for c in chunks for n in c]
    assert sorted(flat) == sorted(ids)
    assert all(len(c) <= 72 for c in chunks)


def test_min_size_respected_after_merge():
    ids = _mk_ids(120)
    edges = _two_cliques(ids, 110)  # 第二群只有 10，第一群 110 需再切
    chunks = split_into_chunks(ids, edges, _emb(ids), max_size=72, min_size=8)
    assert all(len(c) <= 72 for c in chunks)
    if len(chunks) >= 2:
        assert all(len(c) >= 8 for c in chunks)
