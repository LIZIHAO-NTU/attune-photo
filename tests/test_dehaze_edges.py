"""去除薄雾：天空和山、树交界的地方不能有白边。"""
import numpy as np

from attune.styles import apply_ops


def test_no_bright_ring_around_the_skyline():
    h, w = 600, 900
    x = np.empty((h, w, 3), np.float32)
    x[:] = np.linspace(0.62, 0.72, h, dtype=np.float32)[:, None, None] * np.array([0.93, 1.0, 1.08], np.float32)
    x[300:, 300:600] = 0.12                                    # 天空前面一块深色的山
    for amount in (0.5, 1.0):
        out = apply_ops(x, dict(dehaze=amount)).mean(-1)
        near, far = out[250:290, 350:550].mean(), out[250:290, :120].mean()
        assert abs(near - far) < 0.06, (amount, near, far)


def test_dehaze_still_clears_haze():
    rng = np.random.default_rng(0)
    clear = np.repeat(np.repeat(rng.random((30, 45, 3)), 20, 0), 20, 1).astype(np.float32) * 0.8
    haze = clear * 0.5 + 0.45
    out = apply_ops(haze, dict(dehaze=0.8))
    assert out.std() > haze.std() * 1.3
