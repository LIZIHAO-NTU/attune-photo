"""导出的清晰度：RAW 完整解码时还原轻微模糊；平坦处、亮灯边、高感光度要克制。"""
import cv2
import numpy as np

from attune import capture, geometry


def _scene(noise=0.0):
    rng = np.random.default_rng(3)
    y = np.full((700, 700), 0.18, np.float32)
    for k in range(20, 330, 6):                                   # 左边细条纹，右边平坦
        y[60:640, k:k + 3] = 0.3
    y = cv2.GaussianBlur(y, (0, 0), 0.7)
    y = y * (1 + noise * rng.standard_normal(y.shape).astype(np.float32))
    return np.repeat(np.maximum(y, 0)[..., None], 3, 2)


def _contrast(x):
    return float(x[200:500, 100:300, 1].std())


def test_fine_detail_comes_back_and_flat_areas_stay():
    x = _scene(0.02)
    z = capture.restore(x, iso=100)
    assert _contrast(z) > 1.08 * _contrast(x)
    flat = np.s_[100:600, 420:680]
    assert z[flat].std() < 1.1 * x[flat].std()
    assert np.abs(cv2.blur(z, (31, 31)) - cv2.blur(x, (31, 31)))[60:-60, 60:-60].max() < 0.01      # 整体亮度、颜色不变
    gain = [_contrast(capture.restore(x, iso=i, ai=a)) for i, a in ((800, 0), (3200, 0), (12800, 0), (12800, 1))]
    assert gain[0] > gain[1] > gain[2] > _contrast(x) and abs(gain[3] - gain[0]) < 1e-6


def test_no_dark_ring_around_blown_lamps():
    y = np.full((600, 600), 0.05, np.float32)
    cv2.circle(y, (300, 300), 60, 1.0, -1)
    x = np.repeat(cv2.GaussianBlur(y, (0, 0), 0.7)[..., None], 3, 2)
    for white in (1.0, 0.5, 4.0):
        z = capture.restore(x * white, white) / white
        assert z.min() > 0.045 and z.max() < 1.03


def test_strips_match_the_whole_picture():
    from unittest.mock import patch
    x = _scene(0.03)
    big = np.concatenate([x, x], 0)                                # 1400 行：分成好几条
    with patch("attune.benshe.by_rows", lambda f, h, step=0: f(slice(0, h))):
        whole = capture.restore(big)
    assert np.abs(capture.restore(big) - whole).max() < 1e-4


def test_straightening_keeps_fine_lines():
    y = np.zeros((600, 600), np.float32) + 0.3
    y[:, ::5] = 0.7
    x = np.repeat(y[..., None], 3, 2)
    z = geometry.apply(x, dict(x=.1, y=.1, w=.8, h=.8, angle=1.3))
    assert z.std() > 0.86 * x.std()


def test_only_the_develop_step_restores():
    """合成全景、HDR 用的底片不做，免得叠加。"""
    import inspect
    from attune import benshe
    assert inspect.signature(benshe.decode_linear).parameters["sharp"].default is False
