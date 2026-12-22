import numpy as np

from attune import fill as F
from attune import heal as HL


def _bricks(h=240, w=360):
    x = np.full((h, w, 3), 0.6, np.float32)
    for r in range(0, h, 24):
        x[r:r + 3] = 0.2
        for c in range(0 if (r // 24) % 2 == 0 else 30, w, 60):
            x[r:r + 24, c:c + 3] = 0.2
    return x + np.random.default_rng(0).normal(0, 0.01, x.shape).astype(np.float32)


def test_fill_rebuilds_a_regular_pattern_and_leaves_the_rest_alone():
    x = _bricks()
    hole = np.zeros(x.shape[:2], bool)
    hole[90:150, 150:210] = True
    y = F.inpaint(x, hole)
    assert np.array_equal(y[~hole], x[~hole])
    assert float(np.abs(y - x)[hole].mean()) < 0.05            # 填错的话约 0.15
    assert np.array_equal(y, F.inpaint(x, hole))                # 同样的输入，结果一样


def test_fill_never_copies_from_places_to_avoid():
    x = _bricks()
    hole = np.zeros(x.shape[:2], bool)
    hole[90:150, 150:210] = True
    avoid = np.zeros_like(hole)
    avoid[:, :140] = True
    x[:, :140] = (1.0, 0.0, 0.0)                               # 左边是要避开的红色
    y = F.inpaint(x, hole, avoid)
    assert y[hole][:, 0].max() < 0.8 or y[hole][:, 1].min() > 0.1


def test_heal_fill_spots_keep_their_mode_and_need_no_source():
    s = HL.clean([dict(id="a", p=[0.5, 0.5], r=0.08, m="fill", dx=0.1, dy=0.1), dict(id="b", p=[0.2, 0.2], r=0.01)])
    assert s[0]["m"] == "fill" and "dx" not in s[0]
    assert "m" not in s[1]
    x = _bricks()
    r = HL.resolve(x, s)
    assert "dx" not in r[0] and "dx" in r[1]
    y = HL.apply(x, s)
    assert float(np.abs(y - x)[110:130, 170:190].mean()) < 0.06
    n = len(HL._FILLS)
    HL.apply(x, s)
    assert len(HL._FILLS) == n                                  # 第二次用缓存