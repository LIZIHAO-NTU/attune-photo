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


def _clouds(h, w, seed=1):
    """晚霞：大半是有纹理的云，云缝里是平滑的天。"""
    import cv2
    rng = np.random.default_rng(seed)
    x = _sky(h, w) * np.array([1.15, 1.0, 0.95], np.float32)
    n = cv2.GaussianBlur(rng.normal(0, 1, (h, w)).astype(np.float32), (0, 0), 1.5)
    cloud = cv2.GaussianBlur((rng.random((h // 20, w // 20)) > 0.35).astype(np.float32), (0, 0), 0.6)
    cloud = cv2.resize(cloud, (w, h), interpolation=cv2.INTER_LINEAR)[..., None]
    return np.clip(x + cloud * (0.06 + 0.12 * n[..., None]), 0, 1)


def test_textured_sunset_clouds_are_still_sky():
    ground = np.zeros((140, 480, 3), np.float32) + np.array([0.18, 0.16, 0.14], np.float32)
    x = np.concatenate([_clouds(220, 480), ground])
    a = S.sky(x)
    assert a[:200].mean() > 0.85 and a[240:].mean() < 0.1


def test_bright_sea_joined_to_the_sky_is_cut_at_the_horizon():
    sea = _ripples(180, 480, 5) * 1.35                   # 远处反光的海：偏亮、偏蓝、到处是波纹，比天空还大
    pier = np.zeros((60, 480, 3), np.float32) + 0.45     # 最下面是码头，天空没连到底
    x = np.clip(np.concatenate([_sky(80, 480) * 1.3, sea, pier]), 0, 1)
    a = S.sky(x)
    assert a[:60].mean() > 0.9 and a[100:250].mean() < 0.15


def _night(h=360, w=480, seed=2):
    """夜景：上面是暗而平滑的夜空，下面是一排亮灯的楼，再下面是暗的水。"""
    rng = np.random.default_rng(seed)
    x = np.zeros((h, w, 3), np.float32) + np.linspace(0.015, 0.04, h, dtype=np.float32)[:, None, None] * np.array([0.8, 0.85, 1.0], np.float32)
    top = h * 5 // 9
    for c in range(0, w, 24):                                   # 楼：高低不一的暗块，上面有亮窗
        hb = int(rng.integers(30, 90))
        x[top - hb:top + 40, c:c + 20] = 0.06
        for _ in range(12):
            yy, xx = int(rng.integers(top - hb + 2, top + 38)), int(rng.integers(c + 2, c + 18))
            x[yy:yy + 3, xx:xx + 2] = (1.0, 0.85, 0.5)
    x[top + 40:] = 0.03 + 0.02 * rng.random((h - top - 40, w, 1)).astype(np.float32)
    return x


def test_night_sky_above_city_lights():
    x = _night()
    a = S.sky(x)
    assert a[:100].mean() > 0.9                     # 夜空
    assert a[260:].mean() < 0.1                     # 楼和水不算


def test_all_black_frame_is_not_sky():
    x = np.zeros((320, 480, 3), np.float32) + 0.01
    assert _none(x)


def test_small_sky_gaps_in_a_tree_are_filled():
    # 大图上树冠里 6 像素的天空缝：在 1000 像素上只剩 1 像素，会被当成树叶；现在在 2400 像素上补
    from attune.segment import fill_sky
    H, W = 2700, 4000
    img = np.zeros((H, W, 3), np.float32)
    img[:] = (0.5, 0.7, 0.95)
    tree = np.zeros((H, W), bool)
    tree[900:, 2000:] = True
    img[tree] = (0.1, 0.25, 0.1)
    gaps = np.zeros((H, W), bool)
    for y in range(1000, 1800, 40):
        for x in range(2040, 2300, 40):                              # 树边以内 300 像素
            gaps[y:y + 6, x:x + 6] = True
    img[gaps] = (0.5, 0.7, 0.95)
    coarse = (~tree).astype(np.float32)
    a = fill_sky(img, coarse)
    assert a[gaps].mean() > 0.6, a[gaps].mean()                         # 缝里的天空补进来
    assert a[tree & ~cv2_dilate(gaps)].mean() < 0.1                      # 树叶本身不选
    assert a[:800].mean() > 0.98


def cv2_dilate(m):
    import cv2
    return cv2.dilate(m.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
