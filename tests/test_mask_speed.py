"""蒙版只调「逐像素」的项目时，只算选中的那一块。前提是这些调整先裁再算和先算再裁完全一样。"""
import numpy as np

from attune.masks import POINTWISE, apply, clean
from attune.server import _clean_ops
from attune.styles import apply_ops

SAMPLE = {"exposure": 0.7, "temp": 0.5, "tint": -0.4, "highlights": -0.6, "shadows": 0.5, "whites": 0.4,
          "blacks": -0.3, "fade": 0.1, "contrast": 0.5, "curve": [[0, 0.05], [0.5, 0.6], [1, 0.95]],
          "curve_r": [[0, 0], [0.5, 0.55], [1, 1]], "curve_g": [[0, 0], [0.5, 0.45], [1, 1]],
          "curve_b": [[0, 0.1], [1, 1]], "hsl": {"Blue": [10, -0.4, -0.3], "Green": [-8, 0.3, 0.2]},
          "saturation": 0.4, "vibrance": 0.5, "split": {"shadow": [210, 0.3], "highlight": [40, 0.3], "balance": 0.2},
          "grade": {"shadow": [210, 0.3], "mid": [35, 0.2], "high": [45, 0.3], "balance": 0.1},
          "bw": [0.3, 0.6, 0.1]}


def _img():
    rng = np.random.default_rng(5)
    g = np.linspace(0, 1, 600, dtype=np.float32)
    x = np.stack([g[None, :].repeat(400, 0), g[::-1][None, :].repeat(400, 0), rng.random((400, 600), np.float32)], -1)
    return np.clip(x, 0, 1)


def test_pointwise_ops_give_the_same_result_on_a_crop():
    assert set(SAMPLE) == set(POINTWISE)
    x = _img()
    box = slice(50, 230), slice(120, 470)
    for k, v in SAMPLE.items():
        o = _clean_ops({k: v}) or {k: v}                  # split、bw 只在内置风格里用，界面不能直接设
        whole = apply_ops(x.copy(), o)[box]
        part = apply_ops(x[box].copy(), o)
        assert np.abs(whole - part).max() < 1e-6, k


def test_cropped_mask_matches_whole_image_math():
    x = _img()
    ms = clean([dict(id="m1", ops={"exposure": 0.5, "saturation": 0.3},
                     parts=[dict(kind="radial", cx=0.4, cy=0.4, rx=0.15, ry=0.1, soft=0.5)])], _clean_ops)
    from attune.masks import Picture
    a = Picture(x, None).alpha(ms[0])[..., None]
    want = np.clip(x + a * (apply_ops(x.copy(), ms[0]["ops"]) - x), 0, 1)
    got = apply(x.copy(), ms, x, None, None)
    assert np.abs(got - want).max() < 2e-3

def test_server_reuses_masked_image_while_global_sliders_move():
    import json
    import urllib.parse
    from unittest.mock import patch
    from PIL import Image
    from test_api import _TestEmbedder, _server, _wait
    with _server() as (request, root):
        src = root / "卡"
        src.mkdir()
        exif = Image.Exif()
        exif[0x8769] = {36867: "2026:01:02 10:00:00"}
        Image.fromarray(np.rint(_img() * 255).astype(np.uint8)).save(src / "a.jpg", exif=exif, quality=95)
        with patch("attune.importer._embedder", return_value=_TestEmbedder()):
            pid = _wait(request, request("/api/import", {"folder": str(src)})["job"])["project"]
        sid = request("/api/project?id=" + pid)["items"][0]["id"]

        def draft(ev):
            return request("/api/mask/draft", {"shot": sid, "masks": [dict(id="m1", ops={"exposure": ev}, parts=[
                dict(kind="radial", cx=0.4, cy=0.4, rx=0.2, ry=0.15, soft=0.5)])]})["token"]

        def look(tok, ev):
            t = urllib.parse.quote(json.dumps({"exposure": ev}))
            return request(f"/look/{sid}?style=%E6%9C%AC%E8%89%B2&s=1&w=600&m={tok}&t={t}", mime="image/jpeg")

        a = draft(0.8)
        first = look(a, 0.3)                       # 第一次：现算
        look(a, 0.0)
        assert look(a, 0.3) == first               # 拖回来：用留着的蒙版结果，和现算的一样
        assert look(draft(-0.8), 0.3) != first     # 蒙版改了：重新算


