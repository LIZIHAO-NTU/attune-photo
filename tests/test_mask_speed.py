"""蒙版只调「逐像素」的项目时，只算选中的那一块。前提是这些调整先裁再算和先算再裁完全一样。"""
import numpy as np

from attune.masks import POINTWISE, apply, clean
from attune.server import _clean_ops
from attune.styles import apply_ops

SAMPLE = {"exposure": 0.7, "temp": 0.5, "tint": -0.4, "highlights": -0.6, "shadows": 0.5, "whites": 0.4,
          "blacks": -0.3, "fade": 0.1, "contrast": 0.5, "curve": [[0, 0.05], [0.5, 0.6], [1, 0.95]],
          "curve_r": [[0, 0], [0.5, 0.55], [1, 1]], "curve_g": [[0, 0], [0.5, 0.45], [1, 1]],
          "curve_b": [[0, 0.1], [1, 1]], "hsl": {"Blue": [10, -0.4, -0.3], "Green": [-8, 0.3, 0.2]},
          "saturation": 0.4, "vibrance": 0.5, "split": {"shadow": [210, 0.3], "highlight": [40, 0.3], "balance": 0.2},
          "grade": {"shadow": [210, 0.3], "mid": [35, 0.2], "high": [45, 0.3], "balance": 0.1},
          "bw": [0.3, 0.6, 0.1]}


def _img():
    rng = np.random.default_rng(5)
    g = np.linspace(0, 1, 600, dtype=np.float32)
    x = np.stack([g[None, :].repeat(400, 0), g[::-1][None, :].repeat(400, 0), rng.random((400, 600), np.float32)], -1)
    return np.clip(x, 0, 1)


def test_pointwise_ops_give_the_same_result_on_a_crop():
    assert set(SAMPLE) == set(POINTWISE)
    x = _img()
    box = slice(50, 230), slice(120, 470)
    for k, v in SAMPLE.items():
        o = _clean_ops({k: v}) or {k: v}                  # split、bw 只在内置风格里用，界面不能直接设
        whole = apply_ops(x.copy(), o)[box]
        part = apply_ops(x[box].copy(), o)
        assert np.abs(whole - part).max() < 1e-6, k


def test_cropped_mask_matches_whole_image_math():
    x = _img()
    ms = clean([dict(id="m1", ops={"exposure": 0.5, "saturation": 0.3},
                     parts=[dict(kind="radial", cx=0.4, cy=0.4, rx=0.15, ry=0.1, soft=0.5)])], _clean_ops)
    from attune.masks import Picture
    a = Picture(x, None).alpha(ms[0])[..., None]
    want = np.clip(x + a * (apply_ops(x.copy(), ms[0]["ops"]) - x), 0, 1)
    got = apply(x.copy(), ms, x, None, None)
    assert np.abs(got - want).max() < 2e-3