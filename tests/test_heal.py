"""去污点：盖得干净、预览与导出一致、自动找灰尘、保存和同步。"""
import numpy as np
from PIL import Image

from attune import heal
from test_api import _import, _server, _wait


def _sky(W=1400, H=900):
    """天空渐变 + 一点噪点，下面是有纹理的地面。"""
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    a = np.stack([0.45 + 0.2 * y / H + 0.05 * x / W, 0.6 + 0.15 * y / H, 0.85 - 0.05 * y / H], -1)
    rng = np.random.default_rng(1)
    a += rng.normal(0, 0.004, a.shape).astype(np.float32)
    a[H * 2 // 3:] = 0.3 + rng.normal(0, 0.08, (H - H * 2 // 3, W, 1)).astype(np.float32)
    return np.clip(a, 0, 1).astype(np.float32)


def _dust(x, cx, cy, r, k=0.3):
    H, W = x.shape[:2]
    y, z = np.mgrid[0:H, 0:W]
    return x * (1 - k * np.clip(1.4 - np.hypot(z - cx, y - cy) / r, 0, 1))[..., None].astype(np.float32)


def test_spot_disappears_and_rest_is_untouched():
    clean = _sky()
    x = _dust(clean, 500, 200, 8)
    keep = x.copy()
    y = heal.apply(x, heal.clean([dict(p=[500 / 1400, 200 / 900], r=12 / 1400)]))
    area = np.s_[185:216, 485:516]
    assert np.abs(x[area] - clean[area]).max() > 0.15
    assert np.abs(y[area].mean((0, 1)) - clean[area].mean((0, 1))).max() < 0.004     # 看不出补过
    assert np.abs(y[area] - clean[area]).mean() < 0.01
    assert np.array_equal(x, keep) and np.array_equal(y[300:], x[300:])              # 不改原数组，别处不动


def test_source_avoids_other_spots_and_stroke_works():
    x = _sky()
    for cx in range(300, 700, 50):
        x = _dust(x, cx, 200, 8)
    spots = heal.clean([dict(p=[cx / 1400, 200 / 900], r=12 / 1400) for cx in range(300, 700, 50)])
    y = heal.apply(x, spots)
    assert np.abs(y[190:211, 290:680] - _sky()[190:211, 290:680]).max() < 0.05
    x = _sky()
    x[300:303, 200:900] *= 0.5                                                       # 一根电线
    y = heal.apply(x, heal.clean([dict(p=[0.13, 301.5 / 900, 0.66, 301.5 / 900], r=5 / 1400)]))
    assert np.abs(y[300:303, 210:890].mean() - _sky()[300:303, 210:890].mean()) < 0.01


def test_same_source_at_every_size_and_at_the_border():
    x = _dust(_sky(), 500, 200, 8)
    spots = heal.resolve(x, heal.clean([dict(p=[500 / 1400, 200 / 900], r=12 / 1400), dict(p=[0, 0.001], r=0.01), dict(p=[1.1, 0.5], r=0.01)]))
    big = np.asarray(Image.fromarray(np.rint(x * 255).astype(np.uint8)).resize((4200, 2700), Image.Resampling.BICUBIC), np.float32) / 255
    a = heal.apply(x, spots)
    b = np.asarray(Image.fromarray(np.rint(heal.apply(big, spots) * 255).astype(np.uint8)).resize((1400, 900), Image.Resampling.BOX), np.float32) / 255
    assert np.abs(a - b)[170:231, 470:531].mean() < 0.01 and np.isfinite(a).all()


def test_find_dust_only_in_smooth_places():
    x = _sky()
    where = [(200, 100), (600, 300), (1000, 150), (1250, 420)]
    for cx, cy in where:
        x = _dust(x, cx, cy, 5, 0.12)
    got = [(s["p"][0] * 1400, s["p"][1] * 900) for s in heal.find_dust(x)]
    assert len(got) == 4 and all(any(np.hypot(a - c, b - d) < 4 for a, b in got) for c, d in where)
    assert heal.find_dust(_sky()) == []


def test_find_dust_skips_birds():
    """天上的鸟是实的、很暗；灰尘只是淡淡的影子。"""
    x = _dust(_sky(), 400, 200, 6, 0.12)
    yy, xx = np.mgrid[0:900, 0:1400]
    bird = (np.abs(yy - 300 - 0.4 * np.abs(xx - 900)) < 2) & (np.abs(xx - 900) < 9)      # 一个「V」字，翅膀张开
    x[bird] = 0.08
    got = [(s["p"][0] * 1400, s["p"][1] * 900) for s in heal.find_dust(x)]
    assert any(np.hypot(a - 400, b - 200) < 4 for a, b in got)
    assert not any(np.hypot(a - 900, b - 302) < 15 for a, b in got)


def test_clean_rejects_garbage():
    assert heal.clean(None) == [] and heal.clean([1, {"p": [1]}, {"p": "x"}]) == []
    s = heal.clean([dict(p=[9, float("nan"), 3], r=9, dx=5, dy="a")])[0]
    assert s["p"] == [1.2, 0] and s["r"] == 0.12 and "dx" not in s
    assert len(heal.clean([dict(p=[0, 0])] * 999)) == heal.MAX_SPOTS


def test_save_sync_and_export():
    with _server() as (request, root):
        pid = _import(request, root)
        path = "/api/project?id=" + pid
        a, b = (s["id"] for s in request(path)["items"])
        r = request("/api/mask/draft", dict(masks=[], heal=[dict(id="s", p=[0.15, 0.4], r=0.06)], shot=a))
        assert "dx" in r["heal"][0]
        request("/api/look/choose", dict(project=pid, version="v1", shot=a, style="本色", heal=r["heal"]))
        assert request(path)["edits"][str(a)]["heal"] == r["heal"]
        assert request(f"/look/{a}?m={r['token']}&w=400", mime="image/jpeg") != request(f"/look/{a}?w=400", mime="image/jpeg")
        _wait(request, request("/api/sync", dict(project=pid, version="v1", src=a, targets=[b]))["job"])
        assert "heal" not in request(path)["edits"][str(b)]                          # 没勾选就不带
        _wait(request, request("/api/sync", dict(project=pid, version="v1", src=a, targets=[b], heal=True))["job"])
        got = request(path)["edits"][str(b)]["heal"][0]
        assert got["p"] == [0.15, 0.4] and "dx" not in got
        done = request("/api/recommend/apply", dict(project=pid, version="v1", ids=[a], style="港风", strength=1))
        request("/api/recommend/restore", dict(project=pid, version="v1", before=done["before"], logged=done["logged"]))
        assert request(path)["edits"][str(a)]["heal"] == r["heal"]
        for i, folder in ((a, "one"), (b, "two")):
            _wait(request, request("/api/export", dict(project=pid, folder=str(root / folder), ids=[i], fmt="png", xmp=False))["job"])
        im = np.asarray(Image.open(next((root / "one").rglob("*.png"))).convert("RGB"), float)
        H, W = im.shape[:2]
        spot = im[round(0.4 * H), round(0.15 * W)]
        assert spot[2] < 150 or np.ptp(spot) < 60                                    # 深蓝方块里的一处被处理，照片仍正常
        request("/api/heal/find", dict(shot=a))
