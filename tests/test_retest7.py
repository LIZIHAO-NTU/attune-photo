"""R3 后端复测。假模型和现场生成的照片，走本地任务，不监听端口。"""
import hashlib
import io
import json
import shutil
import threading
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

from attune import ai_denoise as ai, download, geometry, importer, models, outfmt, people
from attune import styles, update, vision_model
from attune.exporter import ExportJob
from test_retest import _api, _infer, _join
from test_retest2 import _edit
from test_retest4 import _album


def _done(job):
    st = _join(job)
    assert st["stage"] == "完成", st
    return st


def _model(app, key, body=b"good"):
    path = models.path(app.cfg.data, key)
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(body)
    return path


def _pixels(source):
    with Image.open(source) as im:
        return np.array(im.convert("RGB"), np.float32)


def _output(app, pid, sid, name, fmt="png", size=0, **kw):
    folder = app._dl / name
    job = ExportJob(app, pid, str(folder), ids=[sid], xmp=False, fmt=fmt, size=size, **kw)
    st = _done(job.start())
    assert st["saved"] == 1 and not st["failed_total"], st
    return next(folder.glob("*" + outfmt.FORMATS[fmt][1]))


@contextmanager
def _denoise():
    with _album(True) as (app, pid, ids, raw), patch.object(ai, "SIZE", 4), \
            patch.object(ai, "_session", return_value=_infer):
        _model(app, "denoise")
        sid = ids[0]
        plain = _pixels(_output(app, pid, sid, "原样"))
        _edit(app, pid, sid, {"ai_denoise": 1})
        yield app, pid, sid, raw, plain


def test_cached_denoise_survives_model_delete():
    with _denoise() as (app, pid, sid, raw, plain):
        original = raw.read_bytes()
        ai.compute(raw)

        def preview():
            return app.look(sid, "本色", 1, tweak={"ai_denoise": 1})

        seen = preview()
        before = _pixels(_output(app, pid, sid, "降噪"))
        assert np.abs(before - plain).mean() > 5
        models.remove(app, "denoise")
        assert ai.cached(raw) and preview() == seen
        after = _pixels(_output(app, pid, sid, "删模型后"))
        assert raw.read_bytes() == original
        assert np.array_equal(before, after), ("与未降噪成片最大差", np.abs(after - plain).max())


def test_denoise_cache_full_reports_export_failure():
    with _denoise() as (app, pid, sid, raw, plain):
        folder = app._dl / "满盘"
        job = ExportJob(app, pid, str(folder), ids=[sid], xmp=False, fmt="png", size=0)
        with patch.object(np, "save", side_effect=OSError(28, "缓存盘满")) as save:
            st = _join(job.start())
        assert save.called and ai.cached(raw) is None
        assert st["noisy_total"] == 1 and st["noisy"], "没说哪张没降噪"


def test_download_full_disk_reports_storage():
    with _album() as (app, _, _, _path), patch.object(download, "_urlopen", return_value=[b"x"]), \
            patch.object(download, "open", side_effect=OSError(28, "磁盘满"), create=True):
        st = _join(app.get_job(app.start_models(["people"])))
        assert st["failed"] == ["people"] and not app.people.ready()
        assert "空间" in st["error"] or "磁盘" in st["error"], st["error"]


def test_all_downloads_abort_without_replacing_good_file():
    with _album() as (app, _, _, _path):
        data = app.cfg.data
        for key, mod in zip(models.KEYS, (vision_model, people, ai)):
            dst = _model(app, key)
            args = () if mod is ai else (data,)

            def offline(url):
                yield b"go"
                raise ConnectionResetError("断网")

            with patch.object(mod, "SIZE", 4), patch.object(mod, "SHA256", hashlib.sha256(b"good").hexdigest()):
                for fetch, cancel, error in [(offline, False, ConnectionResetError),
                                             (lambda url: [b"xxxx"], False, ValueError),
                                             (lambda url: [b"go", b"od"], True, download.Cancelled)]:
                    ticks = []
                    try:
                        mod.download(*args, fetch=fetch, cancel=lambda: cancel and bool(ticks),
                                     progress=lambda d, n: ticks.append(d))
                    except error:
                        pass
                    else:
                        assert False, (key, error)
                    assert ticks and dst.read_bytes() == b"good" and not list(dst.parent.glob("*.part"))
                assert mod.download(*args, fetch=lambda url: [b"go", b"od"]) == dst
                assert dst.read_bytes() == b"good"


