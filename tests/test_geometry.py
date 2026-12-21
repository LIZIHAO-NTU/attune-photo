import numpy as np
from PIL import Image, ImageDraw

from attune import geometry as G


def test_clean_rejects_bad_and_full():
    assert G.clean(None) is None
    assert G.clean({"x": "a"}) is None
    assert G.clean(dict(x=0, y=0, w=1, h=1, angle=0)) is None          # 全图不转 = 没有裁剪
    c = G.clean(dict(x=-1, y=0.5, w=2, h=0.8, angle=99))
    assert c["x"] == 0 and c["w"] == 1 and c["angle"] == G.MAX_ANGLE and c["y"] + c["h"] <= 1


def test_apply_crop_box():
    x = np.zeros((100, 200, 3), np.float32)
    x[:, 100:] = 1
    y = G.apply(x, dict(x=0.5, y=0.1, w=0.5, h=0.5, angle=0))
    assert y.shape == (50, 100, 3) and y.min() == 1


def test_fit_removes_black_corners():
    W, H = 300, 200
    c = G.fit(dict(x=0, y=0, w=1, h=1, angle=8), W, H)
    assert G.valid(c, W, H) and c["w"] < 1
    assert abs(c["w"] * W / (c["h"] * H) - 1.5) < 0.01                   # 比例不变
    x = np.ones((H, W, 3), np.float32)
    y = G.apply(x, c)
    assert y.min() > 0.99                                                # 转过之后框里没有黑角


def _building(tilt_deg):
    """一排竖直的楼边（左右两边都有），整张照片顺时针歪了 tilt_deg 度。"""
    im = Image.new("RGB", (900, 600), (180, 190, 200))
    d = ImageDraw.Draw(im)
    for x in (120, 260, 380, 520, 640, 780):
        d.rectangle([x, 60, x + 40, 560], fill=(60, 55, 50))
    return im.rotate(-tilt_deg, resample=Image.Resampling.BICUBIC, fillcolor=(180, 190, 200))


def test_level_angle_from_verticals():
    a = G.level_angle(_building(2.0))
    assert a is not None and abs(a - 2.0) < 0.4
    y = G.apply(np.asarray(_building(2.0), np.float32) / 255, G.fit(dict(x=0, y=0, w=1, h=1, angle=a), 900, 600))
    assert abs(G.level_angle(Image.fromarray((y * 255).astype(np.uint8))) or 0) < 0.3
    assert G.level_angle(_building(0.0)) == 0.0


def test_level_angle_ignores_lone_horizon():
    """只有一条斜的横线（可能是透视）：不乱转。"""
    import math
    im = Image.new("RGB", (800, 533), (70, 120, 190))
    t = math.tan(math.radians(3))
    ImageDraw.Draw(im).polygon([(0, 260), (800, 260 + 800 * t), (800, 533), (0, 533)], fill=(20, 50, 70))
    assert G.level_angle(im) is None


def test_level_angle_none_without_lines():
    rng = np.random.default_rng(0)
    im = Image.fromarray((rng.random((300, 400, 3)) * 40 + 100).astype(np.uint8))
    assert G.level_angle(im) is None

def test_level_angle_low_angle_building():
    """仰拍的楼：竖线向上汇聚成梯形，不能当成歪；整张再歪 1.5° 时要认出来。"""
    def keystone(tilt):
        im = Image.new("RGB", (900, 600), (190, 200, 210))
        d = ImageDraw.Draw(im)
        for xb in (100, 230, 360, 540, 670, 800):
            k = (560 - 60) / (560 + 900)
            xt, xt2 = xb + (450 - xb) * k, xb + 30 + (450 - xb - 30) * k
            d.polygon([(xb, 560), (xb + 30, 560), (xt2, 60), (xt, 60)], fill=(50, 45, 40))
        return im.rotate(-tilt, resample=Image.Resampling.BICUBIC, fillcolor=(190, 200, 210))
    assert abs(G.level_angle(keystone(0)) or 0) < 0.3
    a = G.level_angle(keystone(1.5))
    assert a is not None and abs(a - 1.5) < 0.3
