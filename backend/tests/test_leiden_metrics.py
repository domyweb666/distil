"""
連結層重做第 3 步：分群指標純函式（ARI / 搬家比例 / 大小分布）。不碰 DB。
"""
from app.services.ai.leiden_metrics import (
    adjusted_rand_index,
    moved_fraction,
    size_distribution,
)


def test_ari_identical_up_to_relabel():
    a = {"x": 0, "y": 0, "z": 1, "w": 1}
    b = {"x": 5, "y": 5, "z": 9, "w": 9}
    assert adjusted_rand_index(a, b) == 1.0


def test_ari_disagreement_lower_than_one():
    a = {"x": 0, "y": 0, "z": 1, "w": 1, "v": 2, "u": 2}
    b = {"x": 0, "y": 1, "z": 1, "w": 0, "v": 2, "u": 2}
    ari = adjusted_rand_index(a, b)
    assert ari < 1.0
    assert abs(ari - 1 / 6) < 1e-9  # 手算：cells=1, rows=cols=3, total=15 → (1-0.6)/(3-0.6)


def test_ari_only_common_nodes_and_degenerate():
    a = {"x": 0, "y": 1}
    b = {"x": 3, "y": 4, "zzz": 1}
    assert adjusted_rand_index(a, b) == 1.0
    assert adjusted_rand_index({"x": 0}, {"x": 0}) == 1.0
    assert adjusted_rand_index({}, {}) == 1.0


def test_moved_fraction():
    old = {"a": 0, "b": 0, "c": 0, "d": 1, "e": 1}
    # 新版編號全換，但 a/b/c 仍一夥、d/e 仍一夥 → 沒人搬
    new = {"a": 7, "b": 7, "c": 7, "d": 2, "e": 2}
    assert moved_fraction(old, new) == 0.0
    # c 跑去跟 d/e 一夥
    new2 = {"a": 7, "b": 7, "c": 2, "d": 2, "e": 2}
    assert abs(moved_fraction(old, new2) - 0.2) < 1e-9
    assert moved_fraction({}, new) == 0.0


def test_size_distribution():
    d = size_distribution({"a": 0, "b": 0, "c": 0, "d": 1, "e": 2})
    assert d == {"n": 3, "largest": 3, "median": 1, "singletons": 2}
    assert size_distribution({}) == {"n": 0, "largest": 0, "median": 0, "singletons": 0}
