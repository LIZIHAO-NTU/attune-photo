"""「整张不清晰」「抖动」不能冤枉晚霞剪影这类边缘少的画面。"""
import cv2
import numpy as np
from PIL import Image

from attune import cull, tech


def _silhouette(blur=0.0):
    """晚霞下的城市剪影：上面大片平滑的天，下面一排高低不一的黑楼。"""
    rng = np.random.default_rng(1)
    h, w = 683, 1024
    x = np.zeros((h, w), np.float32) + np.linspace(200, 150, h, dtype=np.float32)[:, None]
    top = h * 2 // 3
    for c in range(0, w, 40):
        hb = int(rng.integers(20, 160))
        x[top - hb:, c:c + 36] = 20
    if blur:
        x = cv2.GaussianBlur(x, (0, 0), blur)
    return Image.fromarray(np.clip(x, 0, 255).astype(np.uint8)).convert("RGB")


def test_edge_width_tells_crisp_from_defocused():
    crisp = tech.measure(_silhouette())["edge_width"]
    soft = tech.measure(_silhouette(2.5))["edge_width"]
    assert crisp < cull.EDGE_SOFT < soft


def test_crisp_silhouette_with_low_texture_is_not_called_blurry():
    ref = dict(sharp_p10=0.2, sharp_p50=0.25)
    base = dict(sharp_peak=0.12, motion=0.3, motion_dir=0.3, clip_hi=0, clip_lo=0)
    assert cull.tech_problems(dict(base, edge_width=2.4), ref) == []
    assert cull.tech_problems(dict(base, edge_width=3.4), ref)
    assert cull.tech_problems(base, ref)                     # 旧项目没有边缘宽度：照旧判断


def test_shake_needs_one_direction():
    ref = dict(sharp_p10=0.1, sharp_p50=0.25)
    base = dict(sharp_peak=0.2, motion=0.75, edge_width=2.5, clip_hi=0, clip_lo=0)
    assert cull.tech_problems(dict(base, motion_dir=0.35), ref) == []     # 玻璃倒影：方向各不相同
    assert cull.tech_problems(dict(base, motion_dir=0.9), ref)
