"""透视校正：公式、自动扶正、和裁剪蒙版一致。"""
import cv2
import numpy as np
from PIL import Image

from attune import geometry as G
from attune import xmp


def _leaning(c, W=1200, H=800):
    """先画一栋正的楼，再倒着用 c 把它拍歪：对结果用 c 应该恢复成正的。"""
    im = np.full((H, W, 3), 190, np.uint8)
    for x in range(150, 1100, 90):
        cv2.rectangle(im, (x, 40), (x + 45, H - 40), (60, 60, 70), -1)
    M, _ = G._persp(c, W, H)
    A = np.array([[1, 0, W / 2 - .5], [0, 1, H / 2 - .5], [0, 0, 1]]) @ M @ np.array([[1, 0, .5 - W / 2], [0, 1, .5 - H / 2], [0, 0, 1]])
    return Image.fromarray(cv2.warpPerspective(im, A, (W, H), borderValue=(190, 190, 190), flags=cv2.INTER_AREA))


def test_upright_recovers_tilt_and_roll():
    for pv, a in ((-30, 0), (-22, 2.5), (18, -1.5), (0, 1.2)):
        r = G.upright(_leaning(dict(angle=a, pv=pv)))
        assert r["angle"] is not None and abs(r["angle"] - a) < 0.4 and abs(r["pv"] - pv) < 3, (pv, a, r)
    assert G.upright(Image.fromarray(np.random.default_rng(0).integers(0, 255, (400, 600, 3), np.uint8)))["angle"] is None


def test_canvas_holds_whole_photo_and_fit_has_no_corners():
    for W, H in ((1200, 800), (800, 1200)):
        for pv, ph in ((-40, 0), (100, 100), (-100, 60), (0, 35)):
            c = dict(x=0, y=0, w=1, h=1, angle=0, pv=pv, ph=ph)
            M, z = G._persp(c, W, H)
            for x in (-W / 2, W / 2):
                for y in (-H / 2, H / 2):
                    p = np.linalg.solve(M, (x, y, 1))
                    assert p[2] > 0 and abs(p[0] / p[2]) <= W / 2 + .01 and abs(p[1] / p[2]) <= H / 2 + .01
            assert not G.valid(c, W, H) and G.valid(G.fit(c, W, H), W, H)


def test_apply_is_size_independent_and_keeps_pixels():
    c = dict(x=.2, y=.15, w=.6, h=.65, angle=1.5, pv=-30, ph=10)
    im = _leaning(dict(angle=0, pv=0))
    big = np.asarray(im.resize((3600, 2400), Image.Resampling.BICUBIC))
    a, b = G.apply(np.asarray(im), c), G.apply(big, c)
    assert abs(a.shape[1] / a.shape[0] - .6 * 1200 / (.65 * 800)) < .01 and a.shape[1] > .6 * 1200
    b = np.asarray(Image.fromarray(b).resize((a.shape[1], a.shape[0]), Image.Resampling.BOX), float)
    assert np.abs(a - b).mean() < 1.5
    assert G.apply(np.asarray(im, np.float32)[..., 0] / 255, c).shape == a.shape[:2]          # 蒙版走同一条路


def test_clean_and_xmp():
    assert G.clean(dict(pv=0, ph=0)) is None
    assert G.clean(dict(pv=-500))["pv"] == -100 and "ph" not in G.clean(dict(pv=5))
    assert G.clean(dict(pv=float("nan"))) is None
    assert set(G.clean(dict(w=.5))) == {"x", "y", "w", "h", "angle"}
    assert xmp.crop_attrs(dict(x=.1, y=.1, w=.8, h=.8, angle=0, pv=-20)) == {}
