import time

import numpy as np

from attune.styles import _lin, apply_ops, curve_lut, wb_from_patch


def _scene(h=466, w=700, seed=0):
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:h, 0:w] / max(h, w)
    x = np.stack([0.3 + 0.4 * xx, 0.35 + 0.3 * yy, 0.5 - 0.2 * xx], -1)
    x[h // 3:h // 2, w // 4:w // 2] = [0.8, 0.5, 0.3]                     # 一块暖色物体
    return np.clip(x + rng.normal(0, 0.03, x.shape), 0, 1).astype(np.float32)


def test_new_ops_change_and_stay_in_range():
    x = _scene()
    for o in (dict(texture=0.6), dict(clarity=0.6), dict(clarity=-0.6), dict(dehaze=0.6), dict(dehaze=-0.5),
              dict(sharpen=0.8), dict(denoise=0.7), dict(denoise_color=0.7),
              dict(grade={"shadow": [210, 0.6], "mid": [40, 0.3], "high": [50, 0.5], "balance": 0.2}),
              dict(curve=[[0, 0], [0.25, 0.18], [0.75, 0.85], [1, 1]]),
              dict(curve_b=[[0, 0.05], [1, 0.95]])):
        y = apply_ops(x, o)
        assert y.shape == x.shape and y.dtype == np.float32
        assert 0 <= y.min() and y.max() <= 1, o
        assert np.abs(y - x).mean() > 0.002, o


def test_denoise_reduces_noise_and_sharpen_adds_detail():
    x = _scene()
    import cv2
    noise = lambda im: (im - cv2.GaussianBlur(im, (0, 0), 3))[10:150, 380:680].std()
    assert noise(apply_ops(x, dict(denoise=1.0))) < noise(x) * 0.7
    assert noise(apply_ops(x, dict(denoise_color=1.0))) < noise(x)
    edge = lambda im: np.abs(np.diff(im.mean(-1), axis=1)).mean()
    assert edge(apply_ops(x, dict(sharpen=1.0))) > edge(x)


def test_curve_is_smooth_monotone_and_hits_points():
    pts = [[0, 0], [0.25, 0.15], [0.5, 0.5], [0.75, 0.88], [1, 1]]
    lut = curve_lut(pts)
    assert np.all(np.diff(lut) >= -1e-6)
    for a, b in pts:
        assert abs(lut[round(a * 1023)] - b) < 0.01
    assert np.allclose(curve_lut([[0, 0], [1, 1]]), np.linspace(0, 1, 1024), atol=1e-6)


def test_wb_picker_makes_patch_neutral():
    for rgb in ([0.56, 0.52, 0.46], [0.44, 0.48, 0.56], [0.5, 0.45, 0.5], [0.7, 0.7, 0.66], [0.62, 0.55, 0.42]):
        t, g = wb_from_patch(rgb)
        y = apply_ops(np.array([[rgb]], np.float32), dict(temp=t, tint=g))[0, 0]
        assert y.max() - y.min() < 0.02, (rgb, y)
    # 比钨丝灯还重的偏色超出范围：不能完全校正，但要明显更接近中性
    rgb = [0.8, 0.5, 0.2]
    t, g = wb_from_patch(rgb)
    y = apply_ops(np.array([[rgb]], np.float32), dict(temp=t, tint=g))[0, 0]
    assert t == -5 and y.max() - y.min() < 0.5 * (max(rgb) - min(rgb))


def test_preview_speed():
    """拖滑块时每次预览都要重新算：1400 像素宽、所有新功能一起开，也要在 1.5 秒内。"""
    x = _scene(933, 1400)
    o = dict(texture=0.3, clarity=0.3, dehaze=0.3, sharpen=0.4, denoise=0.3, denoise_color=0.3,
             grade={"shadow": [210, 0.4]}, curve=[[0, 0], [0.5, 0.55], [1, 1]],
             hsl={"Blue": [-5, 0.2, -0.1]}, vibrance=0.2)
    apply_ops(x, o)
    t = time.time()
    apply_ops(x, o)
    assert time.time() - t < 1.5
