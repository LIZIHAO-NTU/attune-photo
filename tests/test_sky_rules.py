import numpy as np

from attune import segment as S
from attune.masks import Unavailable


def _sky(h, w):
    t = np.linspace(0, 1, h, dtype=np.float32)[:, None, None]
    return np.broadcast_to((0.45 + 0.25 * t) * np.array([0.75, 0.85, 1.0], np.float32), (h, w, 3)).copy()


def _ripples(h, w, seed=0):
    rng = np.random.default_rng(seed)
    import cv2
    n = cv2.GaussianBlur(rng.normal(0, 1, (h, w)).astype(np.float32), (0, 0), 1.2)
    base = np.array([0.35, 0.45, 0.55], np.float32)
    return np.clip(base + 0.08 * n[..., None], 0, 1)


def _none(x):
    try:
        S.sky(x)
    except Unavailable:
        return True
    return False


def test_sky_above_water_stops_at_the_horizon():
    x = np.concatenate([_sky(200, 480), _ripples(160, 480)])
    a = S.sky(x)
    assert a[:180].mean() > 0.9 and a[220:].mean() < 0.1


def test_whole_frame_of_sky_is_sky():
    assert S.sky(_sky(320, 480)).mean() > 0.95


def test_red_wall_and_water_are_not_sky():
    wall = np.zeros((320, 480, 3), np.float32) + np.array([0.75, 0.15, 0.12], np.float32)
    wall[200:] = (0.3, 0.3, 0.3)
    assert _none(wall)
    assert _none(_ripples(320, 480, 3))
