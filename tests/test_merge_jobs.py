"""全景以外的几种合成，走一遍真的接口：导入 → 自动认出 → 后台合成 → 新照片加进项目。"""
import numpy as np
from PIL import Image
from unittest.mock import patch

from test_api import _TestEmbedder, _server, _wait
from test_panorama import _scene


def _save(path, img, when, exposure):
    exif = Image.Exif()
    exif[0x8769] = {36867: when, 33434: exposure}
    Image.fromarray(np.rint(np.clip(img, 0, 1) * 255).astype(np.uint8)).save(path, exif=exif, quality=95)


def test_hdr_and_burst_merges_through_the_api():
    import cv2
    scene = _scene(w=640, h=480)
    with _server() as (request, root):
        src = root / "合成"
        src.mkdir()
        lin = scene ** 2.2
        for i, ev in enumerate((-2, 0, 2)):                          # 包围曝光：-2、0、+2 档
            _save(src / f"b{i}.jpg", np.clip(lin * 2.0 ** ev, 0, 1) ** (1 / 2.2), f"2026:01:02 10:00:0{i}", 0.01 * 2.0 ** ev)
        for i in range(5):                                           # 一分钟后同一位置连拍，有个「人」走过
            f = scene.copy()
            f[200:320, 60 + 110 * i:120 + 110 * i] = (0.9, 0.1, 0.1)
            _save(src / f"m{i}.jpg", f, f"2026:01:02 10:01:0{i}", 0.01)
        with patch("attune.importer._embedder", return_value=_TestEmbedder()):
            pid = _wait(request, request("/api/import", {"folder": str(src)})["job"])["project"]
            hdr = request("/api/hdr/suggest", {"project": pid})["runs"]
            burst = request("/api/median/suggest", {"project": pid})["runs"]
            assert len(hdr) == 1 and len(hdr[0]) == 3
            assert len(burst) == 1 and len(burst[0]) == 5
            assert request("/api/stack/suggest", {"project": pid})["runs"] == []      # 没有换对焦，不是景深组
            h = _wait(request, request("/api/hdr", {"project": pid, "ids": hdr[0]})["job"])
            m = _wait(request, request("/api/median", {"project": pid, "ids": burst[0]})["job"])
        assert h["used"] == 3 and m["used"] == 5
        for s in (h, m):
            a = cv2.imread(str(root / "merged" / s["file"]), cv2.IMREAD_UNCHANGED)
            assert a.dtype == np.uint16
        med = cv2.imread(str(root / "merged" / m["file"]), cv2.IMREAD_UNCHANGED)[..., ::-1].astype(np.float32) / 65535
        isred = lambda x: (x[..., 0] > 0.7) & (x[..., 1] < 0.25) & (x[..., 2] < 0.25)
        walk = np.zeros(scene.shape[:2], bool)
        walk[200:320, 60:560] = True
        assert med.shape[:2] == scene.shape[:2]
        assert isred(med)[walk].mean() < isred(scene)[walk].mean() + 0.02     # 走过的「人」没了（一帧里约占这块的 12%）
        v = request("/api/project?id=" + pid)
        assert len(v["items"]) == 10 and {h["shot"], m["shot"]} <= set(v["selected"])
        assert request("/api/hdr/suggest", {"project": pid})["runs"] == hdr          # 合成出来的不混进建议
        assert request("/api/median/suggest", {"project": pid})["runs"] == burst