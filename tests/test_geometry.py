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


def test_level_angle_finds_tilted_horizon():
    im = Image.new("RGB", (800, 533), (70, 120, 190))
    d = ImageDraw.Draw(im)
    # 海平线向右下倾斜 3°（图像 y 向下）
    import math
    t = math.tan(math.radians(3))
    d.polygon([(0, 260), (800, 260 + 800 * t), (800, 533), (0, 533)], fill=(20, 50, 70))
    a = G.level_angle(im)
    assert a is not None and abs(a - 3) < 0.5
    # 转回来之后，左右两端的海平线高度应该一致
    y = G.apply(np.asarray(im, np.float32) / 255, dict(x=0, y=0, w=1, h=1, angle=a))
    col = lambda xx: int(np.argmax(y[:, xx, 2] < 0.5))
    assert abs(col(150) - col(650)) <= 3


def test_level_angle_none_without_lines():
    rng = np.random.default_rng(0)
    im = Image.fromarray((rng.random((300, 400, 3)) * 40 + 100).astype(np.uint8))
    assert G.level_angle(im) is None
