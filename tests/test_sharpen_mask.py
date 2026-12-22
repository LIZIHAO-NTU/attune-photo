"""锐化蒙版：平滑的天空（和上面的噪点）不锐化，明显的边缘照样锐化；预览和导出大图一致。"""
import cv2
import numpy as np

from attune.styles import apply_ops, sharpen_mask


def _scene(w=1400, seed=0):
    h = w * 2 // 3
    rng = np.random.default_rng(seed)
    x = np.full((h, w, 3), 0.55, np.float32)
    x[: h // 2] = (0.45, 0.6, 0.85)                                   # 天空
    for i in range(0, w, w // 14):                                    # 地面：一排硬边的楼
        x[h // 2:, i: i + w // 28] = 0.2
    x = cv2.GaussianBlur(x, (0, 0), w / 1400)
    return np.clip(x + rng.normal(0, 0.015, x.shape).astype(np.float32), 0, 1)


def _gain(x, y, rows):
    return float(np.std(y[rows] - x[rows]))


def test_mask_keeps_sky_noise_out_but_sharpens_edges():
    x = _scene()
    h = x.shape[0]
    sky, ground = slice(20, h // 2 - 20), slice(h // 2 + 20, h - 20)
    plain = apply_ops(x, {"sharpen": 1.0})
    masked = apply_ops(x, {"sharpen": 1.0, "sharpen_mask": 0.6})
    assert _gain(x, masked, sky) < 0.25 * _gain(x, plain, sky)       # 天空的噪点基本不动
    assert _gain(x, masked, ground) > 0.5 * _gain(x, plain, ground)   # 楼的边缘照样锐化
    assert sharpen_mask(x, 0) is None
    assert np.array_equal(apply_ops(x, {"sharpen": 1.0, "sharpen_mask": 0}), plain)


def test_mask_is_the_same_in_preview_and_full_size():
    big = _scene(5600)                                                # 预览就是同一张大图缩小来的
    small = cv2.resize(big, (1400, big.shape[0] * 1400 // 5600), interpolation=cv2.INTER_AREA)
    for m in (0.3, 0.6, 1.0):
        a, b = sharpen_mask(small, m).mean(), sharpen_mask(big, m).mean()
        assert abs(a - b) < 0.05, (m, a, b)