import io
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import patch
from xml.etree import ElementTree

import numpy as np
from PIL import Image
from PIL.TiffImagePlugin import ImageFileDirectory_v2

from attune.denoise import split
from attune import outfmt
from attune.catalog import Catalog
from attune.cli import main
from attune.exporter import ExportJob, _exif_without_gps, copy_verified
from attune.exportplan import Plans, clean
from attune.xmp import read_rating, write_rating


_SIZE = (12, 8)


def _photo(path, color="red"):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", _SIZE, color).save(path)
    return path


def _job(folder, *sources, shot_time=None, xmp=False, **options):
    rows = [dict(id=i, folder=str(src.parent), stem=src.stem, raw=None, jpg=str(src))
            for i, src in enumerate(sources, 1)]
    if shot_time is not None:
        for row in rows:
            row["shot_time"] = shot_time

    def base_render(sid, size, cache=True):
        with Image.open(sources[sid - 1]) as im:
            return np.asarray(im, dtype=np.float32) / 255

    app = SimpleNamespace(
        projects=SimpleNamespace(get=lambda pid: dict(name="旅行:精选", selected=[r["id"] for r in rows], picks=[])),
        profile=SimpleNamespace(read_events=lambda: [], log=lambda *a, **k: None),
        cat=SimpleNamespace(lock=threading.RLock(), shots=lambda where: rows),
        base_render=base_render,
        split=lambda sid, tweak, wait=True: split(tweak),
    )
    return ExportJob(app, "p", str(folder), size=0, xmp=xmp, **options)


def _export(folder, *sources, **options):
    job = _job(folder, *sources, **options)
    job._run()
    assert job.state["stage"] == "完成", job.state
    assert job.state["done"] == len(sources), job.state


def test_develop_requires_overwrite(tmp):
    src = _photo(tmp / "卡" / "A.jpg")
    dst = _photo(tmp / "导出" / "B.jpg", "blue")
    before = dst.read_bytes()
    args = ["--data", str(tmp / "data"), "develop", str(src), "--out", str(dst)]
    with patch("attune.benshe.develop", return_value=(Image.new("RGB", _SIZE, "red"), {}, False)):
        try:
            main(args)
        except SystemExit as e:
            assert "--overwrite" in str(e)
        else:
            assert False, "不能默认覆盖已有照片"
        assert dst.read_bytes() == before
        main(args + ["--overwrite"])
        assert dst.read_bytes() != before


def test_develop_forbids_input_folder(tmp):
    src = _photo(tmp / "卡" / "A.jpg")
    dst = src.with_name("B.jpg")
    with patch("attune.benshe.develop", return_value=(Image.new("RGB", _SIZE), {}, False)):
        for extra in ([], ["--overwrite"]):
            try:
                main(["--data", str(tmp / "data"), "develop", str(src), "--out", str(dst), *extra])
            except SystemExit as e:
                assert "文件夹" in str(e)
            else:
                assert False, "不应在输入目录写入文件"
            assert not dst.exists()


def test_export_protects_other_catalog_folders(tmp):
    src = _photo(tmp / "卡" / "A.jpg")
    cat = Catalog(tmp / "catalog.sqlite")
    try:
        cat.upsert_shot(dict(key=str(src), folder=str(src.parent), stem=src.stem, jpg=str(src)))
        # 让目标目录排在第一批之后，模拟目录库里还有许多离线的卡。
        for i in range(513):
            cat.upsert_shot(dict(key=str(i), folder=str(tmp / f"0-{i}"), stem="C"))
        for name in ("根目录", "成片", "原片"):
            dest = tmp / name
            other = _photo((dest if name == "根目录" else dest / name) / "B.jpg")
            cat.upsert_shot(dict(key=str(other), folder=str(other.parent), stem=other.stem, jpg=str(other)))
            before = set(dest.rglob("*"))
            job = _job(dest, src, originals="all")
            job.app.cat = cat
            job._run()
            assert job.state["stage"] == "出错" and "原片" in job.state["error"], job.state
            assert set(dest.rglob("*")) == before
        child = _job(other.parent / "新建", src)
        child.app.cat = cat
        child._run()
        assert child.state["stage"] == "完成", child.state
    finally:
        cat.close()


