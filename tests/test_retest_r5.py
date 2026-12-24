"""R5 专项复测。图像全部现场合成，临时文件放在系统临时目录，用完就删。"""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import errno
import io
from pathlib import Path
import struct
import tempfile
import threading
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import numpy as np
from PIL import Image

from attune import ai_denoise, benshe, exporter, geometry, hdr, masks, orient, people
from attune import panorama, segment, seg_models, server, styles, versions


@contextmanager
def _work():
    with tempfile.TemporaryDirectory() as temp, patch.object(orient, "_FILE", None), \
            patch.object(orient, "_MAP", {}), patch.object(orient, "_COUNT", {}), \
            patch("attune.color_learn.pinned", return_value=(False, None)):
        yield Path(temp)


def _app(folder, count=1):
    app = server.App.__new__(server.App)
    rows = []
    for i in range(1, count + 1):
        path = folder / f"r{i}.jpg"
        x = np.zeros((80, 160, 3), np.uint8)
        x[:, :80, 0] = x[:, 80:, 2] = 240
        Image.fromarray(x).save(path, quality=100)
        rows.append(dict(id=i, jpg=str(path), raw=None, jpg_size=path.stat().st_size,
                         jpg_mtime_ns=path.stat().st_mtime_ns, folder=str(folder), stem=path.stem))
    ids = list(range(1, count + 1))
    rec = versions.ensure(dict(id="p", shots=ids, selected=ids, name="合成"))
    app.projects = SimpleNamespace(get=lambda pid: rec, all=lambda: [rec], update=lambda pid, fn: fn(rec))
    app.cat = SimpleNamespace(lock=threading.Lock(), shots=lambda sql: rows)
    app._shot_files = lambda sid: rows[sid - 1]
    app._job_slot = None
    app.profile = SimpleNamespace(name="复测", settings={}, slot_dir=lambda slot: folder,
                                  log=lambda *a, **kw: None)
    app._old_tone = app._old_glow = app._old_jpg = app._old_base = app._old_light = set()
    app.thumbs = folder
    app.cfg = SimpleNamespace(data=folder)
    for key in ("_base_cache", "_auto_ops", "_noise_cache", "_drafts", "_mask_cache", "_extras", "_fill_cache", "_heal_cache"):
        setattr(app, key, OrderedDict())
    app.extra = lambda sid, wait=True: {}
    return app


def _job(app, folder, **kw):
    return exporter.ExportJob(app, "p", str(folder / "out"), size=0, xmp=False, **kw)


def test_export_rotate_keeps_subject():
    with _work() as d:
        app = _app(d)
        edits = app.projects.get("p")["versions"][0]["edits"]
        edits["1"] = dict(style="本色", crop=dict(x=0, y=0, w=.5, h=1, angle=0))
        job = _job(app, d)
        develop = benshe.develop
        started, proceed = threading.Event(), threading.Event()

        def slow(*args, **kw):
            result = develop(*args, **kw)
            started.set()
            assert proceed.wait(5)
            return result

        with patch.object(benshe, "develop", slow):
            job.start()
            assert started.wait(5)
            app.rotate(1, 1)
            proceed.set()
            job.thread.join(5)
        assert job.finished_at and not job.state["error"], job.state
        with Image.open(d / "out/r1.jpg") as im:
            blue = int((np.asarray(im)[..., 2] > 150).sum())
            assert im.size == (80, 80) and blue < 80, (im.size, blue)


def _sky_edit():
    return masks.clean([dict(parts=[dict(kind="sky")], ops=dict(exposure=-1))], dict)


def _scene_app(d):
    app = _app(d)
    app.cfg.model = None
    app._finder = None
    app.people = people.People(d)
    app.people.ready = lambda: app.installed
    app.installed = True
    app.models_changed()
    app.people._model = lambda kind, x: cv2.resize(np.float32([[.98, .98], [.01, .01]]),
                                                 x.shape[1::-1])
    return app


