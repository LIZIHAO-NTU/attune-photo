import cv2
import numpy as np

from attune import noise_pref
from attune.denoise import denoise, split
from attune.styles import apply_ops


def _photo(h=480, w=720):
    """有渐变、色块、细线和纹理的合成照片。"""
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    x = np.stack([0.25 + 0.5 * xx / w, 0.3 + 0.4 * yy / h, 0.6 - 0.3 * xx / w], -1)
    x[100:260, 80:300] = [0.75, 0.3, 0.2]
    x[300:304, 40:680] = 0.95
    x[320:440, 60:320] += 0.12 * np.sin(xx[320:440, 60:320] * 0.9)[..., None]
    return np.clip(cv2.GaussianBlur(x, (0, 0), 0.6), 0, 1)


def _psnr(a, b):
    return -10 * np.log10(((a - b) ** 2).mean())


def test_removes_noise_but_leaves_clean_photo_alone():
    q = _photo()
    rng = np.random.default_rng(0)
    for s in (0.03, 0.08):
        z = np.clip(q + rng.normal(0, s, q.shape), 0, 1).astype(np.float32)
        assert _psnr(denoise(z, 0.5, 1), q) > _psnr(z, q) + 4
    assert _psnr(denoise(q, 0.5, 1), q) > 42


def test_keeps_colour_edges_and_brightness():
    q = _photo()
    z = np.clip(q + np.random.default_rng(1).normal(0, 0.08, q.shape), 0, 1).astype(np.float32)
    d = denoise(z, 1, 1)
    inside, outside = d[120:240, 288:296].mean((0, 1)), d[120:240, 304:312].mean((0, 1))
    assert np.abs(inside - q[120:240, 288:296].mean((0, 1))).max() < 0.02
    assert np.abs(outside - q[120:240, 304:312].mean((0, 1))).max() < 0.02
    assert np.abs(d.mean((0, 1)) - z.mean((0, 1))).max() < 0.004


def test_slider_is_gradual_and_input_untouched():
    q = _photo()
    z = np.clip(q + np.random.default_rng(2).normal(0, 0.06, q.shape), 0, 1).astype(np.float32)
    keep = z.copy()
    change = [np.abs(apply_ops(z, {"denoise": v} if v else {}) - z).mean() for v in (0, 0.02, 0.25, 0.5, 1)]
    assert change[0] == 0 and all(b > a for a, b in zip(change, change[1:]))
    assert change[1] < 0.3 * change[4]                                         # 刚拉一点不会突然跳变
    assert np.array_equal(z, keep)


def test_odd_and_tiny_sizes():
    rng = np.random.default_rng(3)
    for h, w in ((67, 301), (131, 65), (20, 30), (8, 900)):
        x = rng.random((h, w, 3)).astype(np.float32)
        y = denoise(x, 1, 1)
        assert y.shape == x.shape and np.isfinite(y).all() and 0 <= y.min() and y.max() <= 1
    for v in (0.0, 1.0):
        x = np.full((200, 300, 3), v, np.float32)
        assert np.abs(denoise(x, 1, 1) - x).max() < 1e-3


def test_habit_follows_iso_and_needs_enough_photos():
    past = [(400, 0.1), (500, 0.12), (400, 0.1), (6400, 0.5), (8000, 0.55), (6400, 0.5), (12800, 0.7)]
    assert noise_pref.suggest(400, past)["value"] == 0.1
    assert noise_pref.suggest(6400, past)["value"] == 0.5
    assert noise_pref.suggest(100, past) is None
    assert noise_pref.suggest(None, past) is None and noise_pref.suggest(400, []) is None
    assert noise_pref.suggest(6400, past + [(6400, 1.0)])["value"] <= 0.55     # 偶尔一次不会带偏


def test_habit_uses_last_choice_of_each_photo():
    ev = [dict(kind="style_choice", shot=1, tweak={"denoise": 0.9}), dict(kind="style_choice", shot=1, tweak={"denoise": 0.4}),
          dict(kind="style_choice", shot=2, tweak={"denoise": 0.3}), dict(kind="style_choice", shot=2, tweak={}),
          dict(kind="keep", shot=3), dict(kind="style_choice", shot=4),
          dict(kind="style_choice", shot=5, tweak={"denoise": 0.5}), dict(kind="style_choice", shot=5, tweak={}, via="apply")]
    assert noise_pref.choices(ev) == {1: 0.4, 5: 0.5}               # 套用风格不会抹掉降噪记录

def test_split_keeps_other_adjustments():
    t = {"denoise": 0.3, "exposure": 0.5}
    assert split(t) == ((0.3, 0.6), {"exposure": 0.5}) and t == {"denoise": 0.3, "exposure": 0.5}
    assert split({"denoise_color": 0.4}) == ((0.0, 0.4), {})
    assert split(None) == ((0.0, 0.0), {})


def test_mask_preview_uses_the_denoised_photo():
    import types
    from attune import server
    app = server.App.__new__(server.App)
    seen = []
    app.healed = lambda sid, size, spots, noise=(0.0, 0.0): seen.append(noise) or np.zeros((10, 10, 3), np.float32)
    app._drafts = {"tok": ([], [])}
    app._finder, app.people = None, types.SimpleNamespace(ready=lambda: False)
    assert app.mask_check(1, "tok", (0.4, 0.8)) == [] and seen == [(0.4, 0.8)]
