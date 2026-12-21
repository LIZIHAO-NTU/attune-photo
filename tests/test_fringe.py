import cv2
import numpy as np

from attune import fringe as F
from attune.styles import apply_ops


def _chroma(x):
    lab = cv2.cvtColor(np.ascontiguousarray(x, np.float32), cv2.COLOR_RGB2LAB)
    return np.hypot(lab[..., 1], lab[..., 2])


def _scene():
    """左半边：亮天空前的暗树枝，枝的边上一条紫边；右半边：一大块紫色的花。"""
    x = np.zeros((300, 600, 3), np.float32)
    x[:, :300] = (0.95, 0.96, 0.98)                       # 很亮的天空
    x[120:180, 40:260] = (0.12, 0.1, 0.1)                 # 暗树枝
    x[118:120, 40:260] = (0.45, 0.2, 0.6)                 # 紫边（枝和天的交界，暗的一侧，预览尺寸下一两个像素宽）
    x[180:182, 40:260] = (0.45, 0.2, 0.6)
    x[:, 300:] = (0.15, 0.3, 0.12)                        # 草地
    x[60:240, 360:560] = (0.55, 0.25, 0.65)               # 一大片紫花
    return x


def test_fringe_next_to_bright_edge_goes_grey():
    x = _scene()
    y = F.defringe(x, 1.0)
    band = (slice(118, 120), slice(60, 240))
    assert _chroma(y)[band].mean() < 0.4 * _chroma(x)[band].mean()
    flower = (slice(100, 200), slice(400, 520))
    assert np.abs(y[flower] - x[flower]).max() < 0.01      # 大片紫花不动
    sky = (slice(10, 100), slice(10, 290))
    assert np.abs(y[sky] - x[sky]).max() < 0.01            # 天空不动


def test_blue_sky_and_green_without_slider_untouched():
    x = _scene()
    x[:110, :300] = (0.55, 0.7, 0.95)                      # 蓝天不是紫边
    y = F.defringe(x, 1.0, 0.0)
    assert np.abs(y[:100, :300] - x[:100, :300]).max() < 0.01
    assert F.defringe(x, 0.0, 0.0) is x


def test_slider_runs_in_the_pipeline_and_scales_with_size():
    x = _scene()
    y = apply_ops(x.copy(), {"defringe": 1.0})
    z = apply_ops(x.copy(), {})
    band = (slice(118, 120), slice(60, 240))
    assert _chroma(y)[band].mean() < 0.5 * _chroma(z)[band].mean()
    assert F._radius(np.zeros((4000, 6000, 3))) > F._radius(np.zeros((900, 1400, 3)))   # 导出大图时按比例放宽
