"""保留优化前的计算作为对照，只检查结果，不依赖机器速度。"""
import cv2
import numpy as np

from attune.styles import (HSL_BANDS, VIBRANCE, _along, _area_ev, _black_lut, _contrast_lut, _dehaze, _denoise, _hsv, _joined, _look_up, _luma,
                           _rgb, _thumb, _tone, _white_lut, apply_ops, curve_lut)


def _image():
    x = np.random.default_rng(42).random((377, 181, 3), dtype=np.float32)
    x[0] = np.linspace(0, 1, x.shape[1])[:, None]
    x.flags.writeable = False
    return x


def _check(x, ops, expected):
    before = x.copy()
    actual = apply_ops(x, ops)
    assert np.array_equal(x, before), ops
    assert actual.shape == x.shape and actual.dtype == np.float32
    error = np.abs(actual - np.clip(expected, 0, 1))
    # 单精度的末位不同时，曲线取整会差一格：只允许极少数像素这样
    assert (error > 1e-4).mean() < 1e-3 and error.max() < 0.01, (error.max(), ops)


def _colorful(x, k):
    """颜色离同样亮度的灰乘以 k 倍，快到边界时收住。"""
    L = _luma(x)
    room = np.minimum((1 - L) / np.maximum(x.max(-1) - L, 1e-6), L / np.maximum(L - x.min(-1), 1e-6)) - 1
    g, room = np.maximum(k - 1, 0), np.maximum(room, 1e-6)
    k = np.where(k > 1, 1 + g / (1 + (g / room) ** 4) ** .25, k)
    return np.clip(L[..., None] + (x - L[..., None]) * k[..., None], 0, 1).astype(np.float32)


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
        h = _hsv(_colorful(x, np.maximum(1 + ds, 0)))
        w = np.clip(1 - np.abs((h[..., 0, None] - centers + 180) % 360 - 180) / 45, 0, 1)
        w = w / (w.sum(-1, keepdims=True) + 1e-6)
        dh, dl = [sum(w[..., i] * ops.get(k, [0, 0, 0])[c] for i, k in enumerate(HSL_BANDS)) for c in (0, 2)]
        h[..., 0] = (h[..., 0] + dh) % 360
        h[..., 2] = np.clip(h[..., 2] * (1 + 0.5 * dl * h[..., 1]), 0, 1)
        _check(x, dict(hsl=ops), _rgb(h))


def test_split_matches_sequential_tints():
    x = _image()
    for bal in (-1, 0, 1):
        sp = dict(shadow=[225, 0.8], highlight=[40, 0.9], balance=bal)
        y = x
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


def _lin(x):
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)


def _srgb(x):
    x = np.clip(x, 0, 1)
    return np.where(x <= 0.0031308, 12.92 * x, 1.055 * x ** (1 / 2.4) - 0.055)


def _old_basic(x, o):
    x = x.astype(np.float32)
    seen = None
    if o.get("denoise") or o.get("denoise_color"):
        x = _denoise(x, max(0.0, o.get("denoise", 0.0)), max(0.0, o.get("denoise_color", 0.0)))
    first = _thumb(x)
    if o.get("exposure") or o.get("temp") or o.get("tint"):
        if o.get("exposure"):                                     # 档
            x = _tone(x, np.float32(o["exposure"]))
        lin = _lin(x)
        t, g = o.get("temp", 0.0), o.get("tint", 0.0)             # -1..1：暖 / 品红
        lin = lin * np.array([2 ** (0.25 * t), 2 ** (-0.25 * g), 2 ** (-0.25 * t)], np.float32)
        x = _srgb(lin).astype(np.float32)
    if o.get("dehaze"):
        x = _dehaze(x, float(o["dehaze"])).astype(np.float32)
        first = None
    # 对比度、白色看整张照片走到这一步时有多亮，在小图上量
    keys = ("highlights", "shadows", "black", "fade") + (("exposure", "temp", "tint") if first is not None else ())
    if o.get("contrast") or o.get("whites"):
        seen = _old_basic(_thumb(x) if first is None else first, {k: o[k] for k in keys if k in o})
    if o.get("highlights") or o.get("shadows"):                    # 效果本身由 test_tone_sliders.py 守着，这里只看顺序
        high, low = float(o.get("highlights", 0.0)), float(o.get("shadows", 0.0))
        dim, lit = _area_ev(_luma(x).astype(np.float32), high, low)
        if low:
            x = _tone(x, dim)
        if high:
            x = _tone(x, lit, 0.25 if high < 0 else 0.0)
    if o.get("fade"):                                              # 抬黑（胶片感）
        x = o["fade"] + (1 - o["fade"]) * x
    tones = []
    if o.get("black"):
        tones.append((_black_lut(round(float(o["black"]) / 2, 4)), 0.5 if o["black"] > 0 else 0.0))
    if o.get("whites"):
        v = round(float(o["whites"]) / 2, 4)
        tones.append((_white_lut(v, round(float(np.percentile(seen.min(-1), 99)), 4) if v > 0 else 0), 0.5 if v < 0 else 0.0))
        seen = _along(seen, _look_up(tones[-1][0]), tones[-1][1])
    if o.get("contrast"):                                          # -1..1
        tones.append((_contrast_lut(round(float(o["contrast"]), 4), round(float(_luma(seen).mean()), 4)), 0.0))
    for f, even in _joined(tones):
        x = _along(x, f, even)
    if "curve" in o:                                               # [[x, y], ...] 0..1
        lut = curve_lut(o["curve"])
        x = lut[np.clip(np.rint(np.clip(x, 0, 1) * 1023), 0, 1023).astype(np.int32)]
    for ch, key in enumerate(("curve_r", "curve_g", "curve_b")):
        if key in o:
            lut = curve_lut(o[key])
            x[..., ch] = lut[np.rint(np.clip(x[..., ch], 0, 1) * 1023).astype(np.int32)]
    np.clip(x, 0, 1, out=x)
    if "saturation" in o or "vibrance" in o:
        h, v, s = _hsv(x)[..., 0], o.get("vibrance", 0), _hsv(x)[..., 1]
        w = 0.9 + (np.interp(h, *VIBRANCE) - 0.9) * np.minimum(s / 0.15, 1)
        k = 1 + v * w * np.sqrt(1 - s) if v > 0 else np.maximum(1 + 1.08 * v * (1 - 0.22 * s), 0)
        x = _colorful(x, k * (1 + o.get("saturation", 0)))
    if o.get("vignette"):                                          # -1..1，负 = 压暗四角
        hh, ww = x.shape[:2]
        yy, xx = np.mgrid[0:hh, 0:ww]
        r = np.hypot((xx - ww / 2) / (ww / 2), (yy - hh / 2) / (hh / 2)) / np.sqrt(2)
        x = x * (1 + o["vignette"] * np.clip(r - 0.3, 0, 1) ** 2 * 1.5)[..., None]
    if o.get("grain"):                                             # 0..1，固定种子 = 同一张图每次结果相同
        rng = np.random.default_rng(0)
        n = cv2.GaussianBlur(rng.normal(0, 1, x.shape[:2]).astype(np.float32), (0, 0), 0.7)
        L = _luma(x)[..., None]
        x = x + o["grain"] * 0.08 * n[..., None] * (1 - np.abs(2 * L - 1))
    return np.clip(x, 0, 1, out=x).astype(np.float32, copy=False)


