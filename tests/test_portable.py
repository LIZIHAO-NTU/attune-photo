import ctypes
import os
import sqlite3
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from types import SimpleNamespace

from PIL import Image, ImageFont

from attune import exportplan, scan
from attune.catalog import Catalog
from attune.exporter import ExportJob, _safe
from attune.importer import folder_where
from attune.report import cjk_font
from attune.xmp import read_rating, sidecar_path


@contextmanager
def _patch(obj, **values):
    missing = object()
    old = {name: getattr(obj, name, missing) for name in values}
    try:
        for name, value in values.items():
            setattr(obj, name, value)
        yield
    finally:
        for name, value in old.items():
            if value is missing:
                delattr(obj, name)
            else:
                setattr(obj, name, value)


@contextmanager
def _env(**values):
    old = {name: os.environ.get(name) for name in values}
    try:
        for name, value in values.items():
            os.environ.pop(name, None)
            if value is not None:
                os.environ[name] = value
        yield
    finally:
        for name, value in old.items():
            os.environ.pop(name, None)
            if value is not None:
                os.environ[name] = value


def test_downloads_dir_windows_known_folder(tmp):
    target = tmp / "其他盘的下载目录"
    freed = []

    def known_folder(guid, flags, token, result):
        result._obj.value = str(target)
        return 0

    win = SimpleNamespace(shell32=SimpleNamespace(SHGetKnownFolderPath=known_folder),
                          ole32=SimpleNamespace(CoTaskMemFree=lambda p: freed.append(p.value)))
    with _patch(sys, platform="win32"), _patch(ctypes, windll=win), _patch(Path, home=classmethod(lambda cls: tmp)):
        assert exportplan.downloads_dir() == target
        assert freed == [str(target)]
        win.shell32.SHGetKnownFolderPath = lambda *args: -1
        assert exportplan.downloads_dir() == tmp / "Downloads"


def test_downloads_dir_macos_and_linux_fallback(tmp):
    with _patch(Path, home=classmethod(lambda cls: tmp)), _env(XDG_DOWNLOAD_DIR=str(tmp / "备用")):
        with _patch(sys, platform="darwin"):
            assert exportplan.downloads_dir() == tmp / "Downloads"
        with _patch(sys, platform="linux"), _env(XDG_DOWNLOAD_DIR=None, XDG_CONFIG_HOME=None):
            assert exportplan.downloads_dir() == tmp / "Downloads"


def test_downloads_dir_linux_xdg(tmp):
    config = tmp / ".config"
    config.mkdir()
    setting = config / "user-dirs.dirs"
    with _patch(sys, platform="linux"), _patch(Path, home=classmethod(lambda cls: tmp)):
        with _env(XDG_DOWNLOAD_DIR="相对路径", XDG_CONFIG_HOME=None):
            setting.write_text('# 测试配置\nXDG_DOWNLOAD_DIR="$HOME/下载 文件"\n', encoding="utf-8")
            assert exportplan.downloads_dir() == tmp / "下载 文件"
        with _env(XDG_DOWNLOAD_DIR=str(tmp / "优先目录"), XDG_CONFIG_HOME=str(config)):
            assert exportplan.downloads_dir() == tmp / "优先目录"
        with _env(XDG_DOWNLOAD_DIR=None, XDG_CONFIG_HOME=str(config)):
            setting.write_text('XDG_DOWNLOAD_DIR="${HOME}/下载" # 注释\n', encoding="utf-8")
            assert exportplan.downloads_dir() == tmp / "下载"
            setting.write_text('XDG_DOWNLOAD_DIR="相对路径"\n', encoding="utf-8")
            assert exportplan.downloads_dir() == tmp / "Downloads"
            setting.write_bytes(b"\xff")
            assert exportplan.downloads_dir() == tmp / "Downloads"


def test_pick_folder_platform_and_failures():
    calls = []
    result = SimpleNamespace(stdout="/照片/带反斜杠\\ ".encode("utf-8"), returncode=0)

    def run(*args, **options):
        calls.append(options)
        return result

    with _patch(subprocess, run=run, CREATE_NO_WINDOW=8):
        with _patch(os, name="posix"), _patch(sys, platform="darwin"):
            assert exportplan.pick_folder() == "/照片/带反斜杠\\ "
            assert "creationflags" not in calls[-1]
            result.stdout = b""
            assert exportplan.pick_folder() == ""
            result.returncode = 1
            _assert_picker_error("缺少 Tk")
        with _patch(os, name="nt"), _patch(sys, platform="win32"):
            result.stdout, result.returncode = "Z:/照片".encode("utf-8"), 0
            assert exportplan.pick_folder() == r"Z:\照片"
            assert calls[-1]["creationflags"] == 8

    def timeout(*args, **options):
        raise subprocess.TimeoutExpired(args[0], 600)

    def no_process(*args, **options):
        raise OSError

    with _patch(subprocess, run=timeout):
        _assert_picker_error("超时")
    with _patch(subprocess, run=no_process):
        _assert_picker_error("无法启动")


def _assert_picker_error(message):
    try:
        exportplan.pick_folder()
    except RuntimeError as e:
        assert message in str(e) and "粘贴路径" in str(e)
    else:
        raise AssertionError("文件夹选择失败应有中文提示")


