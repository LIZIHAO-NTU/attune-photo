"""导出写不进去时，告诉用户为什么、怎么办，而不是 Windows 的原始报错。"""
import errno

from attune.exporter import write_error


def _win(code, cls=OSError):
    e = cls(code, "x")
    e.winerror = code
    return e


def test_write_errors_are_explained():
    assert "权限" in write_error(PermissionError(errno.EACCES, "Access is denied"))
    assert "权限" in write_error(_win(5))
    assert "字符" in write_error(_win(123))
    assert "空间" in write_error(OSError(errno.ENOSPC, "No space left on device"))
    assert "空间" in write_error(_win(112))
    assert "拔" in write_error(FileNotFoundError(errno.ENOENT, "nope"))
    other = write_error(RuntimeError("boom"))
    assert "boom" in other

def test_heic_without_decoder_says_how_to_get_around_it(tmp=None):
    import tempfile
    from pathlib import Path
    from attune import imageio, scan
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "IMG_0001.HEIC"
        p.write_bytes(b"\x00\x00\x00\x18ftypheic" + b"0" * 100)
        old = imageio.HEIC_OK
        imageio.HEIC_OK = False                     # 模拟没装解码器
        try:
            row, why = scan._read_photo(p)
        finally:
            imageio.HEIC_OK = old
        assert row is None and "HEIC" in why and "JPG" in why
        row, why = scan._read_photo(p)              # 装了解码器但文件坏了：按坏文件说
        assert row is None and "HEIC" not in why


def test_iphone_heic_imports_like_a_jpg(tmp=None):
    import tempfile
    from contextlib import closing
    from pathlib import Path
    import numpy as np
    from PIL import Image
    from attune import imageio
    from attune.config import Config
    from attune.scan import scan
    from attune.server import App
    assert imageio.HEIC_OK
    with tempfile.TemporaryDirectory() as d:
        src = Path(d) / "手机"
        src.mkdir()
        g = np.linspace(0, 255, 320, dtype=np.float32)[None, :].repeat(240, 0)
        rgb = np.stack([g, g[::-1, ::-1], np.full_like(g, 90)], -1).astype(np.uint8)
        exif = Image.Exif()
        exif[0x0112] = 6                            # 竖着拿手机：要转正
        exif[0x8769] = {36867: "2026:03:04 09:30:00"}
        Image.fromarray(rgb).save(src / "IMG_0001.HEIC", quality=90, exif=exif.tobytes())
        app = App(Config(Path(d)), "测试")
        with closing(app.cat) as cat:
            assert scan(cat, src, "import", log=lambda *_: None) == 1
            row, = cat.shots()
            assert row["shot_time"].startswith("2026-03-04")
            x = app.base_render(row["id"], 100000, cache=False)
            assert x.shape == (320, 240, 3)              # 转正了
            assert 0.3 < float(x.mean()) < 0.6
            assert app.thumb(row["id"], 200)[:2] == b"\xff\xd8"


def test_full_size_export_runs_fewer_at_once_for_big_panoramas():
    from attune import exporter
    old = exporter.free_memory, exporter.os.cpu_count
    exporter.free_memory, exporter.os.cpu_count = (lambda: 12.0), (lambda: 24)
    try:
        job = exporter.ExportJob.__new__(exporter.ExportJob)
        job.size = 0                                               # 原尺寸
        assert job._workers(20e6) == 3                             # 普通照片：12 GB 空闲，同时 3 张
        assert job._workers(60e6) == 1                             # 六千万像素的全景：一次一张
        job.size = 2048
        assert job._workers(60e6) == 3                             # 缩小导出不受影响
    finally:
        exporter.free_memory, exporter.os.cpu_count = old
