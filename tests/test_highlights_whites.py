"""「高光」压亮部但不压灰纯白，纯白归「白色」管。"""
import numpy as np

from attune.styles import apply_ops

GREY = np.linspace(0, 1, 1001, dtype=np.float32)[None, :, None].repeat(4, 0).repeat(3, 2)


def _curve(**ops):
    return apply_ops(GREY, ops)[1, :, 1]


def test_lowering_highlights_keeps_blown_white_white():
    x, y = GREY[1, :, 1], _curve(highlights=-1.0)
    assert y[-1] > 0.95                                       # 以前是 0.75，灯芯和白天空会变成一片灰
    assert x[800] - y[800] > 0.1                              # 亮部照样压得下去
    assert np.abs(y - x)[:150].max() < 0.02                   # 暗部几乎不动


def test_whites_moves_only_the_top():
    x = GREY[1, :, 1]
    down, up = _curve(whites=-2.0), _curve(whites=2.0)
    assert np.abs(down - x)[:250].max() < 0.01 and x[850] - down[850] > 0.08          # 压暗：暗部不动
    assert np.abs(up - x)[:250].max() < 0.035 and up[900] > 0.98                       # 提亮：越亮推得越多
    # 离纯白还远的照片推得多，本来就有纯白的照片推得少
    dull = apply_ops(GREY * 0.7, dict(whites=2.0))[1, 800, 1] - 0.8 * 0.7
    assert dull > 2 * (up[560] - 0.56)


def test_blacks_go_the_same_way_as_other_editors():
    x = GREY[1, :, 1]
    assert _curve(black=-2.0)[150] < 0.01 and _curve(black=2.0)[150] > 0.2               # 往左压黑，往右提亮
    assert np.abs(_curve(black=1.0) - x)[900:].max() < 0.02
    assert np.array_equal(_curve(blacks=1.0), _curve(black=-1.0))                        # 旧照片里存的写法，画面跟着换算


def test_no_tone_ever_reverses():
    for h in (-1.0, -0.5, 0.0, 1.0):
        for w in (-2.0, 0.0, 2.0):
            for c in (-1.0, 0.0, 1.0):
                assert np.diff(_curve(highlights=h, whites=w, contrast=c, black=w / 2)).min() > -1e-4, (h, w, c)