def test_restart_with_model_drive_removed_then_returned():
    with _album() as (app, _, _, _path), patch.object(people, "SIZE", 4), patch.object(ai, "SIZE", 4):
        for key in models.KEYS:
            _model(app, key)
        disk = app._dl
        disk.mkdir()
        models.move(app, str(disk))
        folder = models.folder(app.cfg.data)
        away = disk.with_name("离线")
        disk.rename(away)
        models._DIRS.pop(app.cfg.data)
        app.cfg.model = None
        assert not any(i["ready"] for i in models.state(app)["items"])
        assert not ai.ready() and not app.people.ready() and not disk.exists()
        assert models.folder(app.cfg.data) == folder
        away.rename(disk)
        assert all(i["ready"] for i in models.state(app)["items"])


def test_people_delete_during_inference():
    with _album() as (app, _, ids, _path), patch.object(people, "SIZE", 4):
        _model(app, "people")
        entered, resume = threading.Event(), threading.Event()
        hits, deleted = [], []

        def infer(kind, x):
            entered.set()
            assert resume.wait(5)
            return np.ones(x.shape[:2], np.float32)

        def remove():
            models.remove(app, "people")
            deleted.append(True)

        app.people._model = infer
        use = threading.Thread(target=lambda: hits.append(app.people_in(ids[0])), daemon=True)
        delete = threading.Thread(target=remove, daemon=True)
        use.start()
        assert entered.wait(5)
        delete.start()
        delete.join(0.1)
        resume.set()
        use.join(5)
        delete.join(5)
        assert not use.is_alive() and not delete.is_alive() and deleted and hits[0] is not None
        assert app.people_in(ids[0]) is None and not app.people._seen


def test_tone_limits_and_neutral_ramp():
    levels = np.linspace(0, 1, 4096, dtype=np.float32)
    ramp = np.tile(levels[None, :, None], (5, 1, 3))
    limits = dict(exposure=2, highlights=1, shadows=1, whites=2, clarity=1)
    with np.errstate(invalid="raise", divide="raise", over="raise"):
        for sign in (-1, 1):
            ops = {key: sign * v for key, v in limits.items()}
            for op in [{k: v} for k, v in ops.items()] + [ops]:
                for h, w in [(1, 1), (1, 2), (2, 3), (8, 1)]:
                    for gray in (0, 0.5, 1):
                        x = np.full((h, w, 3), gray, np.float32)
                        y = styles.apply_ops(x, op)
                        assert y.shape == x.shape and np.isfinite(y).all() and 0 <= y.min() <= y.max() <= 1
                        assert np.ptp(y, axis=-1).max() < 1e-5
                y = styles.apply_ops(ramp.copy(), op)
                assert np.isfinite(y).all() and np.ptp(y, axis=-1).max() < 1e-5
                if len(op) == 1:
                    steps = np.diff(y[2, :, 0])
                    assert steps.min() >= -1e-5 and steps.max() < 1 / 255, op


def test_update_offline_invalid_and_platform():
    with _album() as (app, _, _, _path), patch.object(update, "_fetch") as fetch:
        _api(app, "/api/projects")
        fetch.assert_not_called()
        fetch.side_effect = TimeoutError()
        assert "error" in _api(app, "/api/update/check", {})
        fetch.side_effect = None
        fetch.return_value = b"<html>"
        assert "error" in _api(app, "/api/update/check", {})
        releases = [dict(tag_name=tag, assets=[dict(name=name)]) for tag, name in
                    [("v0.10.1", "a.exe"), ("v0.10.2-mac1", "a.dmg"), ("v0.2.2", "a.exe")]]
        fetch.return_value = json.dumps(releases).encode()
        with patch.object(update, "__version__", "0.2.2"):
            for platform, expected in [("win32", "0.10.1"), ("darwin", "0.10.2")]:
                with patch.object(update.sys, "platform", platform):
                    assert [v["version"] for v in update.check()["newer"]] == [expected]


