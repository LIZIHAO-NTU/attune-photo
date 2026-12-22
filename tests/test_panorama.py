import numpy as np
from PIL import Image
from unittest.mock import patch

from attune import panorama as P
from test_api import _TestEmbedder, _server, _wait


def _scene(w=1500, h=520, seed=3):
    """有纹理的假风景：拼接要找特征点，纯色块不行。"""
    import cv2
    rng = np.random.default_rng(seed)
    x = np.zeros((h, w, 3), np.float32)
    x[: h // 2] = (0.55, 0.7, 0.9)
    x[h // 2:] = (0.3, 0.45, 0.25)
    for _ in range(260):
        c = rng.random(3).astype(np.float32)
        cv2.circle(x, (int(rng.integers(0, w)), int(rng.integers(0, h))), int(rng.integers(4, 30)), c.tolist(), -1)
    return np.clip(x + rng.normal(0, 0.02, x.shape).astype(np.float32), 0, 1)


def _frames(x, width=700, step=400):
    return [x[:, a:a + width] for a in range(0, x.shape[1] - width + 1, step)]


def test_candidates_need_same_settings_and_short_gaps():
    rows = [dict(id=i, time=f"2026-01-02T10:00:{s:02d}", focal=24, exposure=0.01, fnum=8, iso=100)
            for i, s in ((1, 0), (2, 2), (3, 4), (4, 30), (5, 31))]
    rows[4]["focal"] = 50                    # 变焦了，不算同一组
    assert P.candidates(rows) == [[1, 2, 3]]


def test_sweep_versus_burst_and_zoom():
    x = (_scene() * 255).astype(np.uint8)
    f = _frames(x)
    assert P.is_sweep(f)
    assert not P.is_sweep([f[0], f[0], f[0]])                       # 连拍同一画面
    import cv2
    zoom = cv2.resize(f[0][100:400, 150:550], (700, 520))
    assert not P.is_sweep([f[0], zoom])                            # 变焦 / 走近


def test_stitch_rebuilds_the_wide_scene():
    x = _scene()
    pano, used = P.stitch(_frames(x))
    assert used == 3
    h, w = pano.shape[:2]
    assert w > 1.6 * 700 and 0.8 * 520 < h <= 560, pano.shape
    assert abs(float(pano.mean()) - float(x.mean())) < 0.05
    assert pano[:5].min() >= 0 and (pano.max(-1) > 1e-4).mean() > 0.99    # 自动裁掉了黑边


def test_unrelated_photos_are_refused():
    a, b = _scene(seed=1)[:, :700], _scene(seed=2)[:, :700]
    try:
        P.stitch([a, b])
    except P.StitchError:
        pass
    else:
        raise AssertionError("should refuse")


def test_panorama_job_adds_a_16bit_photo_to_the_project():
    import cv2
    with _server() as (request, root):
        src = root / "全景"
        src.mkdir()
        for i, f in enumerate(_frames(_scene())):
            exif = Image.Exif()
            exif[0x8769] = {36867: f"2026:01:02 10:00:0{i * 2}"}
            Image.fromarray((f * 255).astype(np.uint8)).save(src / f"p{i}.jpg", exif=exif, quality=95)
        with patch("attune.importer._embedder", return_value=_TestEmbedder()):
            pid = _wait(request, request("/api/import", {"folder": str(src)})["job"])["project"]
            runs = request("/api/pano/suggest", {"project": pid})["runs"]
            assert len(runs) == 1 and len(runs[0]) == 3
            s = _wait(request, request("/api/pano", {"project": pid, "ids": runs[0]})["job"])
        assert s["used"] == 3 and s["width"] > 1000
        tif = root / "merged" / s["file"]
        a = cv2.imread(str(tif), cv2.IMREAD_UNCHANGED)
        assert a.dtype == np.uint16 and a.shape[1] == s["width"]
        v = request("/api/project?id=" + pid)
        assert len(v["items"]) == 4 and s["shot"] in v["selected"]
        assert any(i["id"] == s["shot"] and i["time"].startswith("2026-01-02") for i in v["items"])
        assert request(f"/thumb/{s['shot']}?s=200", mime="image/jpeg")[:2] == b"\xff\xd8"
        assert request("/api/pano/suggest", {"project": pid})["runs"] == runs     # 合成出来的那张不混进建议
        bad = request("/api/pano", {"project": pid, "ids": [runs[0][0]]}, status=400)
        assert "2" in bad["error"]


def test_blown_out_sky_stays_white_across_seams():
    """过曝的天空跨过接缝时，融合不能溢出成黑 / 黄的斑。"""
    x = _scene()
    x[:180] = 1.0                                       # 上面一大片过曝
    pano, used = P.stitch(_frames(x))
    assert used == 3
    top = pano[20:150, 40:-40]
    assert top.min() > 0.9
