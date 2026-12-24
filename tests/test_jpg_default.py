"""JPG 默认保持原样：相机或作者已经调过一次颜色。以前调好的照片不变，RAW 不受影响。"""
import numpy as np
from PIL import Image

from attune.benshe import Params, develop, develop_float
from attune.config import Config
from attune.imageio import load_preview
from attune.server import App
from attune.styles import apply_ops
from test_api import _import, _server
from test_export_precision import _gradient


def _dim(path):
    """偏暗、偏黄的照片：以前的「本色」一定会动它。"""
    y, x = np.mgrid[0:200, 0:300].astype(np.float32)
    a = np.stack([x / 300 * 120 + 20, y / 200 * 100 + 15, (x + y) / 500 * 60 + 5], 2)
    Image.fromarray(a.astype(np.uint8)).save(path, quality=95)
    return path


def test_every_level_survives():
    ramp = np.arange(256, dtype=np.uint8)
    im = np.stack([np.tile(ramp, (256, 1)), np.tile(ramp[:, None], (1, 256)), np.full((256, 256), 250, np.uint8)], 2)
    from tempfile import TemporaryDirectory
    from pathlib import Path
    with TemporaryDirectory() as d:
        p = Path(d) / "a.png"
        Image.fromarray(im).save(p)
        out, params, raw = develop(p, size=256)
        assert np.array_equal(np.asarray(out), im) and params == Params() and not raw      # 高光的颜色也一点不差


def test_jpg_is_left_alone_and_auto_is_one_click(tmp):
    src = _dim(tmp / "a.jpg")
    out, _, _ = develop(src, size=300)
    assert np.array_equal(np.asarray(out), np.asarray(load_preview(src, 300)))
    with _server() as (request, root):
        pid = _import(request, root)
        app = App(Config(root, cpu=True), "测试")
        try:
            sid = app.cat.upsert_shot(dict(key="dim", folder=str(tmp), stem="a", raw=None, jpg=str(src)))
            assert app.auto_ops(sid) == {}                                  # 滑块都从 0 开始
            ops = app.suggest_ops(sid)
            assert ops.get("exposure", 0) > 0, ops
            assert app.auto_ops(sid) == {}                                  # 只是建议，没有改动
            plain = app.base_render(sid, 300)
            goal = develop_float(src, None, 300, jpg_auto=True)[0]
            assert np.abs(apply_ops(plain, ops) - goal).mean() < 0.35 * np.abs(plain - goal).mean()
        finally:
            app.cat.close()
        item = request("/api/project?id=" + pid)["items"][0]
        assert item["plain"] is True
        assert request(f"/api/auto?id={item['id']}") == {}
        assert isinstance(request(f"/api/auto?suggest=1&id={item['id']}"), dict)


def test_upgrade_keeps_finished_jpgs():
    with _server() as (request, root):
        pid = _import(request, root)
        a, b = [i["id"] for i in request("/api/project?id=" + pid)["items"]][:2]
        request("/api/look/choose", {"project": pid, "shot": a, "style": "本色", "ops": {"exposure": 0.2}})
        (root / "old_jpg.json").unlink()                                    # 旧版本留下的数据：没有这份记录
        for _ in range(2):                                                  # 第二次打开读记下来的名单
            app = App(Config(root, cpu=True), "测试")
            try:
                files = {i: app._shot_files(i)["jpg"] for i in (a, b)}
                old = np.asarray(develop(files[a], size=400, jpg_auto=True)[0])
                assert np.array_equal(np.rint(app.base_render(a, 400) * 255), old)          # 调过的一点不变
                assert not np.array_equal(old, np.asarray(load_preview(files[a], 400)))
                assert np.array_equal(np.rint(app.base_render(b, 400) * 255), np.asarray(load_preview(files[b], 400)))
                assert {i["id"]: i["plain"] for i in app.project_view(pid)["items"]} == {a: False, b: True}
            finally:
                app.cat.close()
            request("/api/look/choose", {"project": pid, "shot": b, "style": "本色", "ops": {"exposure": 0.2}})   # 升级以后才调的，仍按新的


def test_raw_and_own_merges_still_get_the_default_look(tmp):
    _gradient(tmp / "a.dng")
    new, _, raw = develop(tmp / "a.dng", size=400)
    old, p, _ = develop(tmp / "a.dng", size=400, old=True)
    assert raw and p.sat == 1.15 and np.asarray(new).std() > 5 and np.asarray(old).std() > 5
    app = App(Config(tmp, cpu=True), "测试")
    try:
        row = dict(id=9, raw=None, jpg=str(tmp / "merged" / "pano_x_3.tif"))
        assert not app.keeps_original(row) and not app.keeps_original(dict(id=9, raw="a.dng", jpg="a.jpg"))
        assert app.keeps_original(dict(id=9, raw=None, jpg="a.heic"))
    finally:
        app.cat.close()