def test_continuing_from_earlier_masks_matches_a_fresh_render():
    import json
    import urllib.parse
    from unittest.mock import patch
    from PIL import Image
    from test_api import _TestEmbedder, _server, _wait
    m1 = dict(id="m1", ops={"exposure": 0.6, "denoise": 0.5}, parts=[dict(kind="radial", cx=0.4, cy=0.4, rx=0.25, ry=0.2, soft=0.5)])
    m2 = dict(id="m2", ops={"saturation": -0.5}, parts=[dict(kind="linear", x0=0.5, y0=1, x1=0.5, y1=0.5)])

    def render(warm):
        with _server() as (request, root):
            src = root / "卡"
            src.mkdir()
            exif = Image.Exif()
            exif[0x8769] = {36867: "2026:01:02 10:00:00"}
            Image.fromarray(np.rint(_img() * 255).astype(np.uint8)).save(src / "a.jpg", exif=exif, quality=95)
            with patch("attune.importer._embedder", return_value=_TestEmbedder()):
                pid = _wait(request, request("/api/import", {"folder": str(src)})["job"])["project"]
            sid = request("/api/project?id=" + pid)["items"][0]["id"]

            def look(ms):
                tok = request("/api/mask/draft", {"shot": sid, "masks": ms})["token"]
                return request(f"/look/{sid}?style=%E6%9C%AC%E8%89%B2&s=1&w=600&m={tok}", mime="image/jpeg")
            if warm:
                look([m1])                       # 先只有第一个蒙版：留下它叠好的结果
            return look([m1, m2])                # 再加第二个：从第一个的结果接着算

    assert render(True) == render(False)


def test_full_size_keeps_one_16_bit_copy():
    import io
    import json
    import urllib.parse
    from unittest.mock import patch
    from PIL import Image
    from test_api import _TestEmbedder, _server, _wait
    with patch("attune.server.MASK_CACHE_PX", 0), _server() as (request, root):     # 小图也走原尺寸那条路
        src = root / "卡"
        src.mkdir()
        exif = Image.Exif()
        exif[0x8769] = {36867: "2026:01:02 10:00:00"}
        # 用平滑的图：纯随机噪点会让 JPEG 把极小的差别放大成整块跳变，测不出精度本身
        smooth = _img()
        smooth[..., 2] = 0.5 * (smooth[..., 0] + smooth[..., 1])
        Image.fromarray(np.rint(smooth * 255).astype(np.uint8)).save(src / "a.jpg", exif=exif, quality=95)
        with patch("attune.importer._embedder", return_value=_TestEmbedder()):
            pid = _wait(request, request("/api/import", {"folder": str(src)})["job"])["project"]
        sid = request("/api/project?id=" + pid)["items"][0]["id"]
        tok = request("/api/mask/draft", {"shot": sid, "masks": [dict(id="m1", ops={"exposure": 0.7}, parts=[
            dict(kind="radial", cx=0.4, cy=0.4, rx=0.2, ry=0.15, soft=0.5)])]})["token"]

        def look(ev):
            t = urllib.parse.quote(json.dumps({"contrast": ev}))
            data = request(f"/look/{sid}?style=%E6%9C%AC%E8%89%B2&s=1&w=full&m={tok}&t={t}", mime="image/jpeg")
            return np.asarray(Image.open(io.BytesIO(data)), np.int16)
        first = look(0.3)
        look(0.0)
        again = look(0.3)
        d = np.abs(again - first)
        assert d.max() <= 2 and d.mean() < 0.02, (d.max(), d.mean())       # 16 位：只剩 JPEG 偶尔差一两级


def test_styles_and_sliders_never_change_their_input():
    # 蒙版结果、降噪结果都留着反复用：后面的风格和滑块只要原地改一下输入，留着的图就坏了，越拖越怪
    from attune.server import _TWEAK_KEYS
    from attune.styles import BUILTIN, apply
    x = _img()
    x0 = x.copy()
    for s in BUILTIN:
        for k in (0.5, 1.0, 1.5):
            apply(x, s, k)
            assert np.array_equal(x, x0), (s.name, k)
    for k in _TWEAK_KEYS:
        for v in (-0.8, 0.8):
            apply_ops(x, {k: v})
            assert np.array_equal(x, x0), (k, v)
    for k, v in SAMPLE.items():
        apply_ops(x, {k: v})
        assert np.array_equal(x, x0), k
    apply_ops(x, {"vignette": 0.5, "grain": 0.5, "keep_hue": [30, 40]})
    assert np.array_equal(x, x0)
