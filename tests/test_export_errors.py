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
    from attune import scan
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "IMG_0001.HEIC"
        p.write_bytes(b"\x00\x00\x00\x18ftypheic" + b"0" * 100)
        row, why = scan._read_photo(p)
        assert row is None and "HEIC" in why and "JPG" in why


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
