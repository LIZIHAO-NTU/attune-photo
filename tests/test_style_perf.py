"""保留优化前的计算作为对照，只检查结果，不依赖机器速度。"""
import cv2
import numpy as np

from attune.styles import HSL_BANDS, _hsv, _luma, _rgb, apply_ops


def _image():
    x = np.random.default_rng(42).random((377, 181, 3), dtype=np.float32)
    x[0] = np.linspace(0, 1, x.shape[1])[:, None]
    x.flags.writeable = False
    return x


def _check(x, ops, expected):
    actual = apply_ops(x, ops)
    assert actual.shape == x.shape and actual.dtype == np.float32
    assert np.abs(actual - np.clip(expected, 0, 1)).max() < 1e-4


def test_hsl_matches_eight_band_weights():
    x = _image()
    # 覆盖红色跨 0°、各个折点及其两侧，另有随机色和灰阶。
    h = np.ones((3, 25, 3), np.float32)
    h[..., 0] = (np.arange(25) * 15 + np.array([[-0.01], [0], [0.01]])) % 360
    x = np.concatenate([x, np.resize(_rgb(h), (1, x.shape[1], 3))])
    settings = {key: [i * 8 - 30, (-1)**i * 0.8, i / 4 - 1] for i, key in enumerate(HSL_BANDS)}
    for ops in (settings, {"Red": [-30, 0.5, -1]}, {}):
        h = _hsv(x)
        centers = np.array(list(HSL_BANDS.values()), float)
        d = np.abs((h[..., 0, None] - centers + 180) % 360 - 180)
        w = np.clip(1 - d / 45, 0, 1)
        w = w / (w.sum(-1, keepdims=True) + 1e-6)
        dh, ds, dl = [sum(w[..., i] * ops.get(k, [0, 0, 0])[c] for i, k in enumerate(HSL_BANDS))
                      for c in range(3)]
        h[..., 0] = (h[..., 0] + dh) % 360
        h[..., 1] = np.clip(h[..., 1] * (1 + ds), 0, 1)
        h[..., 2] = np.clip(h[..., 2] * (1 + 0.5 * dl * h[..., 1]), 0, 1)
        _check(x, dict(hsl=ops), _rgb(h))


def test_split_matches_sequential_tints():
    x = _image()
    for bal in (-1, 0, 1):
        sp = dict(shadow=[225, 0.8], highlight=[40, 0.9], balance=bal)
        y = _rgb(_hsv(x))
        L = _luma(y)[..., None]
        mh = np.clip((L - 0.5 + 0.25 * bal) * 2, 0, 1)
        ms = np.clip((0.5 + 0.25 * bal - L) * 2, 0, 1)
        for key, m in (("shadow", ms), ("highlight", mh)):
            hue, s = sp[key]
            tint = _rgb(np.array([[[hue, 1, 1]]], np.float32))[0, 0]
            y = y + m * s * 0.35 * (tint - y.mean(-1, keepdims=True)) * (1 - np.abs(2 * L - 1) * 0.5)
        _check(x, dict(split=sp), y)


def test_grade_matches_rgb_broadcast():
    x = _image()
    for bal in (-1, 0, 1):
        g = dict(shadow=[215, 0.9], mid=[-40, 0.5], high=[410, 0.6], balance=bal)
        L = _luma(x)[..., None]
        p = 0.5 - 0.25 * bal
        ms = np.clip((p - L) / p, 0, 1) ** 1.5
        mh = np.clip((L - p) / (1 - p), 0, 1) ** 1.5
        mm = np.clip(1 - ms - mh, 0, 1)
        y = x
        for key, m in (("shadow", ms), ("mid", mm), ("high", mh)):
            hue, s = g[key]
            tint = _rgb(np.array([[[hue % 360, 1, 1]]], np.float32))[0, 0]
            y = y + m * s * 0.3 * (tint - tint.mean())
        _check(x, dict(grade=g), y)


def test_glow_matches_three_channel_blur():
    x = _image()
    for mix in (None, [0.35, 0.55, 0.1]):
        y = x if mix is None else np.repeat((x @ np.array(mix, np.float32))[..., None], 3, -1)
        b = cv2.GaussianBlur(y, (0, 0), max(y.shape[:2]) / 80)
        _check(x, dict(bw=mix, glow=0.7), 1 - (1 - y) * (1 - 0.7 * b))
