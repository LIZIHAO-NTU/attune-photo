"""「高光」主要管 70%–90% 的亮度，纯白归「白色」管。"""
import numpy as np

from attune.styles import apply_ops

GREY = np.linspace(0, 1, 1001, dtype=np.float32)[None, :, None].repeat(4, 0).repeat(3, 2)


def _curve(**ops):
    return apply_ops(GREY, ops)[1, :, 1]


def test_lowering_highlights_keeps_blown_white_white():
    x, y = GREY[1, :, 1], _curve(highlights=-1.0)
    assert y[-1] > 0.95                                       # 以前是 0.75，灯芯和白天空会变成一片灰
    assert x[800] - y[800] > 0.1                              # 亮部照样压得下去
    old = x - 0.25 * np.clip((x - 0.5) * 2, 0, 1) * x
    assert np.abs(y - old)[:800].max() < 1e-6                 # 80% 以下和以前一样


def test_whites_moves_only_the_top():
    x = GREY[1, :, 1]
    for v in (-2.0, 2.0):
        assert np.abs(_curve(whites=v) - x)[:600].max() < 1e-6
    assert _curve(whites=-2.0)[-1] < 0.9 and _curve(whites=2.0)[900] > 0.99


def test_no_tone_ever_reverses():
    for h in (-1.0, -0.5, 0.0, 1.0):
        for w in (-2.0, 0.0, 2.0):
            assert np.diff(_curve(highlights=h, whites=w)).min() > -1e-6, (h, w)