def test_export_avoids_orphan_sidecars(tmp):
    src = _photo(tmp / "卡" / "A.jpg")
    original = write_rating(src, 1, "Blue").read_bytes()
    for fmt, originals, rate in (("jpeg", "none", True), ("none", "all", True), ("none", "all", False)):
        dest = tmp / f"{fmt}-{rate}"
        old = write_rating(dest / "A.jpg", 2, "Red").rename(dest / "A.XmP")
        before = old.read_bytes()
        _export(dest, src, fmt=fmt, originals=originals, xmp=rate)
        assert old.read_bytes() == before
        assert (dest / "A（1）.jpg").is_file()
        side = dest / "A（1）.xmp"
        assert read_rating(side) == (3 if rate else 1)
        assert src.with_suffix(".xmp").read_bytes() == original


def test_export_reserves_raw_and_jpg_together(tmp):
    jpg = _photo(tmp / "卡" / "A.jpg")
    raw = jpg.with_suffix(".NEF")
    raw.write_bytes(b"RAW")
    original = write_rating(raw, 1).read_bytes()
    dest = tmp / "导出"
    old = _photo(dest / "A.jpg", "blue").read_bytes()
    job = _job(dest, jpg, fmt="none", originals="all", xmp=True)
    job.app.cat.shots("1")[0]["raw"] = str(raw)
    job._run()
    assert job.state["stage"] == "完成" and job.state["copied"] == 2, job.state
    assert (dest / "A.jpg").read_bytes() == old
    assert (dest / "A（1）.jpg").read_bytes() == jpg.read_bytes()
    assert (dest / "A（1）.NEF").read_bytes() == raw.read_bytes()
    assert read_rating(dest / "A（1）.xmp") == 3
    assert raw.with_suffix(".xmp").read_bytes() == original
    assert len(list(dest.iterdir())) == 4


def test_export_rolls_back_incomplete_pair(tmp):
    src = _photo(tmp / "卡" / "A.jpg")
    dest = tmp / "导出"
    old = write_rating(dest / "A.jpg", 2)
    before = old.read_bytes()
    for fmt, originals in (("tiff16", "none"), ("none", "all")):
        job = _job(dest, src, fmt=fmt, originals=originals, xmp=True)
        with patch("attune.exporter.write_rating", side_effect=OSError("写入失败")):
            job._run()
        assert job.state["error"] == "写入失败"
        assert list(dest.iterdir()) == [old] and old.read_bytes() == before


def test_parallel_exports_reserve_names(tmp):
    src = _photo(tmp / "卡" / "A.jpg")
    save = outfmt.save
    barrier = threading.Barrier(2)

    def simultaneous_save(*args):
        # 两次导出都已分配名字，再开始写入成片。
        barrier.wait(timeout=5)
        return save(*args)

    for fmt in ("jpeg", "png"):
        dest = tmp / fmt
        with patch.object(outfmt, "save", simultaneous_save), ThreadPoolExecutor(2) as pool:
            jobs = [pool.submit(_export, dest, src, fmt=f, xmp=True) for f in ("jpeg", fmt)]
            for job in jobs:
                job.result()
        for stem in ("A", "A（1）"):
            assert read_rating(dest / f"{stem}.xmp") == 3
            assert len(list(dest.glob(f"{stem}.*"))) == 2


def test_export_leaves_existing_temp_files_alone(tmp):
    src = _photo(tmp / "卡" / "A.jpg")
    dest = tmp / "导出"
    dest.mkdir()
    names = ["A.jpg.part", "A.tif.part", "A.xmp.tmp", "export_plans.tmp"]
    for name in names:
        (dest / name).write_bytes(b"keep")
    copy_verified(src, dest)
    outfmt.save(np.zeros((8, 8, 3), np.float32), dest / "A.tif", "tiff16")
    write_rating(dest / "A.jpg", 4)
    Plans(dest).save("分享", {})
    for name in names:
        assert (dest / name).read_bytes() == b"keep"


def test_plans_parallel_updates(tmp):
    first, second = Plans(tmp), Plans(tmp)
    read = first.read
    loaded, finished = threading.Event(), threading.Event()

    def slow_read():
        snapshot = read()
        loaded.set()
        finished.wait(timeout=0.5)
        return snapshot

    def update():
        assert loaded.wait(timeout=5)
        second.save("印刷", {})
        second.set_last({"size": 800})
        finished.set()

    with patch.object(first, "read", slow_read), ThreadPoolExecutor(2) as pool:
        a = pool.submit(first.save, "分享", {})
        b = pool.submit(update)
        a.result()
        b.result()
    result = second.read()
    assert {s["name"] for s in result["saved"]} == {"分享", "印刷"}
    assert result["last"]["size"] == 800


def test_plan_size_matches_export(tmp):
    for value, expected in ((-1, 0), (0, 0), (1, 320), (100, 320), (320, 320), (12001, 12000)):
        job = ExportJob(None, "p", str(tmp), size=value)
        assert clean({"size": value})["size"] == job.size == expected