def test_folder_where_posix_keeps_case_and_literal_characters():
    folder = PurePosixPath("/照片/A_%\\")
    name = str(folder)
    paths = [name, name + "/子目录", name + "其他/子目录", name.replace("A", "a") + "/子目录", "/照片/AXX"]
    with sqlite3.connect(":memory:") as db:
        db.execute("CREATE TABLE shots(folder TEXT)")
        db.executemany("INSERT INTO shots VALUES (?)", ((path,) for path in paths))
        where, args = folder_where(folder)
        assert [r[0] for r in db.execute(f"SELECT folder FROM shots s WHERE {where}", args)] == paths[:2]
        where, args = folder_where(PurePosixPath("/"))
        assert db.execute(f"SELECT count(*) FROM shots s WHERE {where}", args).fetchone()[0] == len(paths)


def test_scan_posix_keeps_case_and_matches_uppercase_extensions():
    paths = [("/卡", [], ["A.JPG", "A.NEF", "A.XmP", "a.JPG"]), ("/卡/卷", [], ["A.JPG"]),
             ("/卡/卷A", [], ["A.JPG"]), ("/卡/卷a", [], ["A.JPG"])]
    with _patch(scan, Path=PurePosixPath, os=SimpleNamespace(name="posix", walk=lambda root: iter(paths))):
        shots = scan.collect(PurePosixPath("/卡"))
        assert len(shots) == 5
        assert {p.name for p in shots["posix:/卡/A"].values()} == {"A.JPG", "A.NEF", "A.XmP"}
        assert shots["posix:/卡/a"]["jpg"].name == "a.JPG"


def test_scan_posix_preserves_legacy_catalog_id(tmp):
    photo = tmp / "A.JPG"
    Image.new("RGB", (8, 8)).save(photo)
    cat = Catalog(tmp / "catalog.sqlite")
    try:
        quiet = lambda *args: None
        with _patch(scan, os=SimpleNamespace(name="nt", walk=os.walk)):
            scan.scan(cat, tmp, "card", log=quiet)
        old = cat.shots()[0]
        with _patch(scan, os=SimpleNamespace(name="posix", walk=os.walk)):
            assert scan.scan(cat, tmp, "import", log=quiet) == 0
        rows = cat.shots()
        assert len(rows) == 1 and rows[0]["id"] == old["id"] and rows[0]["source"] == "card"
        assert rows[0]["key"].startswith("posix:")
    finally:
        cat.close()


def test_font_candidates_are_platform_specific(tmp):
    seen = []

    def unavailable(path, size):
        seen.append(str(path))
        raise OSError

    with _patch(ImageFont, truetype=unavailable, load_default=lambda size: size):
        for platform, prefix in (("win32", str(tmp / "Fonts")), ("darwin", "/System/"), ("linux", "/usr/share/")):
            seen.clear()
            with _patch(sys, platform=platform), _env(SystemRoot=str(tmp)):
                assert cjk_font(15) == 15
                assert seen and all(path.startswith(prefix) for path in seen)


def test_develop_rejects_an_alias_of_the_original(tmp):
    from attune.cli import main

    original, alias = tmp / "原图.jpg", tmp / "另一个名字.jpg"
    Image.new("RGB", (8, 8)).save(original)
    image = original.read_bytes()
    os.link(original, alias)
    try:
        main(["--data", str(tmp / "data"), "develop", str(original), "--out", str(alias)])
    except SystemExit as e:
        assert "输出路径不能和原图相同" in str(e)
    else:
        raise AssertionError("输出路径指向原图时应停止")
    assert original.read_bytes() == image


def test_export_sanitizes_names_and_keeps_sidecar_with_copy(tmp):
    import threading

    assert _safe(' .行程:早晨<>?*\\/\x00 . ') == "行程_早晨_______"
    for name, expected in (
        ("con.txt", "con_.txt"),
        ("CON .jpg", "CON_.jpg"),
        ("CONIN$", "CONIN$_"),
        ("conout$.jpg", "conout$_.jpg"),
        ("COM¹.jpg", "COM¹_.jpg"),
        ("LPT²", "LPT²_"),
        ("LPT³.jpg", "LPT³_.jpg"),
        ("合照 .jpg", "合照 .jpg"),
    ):
        assert _safe(name) == expected
    assert _safe(" ... ") == "照片"
    orig, dest = tmp / "原片", tmp / "导出"
    orig.mkdir()
    dest.mkdir()
    jpg = orig / "A.JPG"
    Image.new("RGB", (8, 8)).save(jpg)
    xmp = orig / "A.XmP"
    xmp.write_text('<rdf:Description xmp:Rating="2" custom="保留"/>', encoding="utf-8")
    assert sidecar_path(jpg, None).read_bytes() == xmp.read_bytes()
    previous = (jpg.read_bytes(), xmp.read_bytes())
    (dest / jpg.name).write_bytes(previous[0])
    row = dict(id=1, folder=str(orig), jpg=str(jpg), raw=None)
    app = SimpleNamespace(projects=SimpleNamespace(get=lambda pid: dict(selected=[1], picks=[])),
                          profile=SimpleNamespace(read_events=lambda: [], log=lambda *a, **k: None),
                          cat=SimpleNamespace(lock=threading.RLock(), shots=lambda where: [row]))
    job = ExportJob(app, "p", str(dest), fmt="none", originals="all")
    job._run()
    assert job.state["stage"] == "完成", job.state
    assert (dest / "A（1）.JPG").read_bytes() == previous[0]
    side = dest / "A（1）.xmp"
    assert read_rating(side) == 3 and 'custom="保留"' in side.read_text(encoding="utf-8")
    assert (jpg.read_bytes(), xmp.read_bytes()) == previous