def _random_basic(rng):
    ops = {k: rng.uniform(-1, 1) for k in (
        "temp", "tint", "highlights", "shadows", "whites", "black", "contrast",
        "vibrance", "saturation", "vignette")}
    ops.update(exposure=rng.uniform(-3, 3), fade=rng.uniform(0, 0.1), grain=rng.random())
    for key in ("curve", "curve_r", "curve_g", "curve_b"):
        ops[key] = [[0, 0], [0.25, rng.random()], [0.7, rng.random()], [1, 1]]
    return ops


def test_basic_sliders_match_original():
    rng = np.random.default_rng(734)
    x = _image().copy()
    for _ in range(3):
        for key, value in _random_basic(rng).items():
            ops = {key: value}
            _check(x, ops, _old_basic(x, ops))


def test_basic_combinations_match_original():
    rng = np.random.default_rng(287)
    for i in range(12):
        x = rng.random((183 + i, 199, 3), dtype=np.float32)
        ops = _random_basic(rng)
        if i % 3:
            ops = {k: v for k, v in ops.items() if rng.random() < 0.65}
        _check(x, ops, _old_basic(x, ops))


def test_double_precision_settings_before_curves():
    # 从数组取出的参数可能是 NumPy 双精度标量。过早写回单精度会改变曲线分档。
    rng = np.random.default_rng(10)
    for _ in range(3):
        x = rng.random((330, 475, 3), dtype=np.float32)
        ops = _random_basic(rng)
        for key in ("vibrance", "saturation", "grain", "vignette"):
            del ops[key]
        ops = {k: np.float64(v) if isinstance(v, float) else v for k, v in ops.items()}
        _check(x, ops, _old_basic(x, ops))


def test_basic_order_with_denoise_and_dehaze():
    rng = np.random.default_rng(435)
    x = rng.random((319, 407, 3), dtype=np.float32)
    for extra in (dict(dehaze=0.4), dict(denoise=0.2), dict(denoise_color=0.3, dehaze=-0.5)):
        ops = dict(_random_basic(rng), **extra)
        _check(x, ops, _old_basic(x, ops))


def test_basic_curve_rounding_and_repeated_previews():
    rng = np.random.default_rng(19)
    x = rng.random((521, 1023, 3), dtype=np.float32)
    # 半档边界、线性光转换拐点和两端值，另测非连续的只读输入。
    x[0] = ((np.arange(1023) + 0.5) / 1023)[:, None]
    x[1, :4] = np.array([0, 0.04045, 0.0031308, 1])[:, None]
    x = x[:, ::-1]
    x.flags.writeable = False
    ops = _random_basic(rng)
    for settings in ({"curve": ops["curve"]}, ops, dict(ops, contrast=-0.6, grain=0.8, vignette=0.4)):
        _check(x, settings, _old_basic(x, settings))
