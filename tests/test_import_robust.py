"""用临时生成的文件走导入接口，验证坏文件不会影响同一批照片。"""
import hashlib
import io
import os
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, nullcontext
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PIL import Image

from attune import imageio
from attune.catalog import Catalog
from attune.config import Config
from attune.scan import _shot_key, scan
from attune.server import App
from test_api import _TestEmbedder, _server, _wait


def _hashes(folder):
    return {p.relative_to(folder): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in folder.rglob("*") if p.is_file()}


def _import(request, folder, **options):
    with patch("attune.importer._embedder", return_value=_TestEmbedder()):
        job = request("/api/import", {"folder": str(folder), **options})
        return _wait(request, job["job"])


def test_import_skips_unreadable_files_and_keeps_originals():
    with _server() as (request, root):
        src = root / "存储卡"
        nested = src / "当天"
        nested.mkdir(parents=True)
        names = ["正常", "散步 & [相机] 100% #1 😀", "有同名坏 RAW"]
        for i, name in enumerate(names):
            folder = nested if i == 1 else src
            Image.new("RGB", (480, 320), (40 + i * 60, 120, 180)).save(folder / f"{name}.JpG")
        jpeg = (src / "正常.JpG").read_bytes()
        bad = {
            "空.JPG": b"",
            "截断.jpg": jpeg[:-200],
            "冒牌.jpg": b"just text",
            "只有坏RAW.NEF": b"II*\x00\x08\x00",
            "有同名坏 RAW.nef": b"broken",
            "只有旁车.xmp": b'<rdf:Description xmp:Rating="3" />',
        }
        ignored = {"._DSC_0001.JPG": b"", "Thumbs.db": b"broken", "DESKTOP.INI": b"broken", ".隐藏.JPG": b""}
        for name, data in (bad | ignored).items():
            (src / name).write_bytes(data)
        (src / "正常.xmp").write_bytes(b'<rdf:Description xmp:Rating="4" />')
        with Image.open(src / "截断.jpg") as im:
            assert im.size == (480, 320)
        before = _hashes(src)

        state = _import(request, src)
        assert state["n"] == state["done"] == state["total"] == len(names), state
        assert state["skipped_total"] == len(state["skipped"]) == len(bad) - 1, state
        why = {x["file"]: x["why"] for x in state["skipped"]}
        assert why.keys() == bad.keys() - {"只有旁车.xmp"}, state        # 单独的旁车不是照片，不用提
        assert "文件是空的" in why["空.JPG"]
        assert "读不出图片" in why["截断.jpg"]
        assert why["冒牌.jpg"] == "不是能识别的图片"
        assert "RAW" in why["只有坏RAW.NEF"] and "RAW" in why["有同名坏 RAW.nef"]
        project = request("/api/project?id=" + state["project"])
        assert {item["name"] for item in project["items"]} == set(names)
        cat = Catalog(root / "catalog.sqlite")
        try:
            rows = {row["stem"]: row for row in cat.shots()}
            assert rows.keys() == set(names)
            assert rows["正常"]["rating"] == 4
            assert rows["有同名坏 RAW"]["raw"] is None
        finally:
            cat.close()
        assert _hashes(src) == before


def test_disconnected_drive_is_not_broken_photos():
    """导入到一半硬盘断开：说清楚是硬盘断开，不留下残缺的项目；接好以后再导入一张不少。"""
    from attune import importer
    with _server() as (request, root):
        for stage in ("scan", "extract"):
            src, away = root / f"卡{stage}", root / f"拔掉{stage}"
            src.mkdir()
            for i in range(6):
                Image.new("RGB", (480, 320), (i * 30, 99, 120)).save(src / f"{i}.jpg")
            real, count = getattr(importer, stage), len(request("/api/projects")["projects"])

            def unplug(*a, **k):
                src.rename(away)
                return real(*a, **k)

            with patch(f"attune.importer.{stage}", unplug), patch("attune.importer._embedder", return_value=_TestEmbedder()):
                job = request("/api/import", {"folder": str(src)})["job"]
                for _ in range(200):
                    state = request("/api/import/status?job=" + job)
                    if state["status"] != "running":
                        break
                    time.sleep(0.05)
            assert "断开了" in (state["error"] or ""), state
            assert len(request("/api/projects")["projects"]) == count
            away.rename(src)
            assert _import(request, src)["n"] == 6


