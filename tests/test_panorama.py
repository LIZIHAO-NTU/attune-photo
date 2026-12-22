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


def _curved_blank(h=600, w=1600):
    """像拼完的全景：上下边弯的、四个角缺一块，左边还有一条细的空白。"""
    yy, xx = np.mgrid[0:h, 0:w]
    bow = 40 * ((xx - w / 2) / (w / 2)) ** 2
    have = (yy > bow) & (yy < h - 1 - bow * 0.8) & (xx > 6)
    return have


def test_fill_blank_crops_less_and_leaves_no_blank():
    import cv2
    rng = np.random.default_rng(5)
    tex = cv2.GaussianBlur(rng.random((600, 1600, 3)).astype(np.float32), (0, 0), 2)
    sky = np.linspace(0.85, 0.6, 600, dtype=np.float32)[:, None, None]
    x = np.clip(sky * 0.8 + tex * 0.2, 0, 1)
    have = _curved_blank()
    x0 = x * have[..., None]
    cropped = P.crop_blank(x0.copy())
    filled = P.fill_blank(x0.copy(), have)
    assert filled.shape[0] * filled.shape[1] > cropped.shape[0] * cropped.shape[1] * 1.05      # 少裁了
    assert np.isfinite(filled).all() and filled.min() >= 0 and filled.max() <= 1
    assert (filled.max(-1) > 0.3).all()                                                      # 没有留下黑的空白
    # 补的地方和四周接得上：亮度不会跳
    g = filled.mean(-1)
    assert np.abs(np.diff(g, axis=0)).max() < 0.2 and np.abs(np.diff(g, axis=1)).max() < 0.2


def test_fill_blank_gives_up_when_too_much_is_missing():
    x = np.full((300, 800, 3), 0.5, np.float32)
    have = np.zeros((300, 800), bool)
    have[:, :300] = True
    have[100:200] = True                     # 一个十字：外框里大半是空的
    x *= have[..., None]
    out = P.fill_blank(x.copy(), have)
    assert (out.max(-1) > 0.4).all()         # 退回裁剪：结果里只有真的画面


def test_merged_photo_with_chinese_names_is_saved_and_read_as_16bit():
    # Windows 上 OpenCV 读写不了带中文的路径：中文用户名、中文文件名时合成会失败，或者悄悄退回 8 位
    from attune.benshe import decode_linear
    with _server() as (request, root):
        src = root / "海边全景"
        src.mkdir()
        for i, f in enumerate(_frames(_scene())):
            exif = Image.Exif()
            exif[0x8769] = {36867: f"2026:01:02 10:00:0{i * 2}"}
            Image.fromarray((f * 255).astype(np.uint8)).save(src / f"日落{i}.jpg", exif=exif, quality=95)
        with patch("attune.importer._embedder", return_value=_TestEmbedder()):
            pid = _wait(request, request("/api/import", {"folder": str(src)})["job"])["project"]
            runs = request("/api/pano/suggest", {"project": pid})["runs"]
            s = _wait(request, request("/api/pano", {"project": pid, "ids": runs[0]})["job"])
        assert s.get("shot"), s
        tif = root / "merged" / s["file"]
        assert "日落" in tif.name and tif.is_file()
        assert not list(tif.parent.glob("*.part"))
        x, merged = decode_linear(tif, 4000)
        assert merged and x.shape[1] == s["width"]
        assert len(np.unique(x[..., 1])) > 256                                   # 真的按 16 位读进来