def _import_files(app, paths):
    pid = _done(importer.ImportJob(app, items=list(map(str, paths))).start())["project"]
    return pid, app.projects.get(pid)["shots"]


def test_jpg_updated_after_preview_at_same_export_size():
    with _album() as (app, _, _, f):
        src = f.with_name("重修.jpg")
        Image.new("RGB", (1800, 1200), (180, 40, 40)).save(src)
        pid, (sid,) = _import_files(app, [src])
        app.look(sid, "本色", 1)
        Image.new("RGB", (1800, 1200), (40, 180, 40)).save(src, quality=97)
        samples = [_pixels(_output(app, pid, sid, str(k), size=k))[20, 20] for k in (1400, 1401, 0)]
        assert np.allclose(samples, _pixels(src)[20, 20], atol=1), samples


def test_regular_tiff16_keeps_precision():
    from test_export_precision import _read16
    with _album() as (app, _, _, f):
        ramp = np.tile(np.linspace(0, 1, 4096, dtype=np.float32)[None, :, None], (50, 1, 3))
        src = outfmt.save(ramp, f.with_name("渐变.tif"), "tiff16")
        pid, (sid,) = _import_files(app, [src])
        dest = _output(app, pid, sid, "再导出", fmt="tiff16")
        levels = [np.unique(_read16(path)[20, :, 0]).size for path in (src, dest)]
        assert levels == [4096, 4096], levels


def _wide_icc():
    # 保留 sRGB 传递曲线，用 D50 下的 P3 三原色构造广色域色块。
    import struct
    profile = bytearray(outfmt.srgb_icc())
    primaries = {b"rXYZ": (.5151, .2412, -.00105), b"gXYZ": (.292, .6922, .0419),
                 b"bXYZ": (.1571, .0666, .7841)}
    for i in range(struct.unpack_from(">I", profile, 128)[0]):
        tag, offset, _ = struct.unpack_from(">4sII", profile, 132 + i * 12)
        if tag in primaries:
            struct.pack_into(">iii", profile, offset + 8, *(round(v * 65536) for v in primaries[tag]))
    return bytes(profile)


def test_wide_gamut_tiff16_color():
    from attune.imageio import load_preview
    with _album() as (app, _, _, f):
        x = np.full((224, 320, 3), [200, 80, 40], np.float32) / 255
        with patch.object(outfmt, "srgb_icc", return_value=_wide_icc()):
            src = outfmt.save(x, f.with_name("广色域.tif"), "tiff16")
        pid, (sid,) = _import_files(app, [src])
        ref = load_preview(src, 320).getpixel((160, 100))
        assert ref[0] > 210
        preview = _pixels(io.BytesIO(app.look(sid, "本色", 1)))[100, 160]
        exported = _pixels(_output(app, pid, sid, "转色"))[100, 160]
        assert np.allclose([preview, exported], ref, atol=3), (ref, preview, exported)


def _portrait(path, mirror=False):
    # 两个不同方向的暖色矩形，避免正中间对称选区掩盖旋转错误。
    x = np.full((1080, 1620, 3), [55, 105, 160], np.uint8)
    x[295:825, 390:705] = (195, 136, 99)
    if mirror:
        x = x[:, ::-1]
    Image.fromarray(x).save(path, quality=98, subsampling=0)
    return path


def _person(kind, x):
    assert kind == "person"
    return (x[..., 0] > x[..., 2]).astype(np.float32)


def _check_position(on, off):
    # 直接从渲染成片的红蓝关系定位，不用待测的几何变换推算预期位置。
    person = on[..., 0] > on[..., 2] + 20
    changed = np.abs(on - off).mean(axis=2) > 6
    assert person.mean() > .03
    overlap = (changed & person).sum() / (changed | person).sum()
    assert overlap > .94, overlap
    return np.array([v.mean() / n for v, n in zip(np.where(changed), changed.shape)])


