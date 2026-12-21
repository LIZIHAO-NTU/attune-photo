import numpy as np

from attune.nine import arrange, captions, grid, select, tone, unify


def test_select_diverse_one_per_group():
    rng = np.random.default_rng(0)
    base = rng.normal(size=(4, 16))
    E = np.repeat(base, 5, axis=0) + rng.normal(scale=0.01, size=(20, 16))   # 4 个场景，每个 5 张几乎一样
    scores = np.linspace(1, 0, 20)                                           # 第一个场景分数最高
    groups = [i // 5 for i in range(20)]
    ids = list(range(100, 120))
    got = select(ids, E, scores, groups, n=4)
    assert len(got) == 4 and len({groups[ids.index(i)] for i in got}) == 4   # 每个场景各一张
    assert got[0] == 100
    assert select(ids[:3], E[:3], scores[:3], groups[:3], n=9) == ids[:3]
    more = select(ids, E, scores, groups, n=6)                               # 组不够时放开限制
    assert len(more) == 6 and len(set(more)) == 6
    # 不同组、但画面几乎一样：不该同时入选
    E2 = np.vstack([base, base[0] + rng.normal(scale=0.01, size=16)])
    got2 = select(list(range(5)), E2, np.array([1.0, 0.2, 0.2, 0.2, 0.9]), [0, 1, 2, 3, 4], n=4)
    assert 0 in got2 and 4 not in got2


def test_unify_pulls_toward_median_but_limited():
    dark = np.full((8, 8, 3), 0.15, np.float32)
    mid = np.full((8, 8, 3), 0.45, np.float32)
    warm = mid * np.array([1.2, 1.0, 0.8], np.float32)
    a, b, c = unify([dark, mid, warm])
    assert tone(dark)[0] < tone(a)[0] < tone(mid)[0]                         # 变亮了，但没变成一样亮
    assert abs(tone(a)[0] - tone(dark)[0]) <= 10.5
    assert tone(c)[2] < tone(warm)[2]                                        # 偏暖的那张往中间拉


def test_select_bounds_similarity_blocks():
    class BoundedArray(np.ndarray):
        def __matmul__(self, other):
            output_size = self.shape[0] * (other.shape[1] if other.ndim == 2 else 1)
            assert output_size <= 512 ** 2, "相似度乘积超过分块上限"
            return super().__matmul__(other)

    ids = list(range(1025))
    E = np.eye(4, dtype=np.float32)[np.arange(len(ids)) % 4].view(BoundedArray)
    scores = np.linspace(1, 0, len(ids))
    assert select(ids, E, scores, ids) == ids[:9]


def test_arrange_grid_captions():
    ids = list(range(9))
    scores = {i: float(i == 3) for i in ids}
    tones = {i: np.array([50, 0, i], float) for i in ids}
    order = arrange(ids, scores, tones)
    assert order[4] == 3 and sorted(order) == ids
    G = grid([np.random.rand(30, 40, 3).astype(np.float32) for _ in range(9)], cell=20, gap=2)
    assert G.size == (64, 64)
    cs = captions(["2026-12-21 18:10:00", "2026-12-21 18:40:00"], [np.array([30, 5, 20])] * 2, 9)
    assert cs and all(isinstance(c, str) and c for c in cs)
    assert any("十二月" in c for c in cs) and any("傍晚" in c for c in cs)
    assert captions([], [np.array([50, 0, 0])], 3)
