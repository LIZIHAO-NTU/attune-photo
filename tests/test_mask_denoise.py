"""局部降噪：蒙版里的「降噪」只作用在选中的地方（例如只给夜空降噪，主体保持锐利）。"""
import numpy as np

from attune.masks import apply, clean
from attune.server import _clean_ops


def test_denoise_inside_a_mask_only():
    rng = np.random.default_rng(3)
    H, W = 400, 600
    x = np.clip(0.3 + rng.normal(0, 0.05, (H, W, 3)), 0, 1).astype(np.float32)
    masks = clean([dict(id="m1", ops={"denoise": 1.0, "denoise_color": 1.0},
                        parts=[dict(kind="linear", x0=0.35, y0=0.5, x1=0.45, y1=0.5)])], _clean_ops)
    y = apply(x.copy(), masks, x, None, None)
    left, right = slice(0, int(0.3 * W)), slice(int(0.5 * W), W)
    assert np.std(y[:, left]) < 0.5 * np.std(x[:, left])             # 选中的一边噪点明显少了
    assert np.abs(y[:, right] - x[:, right]).max() < 1e-6             # 没选中的一边一点不动