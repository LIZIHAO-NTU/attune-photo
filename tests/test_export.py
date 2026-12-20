import numpy as np
from PIL import Image

from photoassist.exporter import _exif_without_gps


def test_export_refuses_original_folder(tmp):
    import threading
    from types import SimpleNamespace
    from photoassist.exporter import ExportJob
    orig = tmp / "card"
    orig.mkdir()
    (orig / "DSC_1.JPG").write_bytes(b"x")
    row = dict(id=1, folder=str(orig), stem="DSC_1", raw=None, jpg=str(orig / "DSC_1.JPG"))
    app = SimpleNamespace(
        projects=SimpleNamespace(get=lambda pid: dict(selected=[1], picks=[])),
        profile=SimpleNamespace(read_events=lambda: [], log=lambda *a, **k: None),
        cat=SimpleNamespace(lock=threading.RLock(), shots=lambda where: [row]),
        base_render=lambda sid, size: (_ for _ in ()).throw(AssertionError("不应该渲染")))
    job = ExportJob(app, "p", str(orig))
    job._run()
    assert job.state["stage"] == "出错" and "原片" in job.state["error"]
    assert sorted(p.name for p in orig.iterdir()) == ["DSC_1.JPG"]     # 什么都没写


def test_export_exif_drops_gps(tmp):
    ex = Image.Exif()
    ex[0x010F] = "NIKON CORPORATION"
    ex[0x0110] = "NIKON Z 30"
    sub = ex.get_ifd(0x8769)
    sub[0x9003] = "2026:12:21 10:00:00"
    sub[0x8827] = 400
    gps = ex.get_ifd(0x8825)
    gps[1] = "N"
    gps[2] = (22.0, 18.0, 0.0)
    src = tmp / "src.jpg"
    Image.fromarray(np.zeros((8, 8, 3), np.uint8)).save(src, exif=ex)
    assert Image.open(src).getexif().get_ifd(0x8825)       # 原图确实有 GPS
    keep = _exif_without_gps(str(src))
    out = tmp / "out.jpg"
    Image.fromarray(np.zeros((8, 8, 3), np.uint8)).save(out, exif=keep)
    e2 = Image.open(out).getexif()
    assert not e2.get_ifd(0x8825) and 0x8825 not in e2
    assert e2[0x0110] == "NIKON Z 30" and e2.get_ifd(0x8769)[0x9003] == "2026:12:21 10:00:00"