def test_people_position_crop_turn_perspective_preview_and_export():
    with _album() as (app, _, _, f), patch.object(people, "SIZE", 4):
        _model(app, "people")
        app.people._model = _person
        pid, (a, b) = _import_files(app, [_portrait(f.with_name("A.jpg")), _portrait(f.with_name("B.jpg"), True)])
        centers = []
        for sid, turn, angle, pv, ph in [(a, 0, 0, 0, 0), (b, 0, 0, 0, 0), (a, 1, 9, 0, 0), (a, 0, -6, 24, -20)]:
            if turn:
                app.rotate(sid, turn)
            geo = geometry.clean(dict(x=.18, y=.18, w=.64, h=.64, angle=angle, pv=pv, ph=ph))
            full = app.base_render(sid, 20000)
            assert geometry.valid(geo, *full.shape[1::-1])
            views = []
            for off in (0, 1):
                tweak = {"protect_off": 1} if off else {}
                _api(app, "/api/look/choose", dict(project=pid, shot=sid, style="暗调",
                                                    strength=1, crop=geo, tweak=tweak))
                current = [_pixels(io.BytesIO(app.look(sid, "暗调", 1, size=k, crop=geo, tweak=tweak)))
                           for k in (1400, 20000)]
                current.append(_pixels(_output(app, pid, sid, f"位置{len(centers)}_{off}")))
                assert current[1].shape == current[2].shape
                assert np.abs(current[1] - current[2]).mean() < 2
                views.append(current)
            pos = [_check_position(on, off) for on, off in zip(*views)]
            assert np.allclose(pos, pos[-1], atol=.005), pos
            centers.append(pos[-1])
        assert centers[0][1] < .4 and centers[1][1] > .6 and centers[2][0] < .4, centers


