import numpy as np

from attune.server import _TWEAK_KEYS, _clean_ops
from attune.styles import HSL_BANDS, apply_ops


def _hard_image():
    rng = np.random.default_rng(4)
    x = rng.random((96, 128, 3)).astype(np.float32)
    x[:16] = 0.0                                   # 死黑
    x[16:32] = 1.0                                 # 过曝
    x[32:48, :32] = (1, 0, 0)                      # 纯红、纯绿、纯蓝
    x[32:48, 32:64] = (0, 1, 0)
    x[32:48, 64:96] = (0, 0, 1)
    return x


def _extreme(hi: bool) -> dict:
    o = {k: (lim if hi else -lim) for k, lim in _TWEAK_KEYS.items()}
    o["curve"] = [[0, 1], [0.5, 0], [1, 1]] if hi else [[0, 0], [0.02, 1], [1, 1]]
    o["curve_r"] = [[0, 0], [1, 0]]
    o["grade"] = {"shadow": [200, 1], "mid": [90, 1], "high": [45, 1], "balance": 1 if hi else -1}
    o["hsl"] = {b: ([180, 1, 1] if hi else [-180, -1, -1]) for b in HSL_BANDS}
    return _clean_ops(o)


def test_every_slider_at_its_limit_still_gives_a_valid_image():
    x = _hard_image()
    for hi in (True, False):
        y = apply_ops(x.copy(), _extreme(hi))
        assert y.shape == x.shape
        assert np.isfinite(y).all()
        assert y.min() >= 0 and y.max() <= 1