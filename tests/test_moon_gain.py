"""大片漆黑、只有月亮或远处灯火亮着的照片，也要和相机直出一样亮。"""
import numpy as np

from attune.benshe import _camera_gain


def _night(size):
    raw = np.full((340, 512), 0.0008, np.float32)
    raw[100:100 + size, 200:200 + size] = 0.06
    return raw * 2.9, raw


def test_small_moon_is_matched():
    for size in (9, 20, 80):
        assert abs(_camera_gain(*_night(size)) - 2.9) < 0.01, size


def test_nothing_to_compare():
    black = np.zeros((340, 512), np.float32)
    assert _camera_gain(black, black) == 1.0