def test_import_uses_raw_preview_without_a_readable_jpeg():
    with _server() as (request, root):
        src = root / "RAW"
        src.mkdir()
        (src / "只有RAW.NEF").write_bytes(b"raw fixture")
        (src / "同名坏JPG.NEF").write_bytes(b"raw fixture")
        (src / "同名坏JPG.JPG").write_bytes(b"")
        preview = io.BytesIO()
        exif = Image.Exif()
        exif[0x8769] = {36867: "2026:01:02 10:30:00"}
        Image.new("RGB", (480, 320), "navy").save(preview, format="JPEG", exif=exif)
        raw = SimpleNamespace(sizes=SimpleNamespace(flip=0),
                              extract_thumb=lambda: SimpleNamespace(data=preview.getvalue()))
        before = _hashes(src)
        with patch("rawpy.imread", side_effect=lambda path: nullcontext(raw)):
            state = _import(request, src, by_shoot_date=True)
        assert state["n"] == 2 and state["skipped_total"] == 1, state
        assert state["skipped"][0]["file"] == "同名坏JPG.JPG"
        summary, = request("/api/projects")["projects"]
        assert summary["day"] == "2026-01-02"
        assert _hashes(src) == before


def test_import_skip_list_is_capped_and_excludes_previously_indexed_bad_photo():
    with _server() as (request, root):
        src = root / "照片"
        src.mkdir()
        photo = src / "后来坏了.jpg"
        Image.new("RGB", (480, 320)).save(photo)
        assert _import(request, src)["n"] == 1

        photo.write_bytes(b"")
        state = _import(request, src)
        assert state["n"] == 0 and state["skipped_total"] == 1, state
        assert state["skipped"][0]["file"] == photo.name

        for i in range(52):
            (src / f"空{i:02d}.jpg").touch()
        before = _hashes(src)
        state = _import(request, src)
        assert state["n"] == 0 and state["skipped_total"] == 53, state
        assert len({x["file"] for x in state["skipped"]}) == len(state["skipped"]) == 50
        assert _hashes(src) == before


def test_rescan_reuses_unchanged_photos_without_decoding(tmp):
    src = tmp / "照片"
    src.mkdir()
    for name in ("只有JPG.jpg", "一对.JPG"):
        Image.new("RGB", (480, 320)).save(src / name)
    for name in ("只有RAW.NEF", "一对.NEF"):
        (src / name).write_bytes(b"raw fixture")
    preview = (src / "一对.JPG").read_bytes()
    cat = Catalog(tmp / "catalog.sqlite")
    original = imageio.scan_exif
    calls = []
    skipped = []
    keys = []
    quiet = lambda *_: None

    def unexpected_decode(path, paired=False):
        calls.append(path)
        raise AssertionError("未改动的照片不应重新解码")

    try:
        with patch("attune.imageio._raw_thumb", return_value=(preview, 0)):
            assert scan(cat, src, "import", log=quiet) == 3
        expected = set(cat.known())
        imageio.scan_exif = unexpected_decode
        assert scan(cat, src, "card", tag_of=lambda p: "重新归档", log=quiet,
                    readable_keys=keys, on_skip=lambda p, why: skipped.append((p, why))) == 0
        assert not calls and not skipped
        assert len(keys) == len(expected) == 3 and set(keys) == expected
        assert {(row["source"], row["tag"]) for row in cat.shots()} == {("card", "重新归档")}
    finally:
        imageio.scan_exif = original
        cat.close()


