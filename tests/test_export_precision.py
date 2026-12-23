from contextlib import contextmanager

import cv2
import numpy as np
from PIL import Image

from attune import benshe, outfmt
from attune.config import Config
from attune.exporter import ExportJob
from attune.server import App
from attune.styles import apply_ops


def _gradient(path):
    # 16 位 RGGB 马赛克，不带内嵌预览，让 rawpy 实际解码。
    ramp = np.tile(np.linspace(0, 65535, 4096, dtype=np.uint16), (64, 1))
    Image.fromarray(ramp).save(path, "TIFF", tiffinfo={
        262: 32803, 33421: (2, 2), 33422: bytes([0, 1, 1, 2]),
        50706: bytes([1, 4, 0, 0]), 50708: "Test Gradient", 50717: 65535,
    })


@contextmanager
def _project(src):
    app = App(Config(src.parent), "测试")
    app._base_cache = {}
    try:
        raw = src.suffix == ".dng"
        sid = app.cat.upsert_shot(dict(key=src.name, folder=str(src.parent), stem=src.stem,
                                       raw=str(src) if raw else None, jpg=None if raw else str(src)))
        pid = app.projects.create([sid])["id"]
        yield app, pid, sid
    finally:
        app.cat.close()


def _export(project, dest, fmt, tweak=None):
    app, pid, sid = project
    job = ExportJob(app, pid, str(dest), size=4096, fmt=fmt, xmp=False, ids=[sid],
                    overrides={sid: dict(style="本色", tweak=tweak)})
    job._run()
    assert job.state["stage"] == "完成", job.state
    return next(dest.glob("*" + outfmt.FORMATS[fmt][1]))


def _render(src):
    x, raw = benshe.decode_linear(src, 4096)
    return benshe.render(x, benshe.analyze(x, raw), raw)


def _old_base(src):
    # 固定原先在微调之前就量化为 8 位的顺序。
    return np.rint(_render(src) * 255).astype(np.uint8).astype(np.float32) / 255


def _read16(path):
    x = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_UNCHANGED)
    assert x.dtype == np.uint16
    return x[..., ::-1]


def test_raw_tiff16_gradient_with_and_without_preview(tmp):
    src = tmp / "a.dng"
    _gradient(src)
    with _project(src) as project:
        app, _, sid = project
        first = _read16(_export(project, tmp / "cold", "tiff16"))
        levels = np.unique(first[32, :, 1]).size
        assert levels > 2048, levels
        assert not app._base_cache
        preview = app.base_render(sid, 4096).copy()
        second = _read16(_export(project, tmp / "warm", "tiff16"))
        assert np.array_equal(first, second)
        tweak = dict(exposure=0.37, contrast=0.15)
        adjusted = _read16(_export(project, tmp / "adjusted", "tiff16", tweak))
        expected = apply_ops(_render(src), tweak)
        assert np.array_equal(adjusted, np.rint(expected * 65535).astype(np.uint16))
        assert np.array_equal(app.base_render(sid, 4096), preview)


def test_raw_8bit_exports_match_old_pixels(tmp):
    src = tmp / "a.dng"
    _gradient(src)
    tweak = dict(exposure=0.37, contrast=0.15)
    expected = apply_ops(_old_base(src), tweak)
    with _project(src) as project:
        for fmt, (_, ext, _) in outfmt.FORMATS.items():
            if fmt == "tiff16":
                continue
            ref = outfmt.save(expected, tmp / ("old" + ext), fmt)
            actual = _export(project, tmp / fmt, fmt, tweak)
            with Image.open(ref) as a, Image.open(actual) as b:
                assert np.array_equal(np.asarray(a), np.asarray(b)), fmt


def test_jpeg_source_tiff16_keeps_the_photo(tmp):
    src = tmp / "a.jpg"
    Image.fromarray(np.random.default_rng(7).integers(0, 256, (64, 128, 3), dtype=np.uint8)).save(src)
    with _project(src) as project:
        actual = _read16(_export(project, tmp / "out", "tiff16"))
        with Image.open(src) as im:                                       # 没调过的 JPG 导出来就是原样
            assert np.array_equal(actual, np.asarray(im).astype(np.uint16) * 257)
