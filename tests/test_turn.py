"""旋转 90°：只换方向，明暗和颜色不能变；拉不直也照样按学到的习惯给裁法。"""
import contextlib
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PIL import Image

from attune import benshe, orient


def test_turning_a_raw_keeps_its_brightness(tmp):
    """RAW 的亮度要对着相机直出逐点比，两张得先转成一样的方向。"""
    h, w = 160, 240
    yy, xx = np.mgrid[0:h, 0:w]
    scene = np.stack([0.02 + 0.3 * (xx / w) ** 2 * (yy / h + 0.2)] * 3, -1).astype(np.float32)
    scene[:40, :80] = 0.45                          # 左上角一大块亮的：方向错了就会比错地方
    photo = tmp / "a.nef"
    photo.write_bytes(b"raw")
    raw = SimpleNamespace(sizes=SimpleNamespace(width=w, height=h, flip=0), raw_pattern=np.zeros((2, 2)),
                          num_colors=3, rgb_xyz_matrix=np.ones((4, 3)), color_matrix=np.ones((3, 4)),
                          postprocess=lambda **kw: np.rint(scene / 2 * 65535).astype(np.uint16))
    preview = Image.fromarray(np.rint(benshe.linear_to_srgb(scene) * 255).astype(np.uint8))
    old = orient._FILE
    orient.load(tmp)
    try:
        with patch.object(benshe, "open_raw", lambda p: contextlib.nullcontext(raw)), \
                patch.object(benshe, "reading", lambda p: contextlib.nullcontext()), \
                patch.object(benshe, "read_lens", lambda p: None), patch("attune.lensdb.profile", lambda p: None), \
                patch.object(benshe, "load_preview", lambda p, size: orient.apply_pil(preview, p)):
            first = benshe.decode_linear(photo, 1400)[0]
            assert abs(np.median(first / scene) - 1) < 0.02
            for k in (1, 2, 3):
                orient.turn([str(photo)], 1)
                x = benshe.decode_linear(photo, 1400)[0]
                assert x.shape[:2] == ((w, h) if k % 2 else (h, w))
                assert np.abs(np.rot90(x, k) - first).max() < 0.005, f"转了 {k * 90}°，明暗变了"
    finally:
        orient.load(old.parent if old else Path(tempfile.mkdtemp()))


def test_crops_by_habit_do_not_need_straightening():
    from attune import geometry
    from attune.compose import ComposePref
    from test_api import _import, _server
    with _server() as (request, root):
        pid = _import(request, root)
        sid = request("/api/project?id=" + pid)["items"][0]["id"]
        with patch.object(geometry, "level_info", return_value=dict(angle=None, why="没有找到")):
            assert request(f"/api/crop/suggest?id={sid}")["learned"] is False
            with patch("attune.server.App._compose_pref", lambda self: (ComposePref([1, 0, 1, 0], 8), False)):
                r = request(f"/api/crop/suggest?id={sid}")
        assert r["learned"] and r["angle"] is None and r["crops"] and all(c["angle"] == 0 for c in r["crops"])