def test_rescan_updates_only_changed_parts(tmp):
    src = tmp / "照片"
    src.mkdir()
    jpg, raw, xmp = (src / f"共用主干.{suffix}" for suffix in ("jpg", "nef", "xmp"))
    Image.new("RGB", (48, 32)).save(jpg)
    raw.write_bytes(b"raw fixture")
    stamp = 1_800_000_000_000_000_000
    os.utime(raw, ns=(stamp, stamp))
    preview = jpg.read_bytes()
    quiet = lambda *_: None

    def raw_thumb(path, paired=False):
        if path.read_bytes() != b"raw fixture":
            raise OSError("测试用坏 RAW")
        return preview, 0

    with closing(Catalog(tmp / "catalog.sqlite")) as cat, patch("attune.imageio._raw_thumb", side_effect=raw_thumb):
        assert scan(cat, src, "import", log=quiet) == 1
        sid = cat.shots()[0]["id"]
        cat.put_features(sid, "测试", np.ones(4), "{}")
        with patch("attune.imageio.scan_exif", wraps=imageio.scan_exif) as decode:
            for rating in (2, 5):
                xmp.write_bytes(f'<rdf:Description xmp:Rating="{rating}" />'.encode())
                ns = stamp + rating * 1_000_000
                os.utime(xmp, ns=(ns, ns))
                assert scan(cat, src, "import", log=quiet) == 1
                assert cat.shots()[0]["rating"] == rating
            xmp.unlink()
            assert scan(cat, src, "import", log=quiet) == 1
            row, = cat.shots()
            assert (row["rating"], row["xmp"], row["xmp_mtime_ns"]) == (None, 0, None)
            decode.assert_not_called()

            raw.write_bytes(b"bad fixture")
            os.utime(raw, ns=(stamp + 1_000_000, stamp + 1_000_000))
            skipped = []
            ids = []
            assert scan(cat, src, "import", log=quiet, readable_ids=ids,
                        on_skip=lambda path, why: skipped.append(path)) == 1
            assert ids == [sid] and skipped == [raw]
            decode.assert_called_once_with(raw, True)
            row, = cat.shots()
            assert row["raw"] is None and row["raw_mtime_ns"] is None
            assert cat.features([sid])[1] == ["{}"]


def test_legacy_catalog_adds_file_versions_and_backfills_on_rescan(tmp):
    src = tmp / "照片"
    src.mkdir()
    jpg = src / "旧照片.jpg"
    Image.new("RGB", (48, 32)).save(jpg)
    jpg.with_suffix(".xmp").write_bytes(b'<rdf:Description xmp:Rating="4" />')
    path = tmp / "catalog.sqlite"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE shots (id INTEGER PRIMARY KEY, key TEXT UNIQUE, source TEXT, tag TEXT,"
                   "folder TEXT, stem TEXT, jpg TEXT, raw TEXT, xmp INTEGER DEFAULT 0, acr INTEGER DEFAULT 0,"
                   "rating INTEGER, size INTEGER, mtime INTEGER, shot_time TEXT, subsec TEXT, model TEXT,"
                   "serial TEXT, lens TEXT, focal REAL, fnum REAL, exposure REAL, iso INTEGER, width INTEGER, height INTEGER)")
        db.execute("INSERT INTO shots (id,key,source,tag,folder,stem,jpg,size,mtime) VALUES (42,?,'card','老标签',?,?,?,?,?)",
                   (_shot_key(jpg), str(src), jpg.stem, str(jpg), jpg.stat().st_size, int(jpg.stat().st_mtime)))

    quiet = lambda *_: None
    with closing(Catalog(path)) as cat:
        assert cat.shots()[0]["jpg_mtime_ns"] is None
        cat.put_features(42, "测试", np.ones(4), "{}")
        ids = []
        assert scan(cat, src, "import", log=quiet, readable_ids=ids) == 1
        row, = cat.shots()
        assert ids == [42] and (row["source"], row["tag"], row["rating"]) == ("card", "老标签", 4)
        assert row["jpg_mtime_ns"] == jpg.stat().st_mtime_ns
        assert row["xmp_size"] == jpg.with_suffix(".xmp").stat().st_size
        assert cat.features([42])[1] == ["{}"]
    with closing(Catalog(path)) as cat:
        assert scan(cat, src, "import", log=quiet) == 0