def test_remove_model_during_preview():
    with _work() as d:
        app = _scene_app(d)
        x = app.base_render(1)
        ms = _sky_edit()
        edit = dict(style="本色", masks=ms)
        started, proceed = threading.Event(), threading.Event()
        sky = segment.sky_from

        def slow(img, p):
            started.set()
            assert proceed.wait(5)
            return sky(img, p)

        with patch.object(segment, "sky_from", slow), ThreadPoolExecutor(1) as pool:
            f = pool.submit(app._masked, 1, 1400, x, x, ms, None)
            assert started.wait(5)
            app.installed = False
            app.models_changed()
            proceed.set()
            f.result(timeout=5)

        def render():
            preview = app._masked(1, 1400, x, x, ms, None)
            export = _job(app, d)._render(app._shot_files(1), {}, edit, None)[0]
            return np.stack([preview, export])

        after = render()
        app.models_changed()
        fresh = render()
        errors = np.sum(np.max(abs(after - fresh), axis=-1) > .05, axis=(1, 2))
        assert not errors.any(), (errors, np.max(abs(after - fresh)))


def _profile(space):
    from attune.outfmt import srgb_icc
    # 以 Pillow 的标准配置为底，替换 D50 三原色及传递曲线，标签对齐到 4 字节。
    matrices = {
        "Adobe": ((.60974, .31111, .01947), (.20528, .62567, .06087), (.14919, .06322, .74457)),
        "P3": ((.5151, .2412, -.00105), (.292, .6922, .0419), (.1571, .0666, .7841)),
        "ProPhoto": ((.79767, .28804, 0), (.13519, .71187, 0), (.03135, .00009, .82491)),
        "2020": ((.67346, .27903, -.00193), (.16566, .67534, .02998), (.12510, .04563, .79684)),
    }
    profile = bytearray(srgb_icc())
    for j in range(struct.unpack_from(">I", profile, 128)[0]):
        pos = 132 + 12 * j
        tag, offset, size = struct.unpack_from(">4sII", profile, pos)
        if tag in (b"rXYZ", b"gXYZ", b"bXYZ") and space in matrices:
            xyz = matrices[space][b"rgb".index(tag[:1])]
            struct.pack_into(">3i", profile, offset + 8, *(round(v * 65536) for v in xyz))
        if tag.endswith(b"TRC") and space != "P3":
            if space == "2020":
                params = (1 / .45, 1 / 1.0993, .0993 / 1.0993, 1 / 4.5, .08145)
                curve = struct.pack(">4sIHH5i", b"para", 0, 3, 0, *(round(v * 65536) for v in params))
            else:
                curve = struct.pack(">4sIIH", b"curv", 0, 1, 563 if space == "Adobe" else 461)
            profile[offset:offset + len(curve)] = curve
            struct.pack_into(">I", profile, pos + 8, len(curve))
    return bytes(profile)


def _tiff(path, x, profile):
    from attune import outfmt
    with patch.object(outfmt, "srgb_icc", return_value=profile):
        outfmt.save(x, path, "tiff16", 95, None, "", "")


def test_tiff_truncated_curve():
    from attune import imageio, outfmt
    profile = outfmt.srgb_icc()
    x = np.full((64, 40, 3), .35, np.float32)
    values = []
    with _work() as d:
        app = _app(d)
        for extra in (12, 16):
            path = d / f"cut{extra}.tif"
            _tiff(path, x, profile[:profile.index(b"para") + extra])
            thumb = imageio.load_preview(path).getpixel((0, 0))
            app._shot_files(1).update(jpg=str(path), stem=path.stem, jpg_size=path.stat().st_size,
                                      jpg_mtime_ns=path.stat().st_mtime_ns)
            job = _job(app, d, fmt="tiff16")
            job._run()
            assert job.state.get("saved") == 1, job.state
            y = cv2.imdecode(np.fromfile(job.out_dir / path.name, np.uint8), cv2.IMREAD_UNCHANGED)
            assert y.dtype == np.uint16 and np.ptp(y, axis=(0, 1)).max() == 0
            values.append((thumb, np.rint(y[0, 0, ::-1] / 257).tolist()))
        assert all(np.max(abs(np.subtract(a, b))) <= 1 for a, b in values), values


def test_wide_tiff():
    from PIL import ImageCms
    from attune import imageio
    with _work() as d:
        ramp = np.arange(256, dtype=np.uint8)
        x = np.stack([ramp, ramp[::-1], np.roll(ramp, 48)], -1)[None].repeat(32, 0)
        for name in ("Adobe", "P3", "ProPhoto", "2020"):
            p = d / (name + ".tif")
            profile = _profile(name)
            _tiff(p, x.astype(np.float32) / 255, profile)
            ref = ImageCms.profileToProfile(Image.fromarray(x), ImageCms.ImageCmsProfile(io.BytesIO(profile)),
                                            ImageCms.createProfile("sRGB"), outputMode="RGB")
            y = benshe.develop_float(p)[0]
            error = np.max(abs(255 * y - np.asarray(ref)))
            assert error < 2 and imageio.load_preview(p).size == (256, 32), (name, error)
        gray = np.arange(65536, dtype=np.uint16).reshape(256, 256)
        path = d / "gray.tif"
        Image.fromarray(gray).save(path)
        y = benshe.develop_float(path)[0]
        assert np.max(abs(65535 * y - gray[..., None])) < .5


