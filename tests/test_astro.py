"""星空：去光污染。用模拟的星空测：底下一大片橙色光污染、满天星星、黑色地面上几盏灯。"""
import numpy as np

from attune.astro import skyglow
from attune.benshe import linear_to_srgb, srgb_to_linear


def _night(seed=1, H=600, W=900):
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    v, u = yy / H, xx / W
    glow = (0.004 + 0.05 * v ** 2 + 0.015 * u)[..., None] * np.array([1.0, 0.7, 0.45], np.float32)   # 越往下越亮、偏橙
    lin = np.full((H, W, 3), 0.002, np.float32) + glow
    stars = np.zeros((H, W), np.float32)
    ys, xs = rng.integers(0, int(H * 0.75), 400), rng.integers(0, W, 400)
    stars[ys, xs] = rng.uniform(0.2, 0.8, 400)
    import cv2
    stars = cv2.GaussianBlur(stars, (0, 0), 0.8) * 6
    lin += stars[..., None]
    ground = yy > H * 0.8
    lin[ground] = 0.003                                                     # 地面剪影
    lin[ground & (np.abs(xx - W * 0.3) < 4) & (yy < H * 0.83)] = 0.6        # 地面上的灯
    lin += rng.normal(0, 0.0008, lin.shape).astype(np.float32)
    return linear_to_srgb(np.clip(lin, 0, 1)), ground, stars > 0.05


def test_skyglow_flattens_the_sky_and_removes_the_orange_cast():
    x, ground, star = _night()
    x0 = x.copy()
    y = skyglow(x, 1.0)
    assert np.array_equal(x, x0)                                            # 不改输入
    sky = ~ground & ~star
    lin_x, lin_y = srgb_to_linear(x), srgb_to_linear(y)
    H = x.shape[0]
    top, low = sky.copy(), sky.copy()
    top[int(H * 0.3):] = False
    low[:int(H * 0.6)] = False
    gap_before = lin_x[low].mean() - lin_x[top].mean()
    gap_after = lin_y[low].mean() - lin_y[top].mean()
    assert abs(gap_after) < 0.2 * gap_before, (gap_before, gap_after)       # 上下亮度差去掉八成以上
    cast = lambda im, m: im[m].mean(0)[0] - im[m].mean(0)[2]
    assert abs(cast(lin_y, low) - cast(lin_y, top)) < 0.25 * abs(cast(lin_x, low) - cast(lin_x, top))   # 下面不再比上面更橙
    # 星星还在：比周围亮的量基本不变
    assert (lin_y[star].mean() - lin_y[sky].mean()) > 0.8 * (lin_x[star].mean() - lin_x[sky].mean())
    # 地面没被压成死黑，灯还亮着
    dark = ground & (lin_x.max(-1) < 0.05)
    assert abs(lin_y[dark].mean() - lin_x[dark].mean()) < 0.1 * lin_x[dark].mean()     # 地面剪影基本不动
    assert np.isfinite(y).all() and y.min() >= 0 and y.max() <= 1


def test_skyglow_leaves_photos_without_a_sky_alone_and_zero_is_noop():
    x, _, _ = _night()
    assert skyglow(x, 0.0) is x
    rng = np.random.default_rng(3)
    wall = np.clip(rng.normal(0.4, 0.15, (300, 400, 3)), 0, 1).astype(np.float32)   # 没有天空的照片
    assert skyglow(wall, 1.0) is wall