def test_export_renames_second_photo_with_same_stem(tmp):
    red = _photo(tmp / "卡一" / "DSC_1.jpg")
    blue = _photo(tmp / "卡二" / "DSC_1.jpg", "blue")
    dest = tmp / "导出"
    _export(dest, red, blue)
    assert {p.name for p in dest.iterdir()} == {"DSC_1.jpg", "DSC_1（1）.jpg"}
    with Image.open(dest / "DSC_1.jpg") as first, Image.open(dest / "DSC_1（1）.jpg") as second:
        assert first.getpixel((0, 0))[0] > 200
        assert second.getpixel((0, 0))[2] > 200


def test_export_preserves_existing_file(tmp):
    src = _photo(tmp / "卡" / "DSC_1.jpg")
    existing = _photo(tmp / "导出" / "DSC_1.jpg", "blue")
    before = existing.read_bytes()
    _export(existing.parent, src)
    assert existing.read_bytes() == before
    with Image.open(existing.with_name("DSC_1（1）.jpg")) as im:
        assert im.getpixel((0, 0))[0] > 200


def test_export_can_read_back_photo_in_chinese_paths_with_spaces(tmp):
    src = _photo(tmp / "相机 原片" / "照片 一.jpg")
    dest = tmp / "照片 导出"
    _export(dest, src)
    with Image.open(dest / src.name) as im:
        im.load()
        assert im.size == _SIZE


def test_copy_verified_keeps_original_size_and_contents(tmp):
    src = _photo(tmp / "卡" / "DSC_1.jpg")
    dest = tmp / "复制"
    dest.mkdir()
    original = src.read_bytes()
    copied = copy_verified(src, dest)
    assert copied == dest / src.name
    assert copied.stat().st_size == src.stat().st_size
    assert copied.read_bytes() == src.read_bytes() == original
    assert list(dest.iterdir()) == [copied]


def test_copy_verified_cleans_up_truncated_copy(tmp):
    src = _photo(tmp / "卡" / "DSC_1.jpg")
    dest = tmp / "复制"
    dest.mkdir()

    def short_copy(source, target):
        target.write_bytes(source.read_bytes()[:8])
        return target

    with patch("attune.exporter.shutil.copy2", side_effect=short_copy):
        try:
            copy_verified(src, dest)
        except OSError as exc:
            assert "大小不一致" in str(exc)
        else:
            assert False, "截断的原片副本应该报错"
    assert list(dest.iterdir()) == []


def test_export_allows_child_folder_without_touching_original(tmp):
    src = _photo(tmp / "卡" / "DSC_1.jpg")
    original = src.read_bytes()
    dest = src.parent / "导出"
    _export(dest, src, originals="all")
    assert src.read_bytes() == original
    assert {p.name for p in src.parent.iterdir()} == {src.name, dest.name}
    assert (dest / "原片" / src.name).read_bytes() == original
    assert outfmt.read_back(dest / "成片" / src.name)[0] == _SIZE


def test_export_stem_naming(tmp):
    src = _photo(tmp / "卡" / "DSC_1.jpg")
    dest = tmp / "导出"
    _export(dest, src, naming="stem")
    assert [p.name for p in dest.iterdir()] == ["DSC_1.jpg"]


def test_export_seq_naming(tmp):
    first = _photo(tmp / "卡" / "DSC_5.jpg")
    second = _photo(tmp / "卡" / "DSC_2.jpg")
    dest = tmp / "导出"
    _export(dest, first, second, naming="seq")
    assert {p.name for p in dest.iterdir()} == {"旅行_精选_001.jpg", "旅行_精选_002.jpg"}


def test_export_date_naming(tmp):
    src = _photo(tmp / "卡" / "DSC_1.jpg")
    dest = tmp / "导出"
    _export(dest, src, naming="date", shot_time="2026:12:21 10:00:00")
    assert [p.name for p in dest.iterdir()] == ["20261221_DSC_1.jpg"]


def test_export_date_naming_falls_back_to_stem_without_shot_time(tmp):
    src = _photo(tmp / "卡" / "DSC_1.jpg")
    dest = tmp / "导出"
    _export(dest, src, naming="date")
    assert [p.name for p in dest.iterdir()] == ["DSC_1.jpg"]


def test_export_custom_naming(tmp):
    src = _photo(tmp / "卡" / "DSC_1.jpg")
    dest = tmp / "导出"
    _export(dest, src, naming="custom", prefix="交付/精选")
    assert [p.name for p in dest.iterdir()] == ["交付_精选_001.jpg"]