def _noisy_job(d, count=2, **kw):
    app = _app(d, count)
    edits = app.projects.get("p")["versions"][0]["edits"]
    for sid in range(1, count + 1):
        row = app._shot_files(sid)
        row["raw"], row["jpg"] = row["jpg"], None
        edits[str(sid)] = dict(style="本色", tweak=dict(ai_denoise=.8))

    def render(sid, size, **opts):
        assert opts["ai"] == .8 and opts["ai_compute"]
        return np.full((32, 64, 3), .4, np.float32)

    app.base_render = render
    job = _job(app, d, **kw)
    job._workers = lambda pixels: 1
    return job


def test_webp_and_originals():
    with _work() as d, patch.object(ai_denoise, "cached", return_value=None), \
            patch.object(ai_denoise, "supported_path", return_value=True):
        job = _noisy_job(d, fmt="webp", originals="all")
        job.app.base_render = lambda sid, *a, **kw: np.full((12, 16382 + sid, 3), .4, np.float32)
        job._run()
        assert not job.state["error"] and job.state["webp_wide"], job.state
        assert job.state["failed"] == ["r2"]
        with Image.open(job.out_dir / "r1.webp") as im:
            assert im.size == (16383, 12)
        assert not (job.out_dir / "r2.webp").exists()
        assert job.state["noisy"] == ["r1"], job.state


def test_export_resume_collision():
    from attune import outfmt
    with _work() as d:
        app = _app(d, 3)
        for i in (1, 2, 3):
            app._shot_files(i)["stem"] = "同名"
        job = _job(app, d)
        job.out_dir.mkdir()
        old = job.out_dir / "同名.jpg"
        old.write_bytes(b"old")
        save = outfmt.save

        def write(x, path, *args):
            save(x, path, *args)
            job.cancel()

        with patch.object(outfmt, "save", write):
            job._run()
        assert job.state["saved"] == 1
        before = {p: p.read_bytes() for p in job.out_dir.iterdir()}
        assert len(before) == 2 and before[old] == b"old"
        resume = _job(app, d, ids=[2, 3])
        resume._run()
        assert resume.state["saved"] == 2 and len(list(job.out_dir.iterdir())) == 4
        assert all(p.read_bytes() == data for p, data in before.items())
        for p in job.out_dir.glob("*（*）.jpg"):
            with Image.open(p) as im:
                im.verify()


def test_pasted_crop_preview_and_full():
    c = dict(x=.045, y=.855, w=.08, h=.12, angle=8)
    assert geometry.valid(c, 6000, 4000)
    # 以行亮度标记位置，比较的是实际取景，不依赖像素级插值差异。
    means = []
    for w, h in ((933, 1400), (4000, 6000)):
        x = np.broadcast_to(np.linspace(0, 255, h, dtype=np.uint8)[:, None], (h, w)).copy()
        y = geometry.apply(x, c)
        means.append((y.shape, round(float(y.mean()), 2)))
    assert abs(means[0][1] - means[1][1]) <= 2, means


def test_pasted_crop_export_size():
    with _work() as d:
        app = _app(d)
        path = d / "wide.jpg"
        Image.new("RGB", (6000, 2000), (90, 140, 170)).save(path)
        app._shot_files(1).update(jpg=str(path), jpg_size=path.stat().st_size,
                                  jpg_mtime_ns=path.stat().st_mtime_ns)
        c = geometry.clean(geometry.fit(dict(x=0, y=0, w=1, h=1, angle=8), 6000, 4000))
        app.projects.get("p")["versions"][0]["edits"]["1"] = dict(style="本色", crop=c)
        job = exporter.ExportJob(app, "p", str(d / "out"), size=3000, xmp=False)
        job._run()
        assert job.state["saved"] == 1, job.state
        with Image.open(d / "out/r1.jpg") as im:
            assert im.width == 3000, im.size