def test_reimport_refreshes_thumb_crop_and_base_render():
    with _server() as (request, root):
        src = root / "照片"
        src.mkdir()
        jpg = src / "相同路径.jpg"
        original_time = 1_800_000_000_000_000_000
        Image.new("RGB", (480, 320), "red").save(jpg)
        os.utime(jpg, ns=(original_time, original_time))
        first = _import(request, src)
        sid = request("/api/project?id=" + first["project"])["items"][0]["id"]
        urls = [f"/thumb/{sid}", f"/crop/{sid}", f"/look/{sid}"]

        def colors():
            out = []
            for url in urls:
                with Image.open(io.BytesIO(request(url, mime="image/jpeg"))) as im:
                    out.append(im.getpixel((im.width // 2, im.height // 2)))
            return out

        assert all(r > 200 and b < 40 for r, _, b in colors())
        old_size = jpg.stat().st_size
        Image.new("RGB", (480, 320), "blue").save(jpg)
        os.utime(jpg, ns=(original_time + 1_000_000, original_time + 1_000_000))
        assert jpg.stat().st_size == old_size
        second = _import(request, src)
        assert request("/api/project?id=" + second["project"])["items"][0]["id"] == sid
        assert all(b > 200 and r < 40 for r, _, b in colors())


def test_crop_cache_tracks_the_reference_photo(tmp):
    src = tmp / "照片"
    src.mkdir()
    jpg, ref = src / "照片.jpg", src / "参考.jpg"
    Image.new("RGB", (480, 320), "red").save(jpg)
    Image.new("RGB", (480, 320), "blue").save(ref)
    app = App(Config(tmp), "测试")
    with closing(app.cat) as cat:
        scan(cat, src, "import", log=lambda *_: None)
        ids = {row["stem"]: row["id"] for row in cat.shots()}
        with patch.object(app, "_region", wraps=app._region) as region:
            app.crop(ids[jpg.stem], ids[ref.stem])
            app.crop(ids[jpg.stem], ids[ref.stem])
            region.assert_called_once()
            Image.new("RGB", (640, 480), "green").save(ref)
            scan(cat, src, "import", log=lambda *_: None)
            app.crop(ids[jpg.stem], ids[ref.stem])
            assert region.call_count == 2


def test_concurrent_thumb_publishes_one_complete_jpeg(tmp):
    src = tmp / "照片"
    src.mkdir()
    jpg = src / "照片.jpg"
    Image.new("RGB", (480, 320), "purple").save(jpg)
    app = App(Config(tmp), "测试")
    replace = Path.replace
    barrier = Barrier(4, timeout=5)
    published = []

    def preview(path, size):
        barrier.wait()
        return imageio.load_preview(path, size)

    def publish(src, dest):
        assert not dest.exists()
        with Image.open(src) as im:
            im.load()
            assert im.format == "JPEG"
        published.append(dest)
        return replace(src, dest)

    with closing(app.cat) as cat:
        scan(cat, src, "import", log=lambda *_: None)
        sid = cat.shots()[0]["id"]
        with patch("attune.server.load_preview", side_effect=preview), patch.object(Path, "replace", publish):
            with ThreadPoolExecutor(4) as pool:
                results = list(pool.map(lambda _: app.thumb(sid, 200), range(4)))
        dest, = published
        assert list(app.thumbs.iterdir()) == [dest]
        assert all(data == dest.read_bytes() for data in results)


def test_incomplete_cached_jpeg_is_regenerated(tmp):
    src = tmp / "照片"
    src.mkdir()
    Image.new("RGB", (480, 320), "purple").save(src / "照片.jpg")
    app = App(Config(tmp), "测试")
    with closing(app.cat) as cat:
        scan(cat, src, "import", log=lambda *_: None)
        sid = cat.shots()[0]["id"]
        full = app.thumb(sid, 200)
        cached, = app.thumbs.glob("*.jpg")
        cached.write_bytes(full[:-20])
        assert app.thumb(sid, 200) == full == cached.read_bytes()
        assert list(app.thumbs.iterdir()) == [cached]


def test_import_without_model_creates_manual_project():
    with _server(with_model=False) as (request, root):
        src = root / "照片"
        src.mkdir()
        _timed_photo(src / "A靠后.jpg", "2026:01:02 11:30:00")
        _timed_photo(src / "Z靠前.jpg", "2026:01:02 10:30:00")
        for minute in range(31, 35):
            _timed_photo(src / f"中间{minute}.jpg", f"2026:01:02 10:{minute}:00")
        before = _hashes(src)
        with patch("attune.importer._embedder") as model:
            job = request("/api/import", {"folder": str(src), "by_shoot_date": True})
            state = _wait(request, job["job"])
            model.assert_not_called()
        assert state["n"] == 6 and state["message"] == "没有找到分析模型，这次没法自动推荐"
        pid = state["project"]
        project = request("/api/project?id=" + pid)
        items = project["items"]
        assert [item["name"] for item in items] == ["Z靠前", "中间31", "中间32", "中间33", "中间34", "A靠后"]
        assert all(item["status"] == "rest" for item in project["items"])
        assert project["selected"] == [] and project["name"] == "2026年1月2日"
        sid = project["items"][0]["id"]
        assert request("/api/toggle", {"project": pid, "id": sid, "on": True})["selected"] == [sid]
        assert request("/api/review?project=" + pid)["sections"]
        for item in items[1:5]:
            request("/api/toggle", {"project": pid, "id": item["id"], "on": True})
        assert "已分析的照片" in request("/api/learn", {"project": pid})["message"]
        assert _hashes(src) == before


def _timed_photo(path, shot_time):
    exif = Image.Exif()
    exif[0x8769] = {36867: shot_time}
    Image.new("RGB", (160, 120), "navy").save(path, exif=exif)


def test_migration_uses_only_readable_ids_from_both_folders(tmp):
    from attune.benshe_learn import scene_run
    from attune.evaluate import load_dataset
    from attune.migrate import MigrateJob

    cards, old_finals, finals = (tmp / name for name in ("原片", "上批成片", "本批成片"))
    for folder in (cards, old_finals, finals):
        folder.mkdir()
    day1, day2 = "2026:01:02 10:30:00", "2026:01:03 10:30:00"
    for folder, name, when in ((cards, "第一张", day1), (cards, "第二张", day2),
                               (old_finals, "上一批", day1), (finals, "后来坏了", day1), (finals, "本批", day2)):
        _timed_photo(folder / f"{name}.jpg", when)
    for name in ("第一张", "第二张"):
        (cards / f"{name}.nef").write_bytes(b"raw fixture")
    preview = (cards / "第一张.jpg").read_bytes()
    app = App(Config(tmp, model=tmp / "测试.onnx"), "测试")

    def migrate(folder, learn_color=False):
        job = MigrateJob(app, str(cards), str(folder), learn_color)
        job._run()
        assert job.state["stage"] == "完成", job.state
        return job.state["result"]

    with closing(app.cat) as cat, patch("attune.migrate._embedder", return_value=_TestEmbedder()), \
            patch("attune.imageio._raw_thumb", return_value=(preview, 0)):
        assert migrate(old_finals)["matched"] == 1
        assert migrate(finals)["matched"] == 2
        (finals / "后来坏了.jpg").write_bytes(b"")
        with patch("attune.benshe_learn.scene_run", wraps=scene_run) as scene, \
                patch("attune.benshe_learn.decode_linear", return_value=(np.full((32, 48, 3), 0.25, np.float32), True)), \
                patch("attune.benshe_learn.load_preview", wraps=imageio.load_preview) as load, \
                patch("attune.evaluate.load_dataset", wraps=load_dataset) as dataset:
            res = migrate(finals, learn_color=True)
            assert (res["cards"], res["finals"], res["matched"], res["kept"]) == (2, 1, 1, 1), res
            scene.assert_called_once()
            dataset.assert_called_once()
            scoped = dataset.call_args.kwargs
            rows, _, _, _ = load_dataset(cat, **scoped)
            assert [(row["stem"], row["kept"]) for row in rows] == [("第二张", 1)]
            assert [Path(call.args[0]) for call in load.call_args_list] == [finals / "本批.jpg", cards / "第二张.jpg"]
        samples = [r[0] for r in cat.db.execute("SELECT s.stem FROM pairs p JOIN shots s ON s.id=p.final_id")]
        assert set(samples) == {"上一批", "后来坏了", "本批"}


def test_migration_with_zero_pairs_reports_sample_shortage(tmp):
    from attune.migrate import MigrateJob

    cards, finals = tmp / "原片", tmp / "成片"
    cards.mkdir()
    finals.mkdir()
    _timed_photo(cards / "原片.jpg", "2026:01:02 10:30:00")
    _timed_photo(finals / "成片.jpg", "2026:02:02 10:30:00")
    app = App(Config(tmp, model=tmp / "测试.onnx"), "测试")
    with closing(app.cat), patch("attune.migrate._embedder", return_value=_TestEmbedder()), \
            patch("attune.benshe_learn.scene_run") as scene:
        job = MigrateJob(app, str(cards), str(finals), learn_color=True)
        job._run()
        assert job.state["stage"] == "完成", job.state
        res = job.state["result"]
        assert res["matched"] == res["kept"] == 0
        assert "少于" in res["head"] and "拍摄时间" in res["head"]
        assert "没有配对" in res["color"]
        scene.assert_not_called()


def test_invalid_exif_time_is_missing_in_import_and_older_projects():
    from attune.nine import captions
    from attune.projects import shoot_date_name
    from attune.review import shoot_review

    bad_time = "0000:00:00 00:00:00"
    with _server() as (request, root):
        src = root / "照片"
        src.mkdir()
        _timed_photo(src / "坏日期.jpg", bad_time)
        _timed_photo(src / "无效日期.jpg", "2026:02:30 10:00:00")
        _timed_photo(src / "正常.jpg", "2024:02:29 10:30:00")
        state = _import(request, src, by_shoot_date=True)
        assert state["n"] == 3 and state["skipped_total"] == 0
        project = request("/api/project?id=" + state["project"])
        assert project["name"] == "2024年2月29日"
        assert {p["name"]: p["time"] for p in project["items"]} == {
            "坏日期": None, "无效日期": None, "正常": "2024-02-29 10:30:00"}
    tones = [np.array([50, 0, 0])]
    assert captions([bad_time], tones, 1) == captions([], tones, 1)
    assert shoot_date_name([bad_time, "不认识的时间"]) is None
    review = shoot_review([dict(id=1, shot_time=bad_time)], [], [1], {})
    assert all(section["title"] != "时间" for section in review["sections"])


def test_scan_reports_progress_for_new_photos_only(tmp):
    """读照片信息时要有进度；没变过的照片不重读，也不计入总数。"""
    src = tmp / "照片"
    src.mkdir()
    for i in range(5):
        Image.new("RGB", (16, 12), (i, 0, 0)).save(src / f"{i}.jpg")
    seen = []
    with closing(Catalog(tmp / "catalog.sqlite")) as cat:
        scan(cat, src, "import", log=lambda *_: None, progress=lambda d, t: seen.append((d, t)))
        assert seen == [(i, 5) for i in range(1, 6)]
        seen.clear()
        scan(cat, src, "import", log=lambda *_: None, progress=lambda d, t: seen.append((d, t)))
        assert not seen


def test_unusual_formats_import_with_the_right_brightness(tmp):
    # CMYK（印刷用）、黑白 JPG、带透明的 PNG、调色板 PNG、8 位 / 16 位 TIFF：都要能导入，亮度和普通 RGB 一致
    import cv2
    src = tmp / "照片"
    src.mkdir()
    g = np.linspace(0, 255, 320, dtype=np.float32)[None, :].repeat(240, 0)
    rgb = np.stack([g, g[::-1, ::-1], np.full_like(g, 90)], -1).astype(np.uint8)
    Image.fromarray(rgb).save(src / "普通.png")
    Image.fromarray(rgb).convert("CMYK").save(src / "印刷.jpg", quality=95)
    Image.fromarray(rgb).convert("L").save(src / "黑白.jpg", quality=95)
    a = Image.fromarray(rgb).convert("RGBA")
    a.putalpha(128)
    a.save(src / "透明.png")
    Image.fromarray(rgb).convert("P").save(src / "调色板.png")
    Image.fromarray(rgb).save(src / "八位.tif")
    Image.fromarray((g * 257).astype(np.uint16)).save(src / "黑白十六位.tif")          # Lightroom 导出的黑白 16 位 TIFF
    g16 = (g * 257).astype(np.uint16)
    ok, buf = cv2.imencode(".tif", np.stack([g16 // 2, g16, g16], -1))              # 16 位 RGB（OpenCV 是 BGR；中文路径要自己写文件）
    (src / "rgb16.tif").write_bytes(buf.tobytes())
    app = App(Config(tmp), "测试")
    with closing(app.cat) as cat:
        skipped = []
        assert scan(cat, src, "import", log=lambda *_: None, on_skip=lambda p, w: skipped.append(p)) == 8
        assert not skipped
        mean = {}
        for row in cat.shots():
            assert (row["width"], row["height"]) == (320, 240), row["stem"]
            assert app.thumb(row["id"], 200)
            x = app.base_render(row["id"], 100000, cache=False)
            assert x.shape == (240, 320, 3), row["stem"]
            mean[row["stem"]] = float(x.mean())
        for stem in ("印刷", "透明", "调色板", "八位"):
            assert abs(mean[stem] - mean["普通"]) < 0.02, (stem, mean)
        assert 0.45 < mean["黑白十六位"] < 0.55, mean                              # 以前截成一片白（0.998）
        assert 0.4 < mean["rgb16"] < 0.5, mean