def test_export_each_format_can_be_read_back(tmp):
    src = _photo(tmp / "卡" / "DSC_1.jpg")
    for fmt, (_, ext, _) in outfmt.FORMATS.items():
        dest = tmp / fmt
        _export(dest, src, fmt=fmt)
        with Image.open(dest / f"{src.stem}{ext}") as im:
            im.load()
            assert im.size == _SIZE, fmt
            if fmt == "jpeg":
                assert im.info.get("icc_profile") == outfmt.srgb_icc()
            if fmt in ("tiff8", "tiff16"):
                bits = int(fmt[4:])
                assert im.tag_v2[258] == (bits, bits, bits), fmt


def test_clean_plan_handles_invalid_values():
    plan = clean(dict(fmt="未知格式", size=-1, prefix="照" * 500, artist=123, copyright=None))
    assert plan["fmt"] == "jpeg"
    assert plan["size"] == 0
    assert plan["prefix"] == "照" * 200
    assert plan["artist"] == ""
    assert plan["copyright"] == ""


def test_plans_refuse_31st_without_losing_old_ones(tmp):
    plans = Plans(tmp)
    for i in range(30):
        plans.save(f"方案{i}", {"size": 1000 + i})
    try:
        plans.save("方案30", {"size": 2000})
        assert False, "第 31 个方案应该被拒绝"
    except ValueError as e:
        assert "最多 30 个" in str(e)
    saved = plans.read()["saved"]
    assert [s["name"] for s in saved] == [f"方案{i}" for i in range(30)]   # 老方案一个都没丢
    plans.save("方案0", {"size": 3000})                                      # 满了也能覆盖同名
    assert len(plans.read()["saved"]) == 30


def test_plans_replace_existing_name(tmp):
    plans = Plans(tmp)
    plans.save("印刷", {"fmt": "tiff8"})
    plans.save("分享", {"fmt": "jpeg"})
    plans.save("印刷", {"fmt": "tiff16"})
    assert [(s["name"], s["plan"]["fmt"]) for s in plans.read()["saved"]] == [
        ("分享", "jpeg"), ("印刷", "tiff16"),
    ]


def test_export_reads_chinese_author_and_copyright_from_xmp(tmp):
    src = _photo(tmp / "卡" / "DSC_1.jpg")
    dest = tmp / "导出"
    artist = "张三 & 李四"
    copyright = '© 2026 "同调" <保留权利>'
    _export(dest, src, artist=artist, copyright=copyright)
    with Image.open(dest / src.name) as im:
        root = ElementTree.fromstring(im.info["xmp"])
    ns = {"dc": "http://purl.org/dc/elements/1.1/", "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#"}
    assert root.findtext(".//dc:creator/rdf:Seq/rdf:li", namespaces=ns) == artist
    assert root.findtext(".//dc:rights/rdf:Alt/rdf:li", namespaces=ns) == copyright


def test_exif_from_raw_only_photos(tmp):
    """只有 RAW 时也能带上拍摄参数。NEF 是 TIFF 结构，参数要在文件关闭前读；CR3 这类改读内嵌预览。"""
    ex = Image.Exif()
    ex[0x0110] = "CAM"
    ex.get_ifd(0x8769).update({0x9003: "2026:01:02 03:04:05", 0x8827: 200})
    ex.get_ifd(0x8825)[1] = "N"
    nef, cr3, broken = tmp / "a.nef", tmp / "b.cr3", tmp / "c.cr3"
    info = ImageFileDirectory_v2()
    info[0x0110] = "CAM"
    info[0x8769], info[0x8825] = dict(ex.get_ifd(0x8769)), dict(ex.get_ifd(0x8825))
    Image.new("RGB", _SIZE).save(nef, "TIFF", tiffinfo=info)
    cr3.write_bytes(b"not an image")
    broken.write_bytes(b"not an image")
    buf = io.BytesIO()
    Image.new("RGB", _SIZE).save(buf, "JPEG", exif=ex.tobytes())
    with patch("attune.exporter._raw_thumb", lambda p: (buf.getvalue(), 0)):
        got = [_exif_without_gps(str(p)) for p in (nef, cr3)]
    for e in got:
        out = Image.Exif()
        out.load(e.tobytes())
        assert out[0x0110] == "CAM" and out.get_ifd(0x8769)[0x9003] == "2026:01:02 03:04:05"
        assert not out.get_ifd(0x8825)
    assert _exif_without_gps(str(broken)) is None