def _bracket(n, shift):
    y, x = np.mgrid[:192, :320]
    scene = (.03 + .16 * x / 320 + .02 * np.sin(y / 7)).astype(np.float32)
    # 窗玻璃、日轮、波浪形云边和小灯，中心都保留亮度梯度。
    window = (x >= 20) & (x < 100) & (y >= 50) & (y < 155)
    sun = (x - 155) ** 2 + (y - 64) ** 2 < 32 ** 2
    cloud = (x >= 200) & (x < 310) & (y < 45 + 9 * np.sin(x / 12))
    lamp = (x - 235) ** 2 + (y - 138) ** 2 < 12 ** 2
    bright = window | sun | cloud | lamp
    scene[bright] = 1.2 + .9 * (x[bright] % 40) / 40
    scene[85:100, 275:293] = 3.8
    gains = [4. ** (i - n // 2) for i in range(n)]
    frames = []
    for i, g in enumerate(gains):
        dx = int(np.sign(i - n // 2)) * shift
        a = np.clip(np.roll(scene, dx, 1) * g, 0, 1)
        frames.append(np.repeat(a[..., None], 3, axis=-1))
    return frames, gains, [cv2.erode(m.astype(np.uint8), np.ones((15, 15), np.uint8)) > 0
                           for m in (window, sun, cloud, lamp)]


def test_hdr_static_highlights():
    for n in (2, 3, 5, 7):
        for shift in range(4):
            frames, gains, areas = _bracket(n, shift)
            merged, ref = hdr.merge(frames, gains)
            assert ref == n // 2 and np.isfinite(merged).all()
            value = merged[..., 0]
            spread = [round(float(np.ptp(value[m])), 4) for m in areas]
            assert min(spread) > .05 and all(value[m].min() > 1.01 for m in areas), (n, shift, spread)


def test_hdr_light_next_to_glint():
    a = np.full((192, 320), .12, np.float32)
    a[24:62, 50:55] = np.linspace(1.3, 2.8, 5)
    a[100:130, 100:145] = 4
    gains = [.25, 1, 4]
    frames = [np.repeat(np.clip(a[..., None] * k, 0, 1), 3, axis=2) for k in gains]
    frames[1][24:62, 57:87] = 1
    merged = hdr.merge(frames, gains)[0]
    fitted = hdr.fit(merged)
    assert fitted[42, 54, 0] > fitted[42, 52, 0], (merged[42, 50:55, 0], fitted[42, 50:55, 0])


def _landscape(kind, h, w):
    v, u = np.ogrid[:h, :w]
    u, v = u / w, v / h
    sky = v < .56 + .07 * np.cos(13 * u) + .02 * np.sin(80 * u)
    x = np.where(sky[..., None], [.48, .69, .9], [.10, .16, .12]).astype(np.float32)
    x += (.1 * v + .04 * np.cos(19 * u))[..., None].astype(np.float32)
    if kind == "雾":
        x = .65 + .30 * x
    if kind == "雪":
        x[~sky] = .83 + .15 * x[~sky]
    if kind == "夜":
        x *= .12
        x[(v > .6) & (np.sin(u * 48) > .94) & (v < .63)] = (.99, .64, .2)
    if kind == "逆光":
        x += np.exp(-((v - .46) ** 2 + (u - .34) ** 2) / .008)[..., None]
    if kind == "白云":
        x[((v - .24) / .2) ** 2 + ((u - .5) / .42) ** 2 < 1] = .96
    if kind == "灰":
        x[:] = x.mean(-1, keepdims=True)
    return np.clip(x, 0, 1)


def test_dehaze_scales():
    for kind in ("雾", "雪", "夜", "逆光", "白云", "灰"):
        h, w = (1800, 1200) if kind == "雪" else (1200, 1800)
        x = _landscape(kind, h, w)
        size = (round(w * 7 / 9), round(h * 7 / 9))
        preview = cv2.resize(x, size, interpolation=cv2.INTER_AREA)
        a = styles._dehaze(preview, .85)
        b = cv2.resize(styles._dehaze(x, .85), size, interpolation=cv2.INTER_AREA)
        diff = np.abs(a - b) * 255
        assert np.isfinite(diff).all() and diff.mean() < 2 and np.percentile(diff, 99) < 6, kind


def test_dehaze_steps_and_tiny():
    for h, w in ((1, 1), (2, 3), (7, 5), (1, 1100), (37, 1)):
        for level in (0, .5, 1):
            x = np.full((h, w, 3), level, np.float32)
            for t in (-1, -.01, 0, .01, 1):
                assert np.allclose(styles._dehaze(x, t), x, atol=1e-4)
    for kind in ("雾", "雪", "夜", "逆光", "白云", "灰"):
        x = _landscape(kind, 120, 180)
        prev = styles._dehaze(x, -1)
        biggest = 0
        for i in range(-99, 101):
            y = styles.apply_ops(x, {"dehaze": i / 100})
            biggest = max(biggest, float(np.max(abs(y - prev))))
            assert np.isfinite(y).all() and 0 <= y.min() <= y.max() <= 1
            prev = y
        assert biggest < .05, (kind, biggest)


def test_mask_dehaze_and_curve():
    x = _landscape("雾", 340, 520)
    ms = masks.clean([dict(parts=[dict(kind="linear", x0=.1, x1=.9, y0=.5, y1=.5)],
                           ops=dict(dehaze=.75, curve=[[0, 0], [.4, .35], [1, 1]]))], dict)
    a = masks.Picture(x, None).alpha(ms[0])
    y = masks.apply(x, ms, x, None, None)
    ref = styles.apply_ops(x, ms[0]["ops"])
    assert np.array_equal(y[a == 0], x[a == 0])
    assert np.allclose(y[a == 1], ref[a == 1], atol=1e-6)
    assert np.max(abs(y - (x + (ref - x) * a[..., None]))) < .001


def test_curve_and_fringe_seams():
    from attune import fringe
    x = np.linspace(0, 1, 65536, dtype=np.float32).reshape(256, 256, 1).repeat(3, -1)
    curve = [[0, 0], [.5, .5], [1, 1]]
    y = styles.apply_ops(x, dict(curve=curve, curve_r=curve))
    assert np.max(abs(y - x)) < 1e-6
    assert np.unique(y[..., 0]).size == 65536
    c = [[0, 0], [.25, .18], [.65, .76], [1, 1]]
    y = styles.apply_ops(x, dict(curve=c, curve_g=c))
    assert np.diff(y.reshape(-1, 3), axis=0).min() >= 0
    for color in ((.64, .18, .77), (.21, .74, .12)):
        x = np.full((64, 800, 3), (.33, .39, .45), np.float32)
        x[:, 398:400], x[:, 400:] = color, .97
        w, _ = fringe.fringe_weight(x, 1, 1)
        w = cv2.GaussianBlur(cv2.dilate(w, np.ones((3, 3), np.uint8)), (0, 0), .8)
        y = fringe.defringe(x, 1, 1)
        assert w.max() > .1 and np.array_equal(y[w == 0], x[w == 0])
        jumps = np.diff(y - x, axis=1)[np.diff(w > 0, axis=1)]
        assert np.abs(jumps).max() * 255 < 1


def test_sky_white_building():
    h, w = 360, 600
    x = np.full((h, w, 3), .2, np.float32)
    x[:190] = .87
    x[55:210, 210:310] = .9
    x[55:210, 209:211] = x[55:210, 309:311] = .22
    x[55:57, 209:311] = .22
    x[250:] = .87
    p = np.zeros((h, w), np.float32)
    p[:190] = .99
    p[55:210, 209:311] = 0
    p = cv2.resize(cv2.resize(p, (60, 36), interpolation=cv2.INTER_AREA), (w, h))
    a = segment.sky_from(x, p)
    assert not a[250:].any()
    interior = (p < .01) & (x[..., 0] == .9)
    assert (a[interior] > .5).mean() < .01, (int(interior.sum()), int((a[interior] > .5).sum()))


def test_pen_outside_corner():
    x = np.full((600, 900, 3), .25, np.float32)
    st = dict(p=[-.12, .03, .03, -.12], w=[.3, .8], a=1, r=.015, f=1, h=.8, e=0)
    ms = masks.clean([dict(parts=[dict(kind="brush", strokes=[st])], ops=dict(exposure=1))], dict)
    assert np.array_equal(masks.apply(x, ms, x, None, None), x)


def test_concurrent_turn_save():
    with _work() as d:
        app = _app(d)
        orient._FILE = d / "orient.json"
        edits = app.projects.get("p")["versions"][0]["edits"]
        edits["1"] = dict(style="本色", crop=dict(x=0, y=0, w=.5, h=1, angle=0))
        first, second = threading.Event(), threading.Event()
        replace = Path.replace

        def publish(path, target):
            # 控制两次真实文件发布的先后；若已串行化，等待到时自动放行。
            if not first.is_set():
                first.set()
                second.wait(1)
            else:
                result = replace(path, target)
                second.set()
                return result
            return replace(path, target)

        errors = []
        with patch.object(Path, "replace", publish), ThreadPoolExecutor(2) as pool:
            a = pool.submit(app.rotate, 1, 1)
            assert first.wait(3)
            b = pool.submit(app.rotate, 1, 1)
            for task in (a, b):
                try:
                    task.result(timeout=4)
                except OSError as e:
                    errors.append(type(e).__name__)
        orient.load(d)
        k = orient.get(app._shot_files(1)["jpg"])
        c = edits["1"]["crop"]
        assert not errors and k == 2 and c["x"] == .5 and c["w"] == .5, (errors, k, c)


def test_preview_rotate_back_concurrent():
    with _work() as d:
        app = _scene_app(d)
        # 模型使用照片的红色通道找人，模拟画面左半幅的人物。
        app.people._model = lambda kind, x: np.float32(x[..., 0] > .7)
        original = benshe.develop
        seen, release = threading.Event(), threading.Event()

        def slow(*args, **kw):
            if not seen.is_set():
                app.rotate(1, 1)
                result = original(*args, **kw)
                seen.set()
                assert release.wait(5)
                return result
            return original(*args, **kw)

        with patch.object(benshe, "develop", slow), ThreadPoolExecutor(8) as pool:
            first = pool.submit(app.people_in, 1)
            assert seen.wait(5)
            app.rotate(1, -1)
            release.set()
            requests = [pool.submit(app.base_render, 1) for _ in range(8)]
            requests += [pool.submit(app.thumb, 1, 160) for _ in range(12)]
            a = first.result(timeout=5)[0]
            assert a.shape == (80, 160) and a[40, 15] == 1 and a[40, 125] == 0
            for i, task in enumerate(requests):
                out = task.result(timeout=5)
                if i >= 8:
                    with Image.open(io.BytesIO(out)) as im:
                        out = np.asarray(im).astype(np.float32) / 255
                assert out.shape == (80, 160, 3) and out[40, 15, 0] > .8
        assert len(list(d.glob("1_160_*.jpg"))) == 1 and not list(d.glob("*.tmp"))


def test_thumbnail_during_rotation():
    with _work() as d:
        app = _app(d)
        original = server.load_preview

        def interrupted(path, size):
            app.rotate(1, 1)
            im = original(path, size)
            app.rotate(1, -1)
            return im

        with patch.object(server, "load_preview", interrupted):
            app.thumb(1, 160)
        assert not list(d.glob("1_160_*.jpg"))
        with Image.open(io.BytesIO(app.thumb(1, 160))) as im:
            assert im.size == (160, 80)


def test_model_switch_and_softmax():
    rng = np.random.default_rng(5)
    logits = rng.normal(0, 3, (1, 150, 23, 37)).astype(np.float32)
    src = logits.copy()
    calls = []

    def run(x):
        calls.append(x.shape)
        return logits

    model = seg_models.SceneModel(run, size=64)
    x = _landscape("雪", 180, 240)
    ex = np.exp(src[0] - src[0].max(0, keepdims=True))
    old = ex / ex.sum(0, keepdims=True)
    for kind, ids in model.ids.items():
        expected = cv2.resize(old[ids].sum(0), (240, 180))
        assert np.array_equal(expected, model(kind, x)), kind
    assert np.array_equal(src, logits) and len(calls) == 1 and len(model._prob) == 7
    with _work() as d:
        app = _scene_app(d)
        x = app.base_render(1)
        ms = _sky_edit()
        edit = dict(style="本色", masks=ms)
        previews = []
        for installed in (False, True, False):
            app.installed = installed
            app.models_changed()
            app.people._model = lambda kind, img: np.float32(np.indices(img.shape[:2])[0] < 40)
            preview = app._masked(1, 1400, x, x, ms, None)
            export = _job(app, d)._render(app._shot_files(1), {}, edit, None)[0]
            assert np.max(abs(preview - export)) < .001
            previews.append(preview)
        assert np.array_equal(previews[0], previews[2])
        assert np.max(abs(previews[0] - previews[1])) > .1


def test_warp_wide_and_turns():
    # 超宽图取跨越分块线的窗口，和只变换该窗口的单块结果比较。
    rng = np.random.default_rng(77)
    strip = rng.integers(0, 256, (64, 33120, 3), dtype=np.uint8)
    for wide in (True, False):
        x = strip if wide else np.ascontiguousarray(strip.transpose(1, 0, 2))
        c = dict(x=0, y=0, w=1, h=1, angle=.025)
        crop = geometry.clean(geometry.fit(c, x.shape[1], x.shape[0]))
        a = geometry.apply(x, crop)
        assert max(a.shape) > 25000 and min(a.shape[:2]) > 45
    A = np.array([[.985, .03, 2.45], [.0004, .88, 1.1], [1.e-7, 0., 1.]])
    out = geometry._warp(strip, A, 33000, 48)
    for boundary in range(4096, 33000, 4096):
        start = boundary - 8
        left = int(.97 * start) - 32
        tx = np.array([[1, 0, -left], [0, 1, 0], [0, 0, 1]])
        shift = np.array([[1, 0, start], [0, 1, 0], [0, 0, 1]])
        ref = geometry._warp(strip[:, left:left + 800], tx @ A @ shift, 16, 48)
        assert np.array_equal(ref, out[:, start:start + 16]), boundary

    x = _landscape("白云", 600, 900)
    for ang, pv, ph in ((8, 0, 0), (-6, 24, -17), (9, -35, 15), (0, 0, 35)):
        c = geometry.clean(geometry.fit(dict(x=.1, y=.08, w=.78, h=.75, angle=ang, pv=pv, ph=ph), 900, 600))
        original = geometry.apply(x, c)
        for q in (1, 2, 3):
            turned = orient.turn_edit(dict(crop=c), q)
            back = orient.turn_edit(turned, -q)
            assert back["crop"] == c
            y = geometry.apply(np.rot90(x, -q), turned["crop"])
            ref = np.rot90(original, -q)
            assert y.shape == ref.shape and np.abs(y - ref).mean() < .0001


def test_panorama_and_pen():
    x = np.ones((256, 4800, 3), np.float32)
    have = np.ones(x.shape[:2], bool)
    have[[0, -1], :] = False
    have[:, [0, -1]] = False
    x[~have] = -1
    x[1:-1, 1:400] = 0
    cropped = panorama.crop_blank(x, have)
    assert cropped.min() == 0 and cropped.shape[1] > 4700
    h, w = 240, 360
    x = np.full((h, w, 3), .25, np.float32)
    x[:, 180:] = .85
    st = dict(a=1, r=.09, h=.9, e=0, f=1,
              p=np.stack([np.full(3000, .48), np.linspace(.05, .95, 3000)], -1).ravel().tolist(),
              w=np.linspace(.15, 1, 3000).tolist())
    a = masks.paint([st], h, w, masks._lab(x))
    widths = (a > .5).sum(1)
    assert widths[210] > widths[30] * 2 and a[:, 180:].max() == 0
    assert not masks.paint([st, dict(st, e=1)], h, w, masks._lab(x)).any()


def test_sky_edges_specks_and_dark_lines():
    h, w = 360, 600
    y, x = np.indices((h, w))
    sky = y < 150 + abs(x - 300) * .25
    im = np.where(sky[..., None], [.36, .63, .93], [.96, .96, .96]).astype(np.float32)
    im[285:] = [.36, .63, .93]
    p = cv2.resize(cv2.resize(sky.astype(np.float32), (30, 18), interpolation=cv2.INTER_AREA), (w, h))
    a = segment.sky_from(im, p)
    assert ((a > .5) != sky).sum() < 50 and not a[285:].any()
    for count in (0, 1, 2, 4, 8, 9):
        p = sky.astype(np.float32)
        p[50, 50:50 + count] = 0
        assert (segment._no_specks(p) != p).sum() == (count if count <= 8 else 0)
    for rows in (0, 1, 2):
        p = np.zeros((h, w), np.float32)
        p[:rows] = .98
        try:
            out = segment.sky_from(im, p)
        except masks.Unavailable:
            assert rows < 2
        else:
            assert rows == 2 and out[:2].min() > .9

    h, w = 320, 480
    lab = np.zeros((h, w, 3), np.float32)
    lab[..., 0] = 80
    lab[190:, :, 0] = 32
    for i, diff in enumerate((20, 24, 25, 26, 30, 45)):
        lab[30:135, 50 + i * 65, 0] = 80 - diff
    x = cv2.cvtColor(lab, cv2.COLOR_LAB2RGB)
    top = np.float32(np.indices((h, w))[0] < 190)
    out = segment.fill_sky(x, top)
    lines = out[75, 50:400:65]
    assert lines[:2].min() > .9 and lines[3:].max() < .25, lines


def test_skyglow_heal():
    from attune import astro, heal
    h, w = 600, 900
    x = np.full((h, w, 3), .1, np.float32)
    x[202, 302] = 1
    spots = heal.clean([dict(p=[302 / w, 202 / h], r=.002, dx=.04, dy=0)])
    with patch.object(astro, "_DONE", OrderedDict()):
        ops = dict(skyglow=.5)
        styles.apply_ops(x, ops)
        fixed = heal.apply(x, spots)
        warm = styles.apply_ops(fixed, ops)
        astro._DONE.clear()
        cold = styles.apply_ops(fixed, ops)
        assert np.allclose(warm, cold, atol=.001), (warm[202, 302], cold[202, 302])


def test_hdr_window_without_exif():
    lost = []
    for n in (2, 3, 5, 7):
        for step in (3, 4):
            # 给室内暗墙加纹理，让实际对齐步骤也有足够的特征点。
            x = np.random.default_rng(42).uniform(.04, .14, (240, 400)).astype(np.float32)
            x[60:170, 80:250] = np.linspace(1.02, 1.32 if step == 3 else 2.8, 170)
            x[80:130, 300:315] = 32
            gains = [2. ** (i - n // 2 - (step - 1 if i < n // 2 else 0)) for i in range(n)]
            frames = [np.repeat(np.clip(x[..., None] * g, 0, 1), 3, 2) for g in gains]
            aligned, keep = hdr.align(frames)
            assert len(keep) == n
            line = np.s_[100, 90:240, 0]
            known = hdr.merge(aligned, gains)[0]
            assert np.ptp(known[line]) > .2
            unknown = hdr.merge(aligned)[0]
            if np.ptp(hdr.fit(unknown)[line]) < .001:
                lost.append((n, step, float(np.ptp(unknown[line]))))
    assert not lost, lost


def test_disk_full_and_retry():
    from attune import outfmt
    with _work() as d:
        app = _app(d, 2)
        original = [(d / f"r{i}.jpg").read_bytes() for i in (1, 2)]
        out = d / "out"
        job = exporter.ExportJob(app, "p", str(out), xmp=True)
        save = outfmt.save

        def partial(x, path, *args):
            if path.stem == "r2":
                with exporter.atomic_output(path) as tmp:
                    tmp.write_bytes(b"partial")
                    raise OSError(errno.ENOSPC, "磁盘满")
            save(x, path, *args)

        with patch.object(outfmt, "save", partial):
            job._run()
        assert "空间" in job.state["error"]
        assert {p.name for p in out.iterdir()} == {"r1.jpg", "r1.xmp"}
        saved = (out / "r1.jpg").read_bytes()
        retry = exporter.ExportJob(app, "p", str(out), xmp=True, ids=[2])
        retry._run()
        assert retry.state["saved"] == 1 and (out / "r1.jpg").read_bytes() == saved
        assert {p.name for p in out.iterdir()} == {"r1.jpg", "r1.xmp", "r2.jpg", "r2.xmp"}
        assert original == [(d / f"r{i}.jpg").read_bytes() for i in (1, 2)]


def test_webp_limit_alone():
    with _work() as d:
        app = _app(d)
        app.base_render = lambda *a, **kw: np.full((16384, 8, 3), .5, np.float32)
        job = _job(app, d, fmt="webp")
        job._run()
        assert "16383" in job.state["error"] and not list(job.out_dir.iterdir())


def test_denoise_model_removed():
    with _work() as d, patch.object(ai_denoise, "_cache_dir", return_value=d), \
            patch.object(ai_denoise, "ready", return_value=False), \
            patch.object(ai_denoise, "supported", return_value=True), \
            patch.object(ai_denoise, "supported_path", return_value=True):
        path = d / "fake.raw"
        path.write_bytes(bytes(32))
        raw = SimpleNamespace(raw_image_visible=np.full((4, 4), 300, np.uint16))
        assert not ai_denoise.apply(raw, path, .5, True)
        assert exporter.ExportJob._not_denoised(path)
        np.save(d / (ai_denoise._key(path) + ".npy"), np.full((4, 4), 100, np.uint16))
        assert ai_denoise.apply(raw, path, .5, True)
        assert np.all(raw.raw_image_visible == 200)
        assert not exporter.ExportJob._not_denoised(path)

