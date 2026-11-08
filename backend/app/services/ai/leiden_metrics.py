"""
分群品質指標 —— 純函式，無 DB 依賴。

給 scripts/linking_metrics.py（連結層重做的驗收）與 leiden_rebuild 的穩定度回報用。
刻意不依賴 sklearn：ARI 用 contingency table 純 python 算。
"""
from __future__ import annotations

from collections import Counter, defaultdict


def _comb2(n: int) -> int:
    return n * (n - 1) // 2


def adjusted_rand_index(a: dict, b: dict) -> float:
    """兩個分割（node -> 社群編號）的 Adjusted Rand Index，只比兩邊都有的節點。

    1.0 = 完全一致，0 附近 = 跟隨機差不多，可為負。
    節點少於 2 個或兩邊各只有一個社群時回 1.0（沒得比就算一致）。
    """
    common = [n for n in a if n in b]
    if len(common) < 2:
        return 1.0
    table: dict = defaultdict(int)
    rows: Counter = Counter()
    cols: Counter = Counter()
    for n in common:
        table[(a[n], b[n])] += 1
        rows[a[n]] += 1
        cols[b[n]] += 1
    sum_cells = sum(_comb2(v) for v in table.values())
    sum_rows = sum(_comb2(v) for v in rows.values())
    sum_cols = sum(_comb2(v) for v in cols.values())
    total = _comb2(len(common))
    if total == 0:
        return 1.0
    expected = sum_rows * sum_cols / total
    max_index = (sum_rows + sum_cols) / 2
    if max_index == expected:
        return 1.0
    return (sum_cells - expected) / (max_index - expected)


def moved_fraction(old: dict, new: dict) -> float:
    """暖啟動後有多少比例的舊節點「換了社群」。

    兩邊編號不對齊（Leiden 每次重新編號），所以先把每個新社群對應到成員多數的舊社群，
    節點的舊社群跟它新社群的多數舊社群不同就算搬家。只比兩邊都有的節點；沒有共同節點回 0。
    """
    common = [n for n in old if n in new]
    if not common:
        return 0.0
    members: dict = defaultdict(list)
    for n in common:
        members[new[n]].append(old[n])
    majority = {c: Counter(v).most_common(1)[0][0] for c, v in members.items()}
    moved = sum(1 for n in common if majority[new[n]] != old[n])
    return moved / len(common)


def size_distribution(assign: dict) -> dict:
    """社群大小分布摘要：n、最大、中位數、單例數。"""
    sizes = sorted(Counter(assign.values()).values(), reverse=True)
    if not sizes:
        return {"n": 0, "largest": 0, "median": 0, "singletons": 0}
    return {
        "n": len(sizes),
        "largest": sizes[0],
        "median": sizes[len(sizes) // 2],
        "singletons": sum(1 for s in sizes if s == 1),
    }
