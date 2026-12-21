import threading
from types import SimpleNamespace
from unittest.mock import patch
from xml.etree import ElementTree

import numpy as np
from PIL import Image

from attune import outfmt
from attune.exporter import ExportJob, copy_verified
from attune.exportplan import Plans, clean


_SIZE = (12, 8)


def _photo(path, color="red"):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", _SIZE, color).save(path)
    return path


def _export(folder, *sources, shot_time=None, **options):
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
    )
    job = ExportJob(app, "p", str(folder), size=0, xmp=False, **options)
    job._run()
    assert job.state["stage"] == "完成", job.state
    assert job.state["done"] == len(sources), job.state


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
