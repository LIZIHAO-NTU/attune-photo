"""用临时生成的文件走导入接口，验证坏文件不会影响同一批照片。"""
import hashlib
import io
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

from attune import imageio
from attune.catalog import Catalog
from attune.scan import scan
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
        assert state["skipped_total"] == len(state["skipped"]) == len(bad), state
        why = {x["file"]: x["why"] for x in state["skipped"]}
        assert why.keys() == bad.keys(), state
        assert "文件是空的" in why["空.JPG"]
        assert "读不出图片" in why["截断.jpg"]
        assert why["冒牌.jpg"] == "不是能识别的图片"
        assert "RAW" in why["只有坏RAW.NEF"] and "RAW" in why["有同名坏 RAW.nef"]
        assert "没找到同名照片" in why["只有旁车.xmp"]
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