def test_jpg_original_and_format_size_color_matrix():
    from PIL import ImageCms
    with _album() as (app, _, _, f):
        src = f.with_name("色卡.jpg")
        colors = [(23, 39, 90), (128, 128, 128), (202, 139, 107), (249, 245, 241)]
        img = Image.new("RGB", (2048, 1366))
        for i, color in enumerate(colors):
            img.paste(color, (i * 512, 0, (i + 1) * 512, 1366))
        img.save(src, quality=97, subsampling=0, icc_profile=outfmt.srgb_icc())
        old = src.read_bytes()
        pid, (sid,) = _import_files(app, [src])
        plain = _pixels(src)
        assert app.auto_ops(sid) == {}
        assert np.array_equal(np.rint(app.base_render(sid, 20000) * 255), plain)
        for fmt in outfmt.FORMATS:
            for size in (0, 320, 1080, 1400, 2047, 12000):
                dest = _output(app, pid, sid, f"{fmt}_{size}", fmt=fmt, size=size)
                with Image.open(dest) as im:
                    w = min(2048, size or 2048)
                    assert im.width == w and abs(im.height - 1366 * w / 2048) <= 1, (fmt, size, im.size)
                    profile = ImageCms.ImageCmsProfile(io.BytesIO(im.info["icc_profile"]))
                    assert "srgb" in ImageCms.getProfileDescription(profile).lower(), fmt
                    if fmt.startswith("tiff"):
                        assert im.tag_v2[258] == (int(fmt[4:]),) * 3
                pixels = _pixels(dest)
                patches = pixels[im.height // 2, w // 8::w // 4][:4]
                expected = plain[683, 256::512]
                assert np.allclose(patches, expected, atol=5), (fmt, size, patches, expected)
                if not size and fmt in ("tiff8", "tiff16", "png"):
                    assert np.array_equal(pixels, plain), fmt
        assert src.read_bytes() == old


def test_large_jpg_tone_clarity_and_output_sharpen():
    from attune.exporter import free_memory
    # 普通 2400 万像素，在空闲内存较少的机器上缩小样本。
    w, h = (6000, 4000) if free_memory() > 5 else (3000, 2000)
    with _album() as (app, _, _, f), patch.object(people, "SIZE", 4):
        _model(app, "people")
        app.people._model = _person
        src = f.with_name("大图.jpg")
        img = Image.new("RGB", (w, h), (50, 100, 170))
        img.paste((205, 160, 100), (w // 2, 0, w, h))
        img.save(src, quality=96)
        img.close()
        pid, (sid,) = _import_files(app, [src])
        _api(app, "/api/look/choose", dict(project=pid, shot=sid, style="暗调", strength=1,
                                           tweak=dict(exposure=.35, highlights=-.5, shadows=.7, whites=.2, clarity=.6)))
        dest = _output(app, pid, sid, "大图成片", fmt="jpeg", sharpen="print")
        with Image.open(dest) as result:
            assert result.size == (w, h) and result.info.get("icc_profile")
            assert result.getpixel((w // 4, h // 2))[2] > result.getpixel((3 * w // 4, h // 2))[2]


def test_merges_keep_sources_and_16bit_render():
    from attune import benshe, hdr, panorama, stack
    from test_export_precision import _read16
    from test_merge_jobs import _save
    from test_panorama import _frames, _scene
    with _album() as (app, _, _, f):
        src = f.parent / "合成素材"
        src.mkdir()
        for i, frame in enumerate(_frames(_scene())):
            for j, ev in enumerate((-2, 0, 2)):
                shot = np.clip(frame ** 2.2 * 2.0 ** ev, 0, 1) ** (1 / 2.2)
                _save(src / f"包围{i}_{j}.jpg", shot, f"2026:01:01 10:00:{10 * i + j:02}", .01 * 2 ** ev)
        for j in range(3):
            img = _scene(700, 520)
            img[90:150, 50 + j * 120:100 + j * 120] = (1, .1, .1)
            _save(src / f"连拍{j}.jpg", img, f"2026:01:01 10:02:0{j}", .01)
        before = {p: p.read_bytes() for p in src.iterdir()}
        pid, ids = _import_files(app, [src])
        shots = {Path(app.path_of(sid)).stem: sid for sid in ids}
        groups = [[shots[f"包围{i}_{j}"] for j in range(3)] for i in range(3)]
        burst = [shots[f"连拍{j}"] for j in range(3)]
        jobs = [hdr.HdrJob(app, pid, groups[0]), panorama.PanoJob(app, pid, [g[1] for g in groups]),
                panorama.HdrPanoJob(app, pid, sum(groups, [])), stack.StackJob(app, pid, burst),
                stack.AverageJob(app, pid, burst, False), stack.AverageJob(app, pid, burst, True)]
        for job in jobs:
            state = _done(job.start())
            sid = state["shot"]
            merged = Path(app.path_of(sid))
            assert benshe.is_merged(merged) and sid in app.projects.get(pid)["selected"]
            assert _read16(merged).shape == (state["height"], state["width"], 3)
            tweak = dict(exposure=.35, highlights=-.55, shadows=.4, clarity=.3)
            _edit(app, pid, sid, tweak)
            seen = _pixels(io.BytesIO(app.look(sid, "本色", 1, 20000, tweak=tweak)))
            dest = _output(app, pid, sid, job.prefix, fmt="tiff16")
            actual = _read16(dest)
            assert np.unique(actual[..., 1]).size > 1024
            assert np.abs(seen - actual / 257).mean() < 4, job.prefix
        assert before == {p: p.read_bytes() for p in src.iterdir()}



def test_output_sharpen_changes_edges_only_after_resize():
    with _album() as (app, _, _, f):
        src = f.with_name("明暗边.png")
        x = np.full((1024, 1536, 3), 80, np.uint8)
        x[:, 768:] = 170
        Image.fromarray(x).save(src)
        pid, (sid,) = _import_files(app, [src])
        for size in (0, 320, 1080):
            edges = []
            for level in ("none", "screen", "print"):
                y = _pixels(_output(app, pid, sid, f"{level}_{size}", size=size, sharpen=level))
                mid = y.shape[1] // 2
                assert np.ptp(y, axis=-1).max() == 0 and np.all(y[:, :mid - 12] == 80)
                assert np.all(y[:, mid + 12:] == 170)
                edges.append(y[10, mid, 0] - y[10, mid - 1, 0])
            assert edges[0] < edges[1] < edges[2], (size, edges)


def test_wide_jpg_orientation_and_color_after_turn():
    from PIL import ImageCms, ImageOps
    with _album() as (app, _, _, f):
        src = f.with_name("竖拍.jpg")
        ex = Image.Exif()
        ex[274] = 6
        im = Image.new("RGB", (800, 480), (200, 80, 40))
        im.paste((60, 130, 195), (0, 0, 300, 200))
        icc = _wide_icc()
        im.save(src, exif=ex, icc_profile=icc, quality=95)
        original = src.read_bytes()
        with Image.open(src) as photo:
            ref = ImageCms.profileToProfile(ImageOps.exif_transpose(photo), ImageCms.ImageCmsProfile(io.BytesIO(icc)),
                                            ImageCms.createProfile("sRGB"), outputMode="RGB")
        pid, (sid,) = _import_files(app, [src])
        for turn in (0, 1):
            if turn:
                app.rotate(sid, 1)
                ref = ref.transpose(Image.Transpose.ROTATE_270)
            result = _pixels(_output(app, pid, sid, f"转向{turn}"))
            assert np.array_equal(result, np.asarray(ref))
        assert src.read_bytes() == original


def test_turn_back_keeps_saved_crop_in_all_versions():
    from attune import versions
    with _album() as (app, pid, ids, _path):
        sid = ids[0]
        crop = dict(x=.2, y=.2, w=.6, h=.6, angle=4, pv=12, ph=-5)
        _api(app, "/api/look/choose", dict(project=pid, shot=sid, style="暗调", strength=1, crop=crop))
        app.projects.update(pid, lambda rec: versions.create(rec, "副本", copy_from="v1"))

        def crops():
            return [v["edits"][str(sid)]["crop"] for v in app.projects.get(pid)["versions"]]

        before = crops()
        assert all(before) and len(before) == 2
        old = _pixels(_output(app, pid, sid, "旋转前"))
        for q in (1, -1):
            _api(app, "/api/rotate", dict(id=sid, q=q, project=pid))
        new = _pixels(_output(app, pid, sid, "旋转后"))
        assert crops() == before and np.array_equal(old, new), (before, crops(), old.shape, new.shape)


def test_wide_panorama_webp_reports_limit_or_continues_batch():
    with _album() as (app, _, _, f):
        pano, normal = f.with_name("全景.jpg"), f.with_name("小图.jpg")
        Image.new("RGB", (17000, 1000), (120, 160, 210)).save(pano)
        Image.new("RGB", (800, 600), (80, 120, 90)).save(normal)
        pid, ids = _import_files(app, [pano, normal])
        ids.sort(key=lambda sid: app.path_of(sid) != str(pano))
        job = ExportJob(app, pid, str(app._dl), ids=ids, xmp=False, fmt="webp", size=0)
        st = _join(job.start())
        assert (app._dl / "小图.webp").is_file() or ("尺寸" in str(st["error"]) and "WebP" in st["error"]), st


def test_tone_color_ramps_and_mixed_limits():
    from itertools import product
    ramp = np.linspace(0, 1, 4096, dtype=np.float32)
    for color in [(1, .55, .37), (.35, .65, 1), (.82, .9, 1), (1, .38, .09), (.95, 1, .8)]:
        x = np.tile(ramp[None, :, None], (9, 1, 3)) * np.array(color, np.float32)
        i, j, k = np.argsort(color)
        ratio = (color[j] - color[i]) / (color[k] - color[i])
        for op in [dict(exposure=2), dict(exposure=-2), dict(highlights=-1), dict(shadows=1),
                   dict(whites=2), dict(whites=-2), dict(shadows=1, highlights=-1),
                   dict(exposure=-1, highlights=-.8, shadows=.8, whites=.5)]:
            y = styles.apply_ops(x, op)[4]
            # 中间通道应维持原来的相对位置，避免把橙色调成黄色。
            err = y[:, j] - y[:, i] - (y[:, k] - y[:, i]) * ratio
            assert np.abs(err).max() < 2 / 255, (op, color)
            assert np.abs(np.diff(y, axis=0)).max() < 2 / 255
            gray = y.mean(axis=1)
            assert (np.maximum.accumulate(gray) - gray).max() < 2 / 255
    x = np.tile(ramp[None, :, None], (9, 1, 3))
    for e, h, s, w, c in product((-1, 1), repeat=5):
        op = dict(exposure=2 * e, highlights=h, shadows=s, whites=2 * w, clarity=c)
        y = styles.apply_ops(x, op)
        assert np.isfinite(y).all() and 0 <= y.min() <= y.max() <= 1
        assert np.ptp(y, axis=-1).max() < 1e-5
        gray = y[4, :, 1]
        assert (np.maximum.accumulate(gray) - gray).max() < 1 / 255, op
