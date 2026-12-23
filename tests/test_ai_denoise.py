"""AI 降噪：用假的「模型」检查打包、增益、分块拼接、写回马赛克和缓存混合都对。真模型不进测试。"""
import hashlib

import numpy as np

from attune import ai_denoise as A
from attune.denoise import split

PATTERNS = {"RGGB": [[0, 1], [3, 2]], "GRBG": [[1, 0], [2, 3]], "BGGR": [[2, 3], [1, 0]]}


class FakeRaw:
    def __init__(self, cfa, pattern="RGGB"):
        self.raw_image_visible = cfa
        self.raw_pattern = np.array(PATTERNS[pattern])
        self.color_desc = b"RGBG"
        self.num_colors = 3
        self.black_level_per_channel = [512, 512, 512, 512]
        self.white_level = 16383
        self.rgb_xyz_matrix = np.array([[0.9, -0.3, -0.1], [-0.4, 1.2, 0.2], [-0.05, 0.2, 0.6], [0, 0, 0]])
        self.camera_whitebalance = [2.0, 1.0, 1.5, 0]


def mosaic(h, w, pattern="RGGB", noise=0.0, seed=0):
    """平滑的彩色画面拍成马赛克（两个绿一样），可以加噪点。"""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:h, 0:w] / max(h, w)
    rgb = np.stack([0.2 + 0.5 * xx, 0.3 + 0.3 * yy, 0.6 - 0.4 * xx * yy], -1)
    pat = np.array(PATTERNS[pattern])
    code = np.tile(pat, (h // 2 + 1, w // 2 + 1))[:h, :w]
    ch = np.where(code == 3, 1, code)
    v = np.take_along_axis(rgb, ch[..., None], -1)[..., 0] + noise * rng.standard_normal((h, w))
    return np.clip(512 + v * (16383 - 512) * 0.5, 0, 65535).astype(np.uint16)


def demosaic_model(gain=3.0):
    """假的模型：最近邻去马赛克，亮度乘任意倍（真模型的输出增益也是任意的）。"""
    def run(t):
        x = t[0]
        rgb = np.stack([x[0], (x[1] + x[2]) / 2, x[3]])
        return (gain * rgb.repeat(2, 1).repeat(2, 2))[None]
    return run


def blur_model(t):
    import cv2
    x = t[0]
    rgb = np.stack([x[0], (x[1] + x[2]) / 2, x[3]])
    rgb = np.stack([cv2.blur(c, (5, 5)) for c in rgb])
    return (rgb.repeat(2, 1).repeat(2, 2))[None]


class Swap:
    """临时换掉模块里的函数，用完一定换回来。"""
    def __init__(self, **kw):
        self.kw, self.old = kw, {}

    def __enter__(self):
        for k, v in self.kw.items():
            self.old[k] = getattr(A, k)
            setattr(A, k, v)

    def __exit__(self, *e):
        for k, v in self.old.items():
            setattr(A, k, v)


def test_passthrough_model_gives_back_the_same_mosaic():
    # 尺寸不是块的整数倍、不是偶数，要分好几块；三种拜耳排列都要对
    for pattern in PATTERNS:
        cfa = mosaic(1101, 1203, pattern)
        out = A.denoise_mosaic(FakeRaw(cfa.copy(), pattern), demosaic_model())
        assert out.shape == cfa.shape and out.dtype == np.uint16
        assert np.abs(out.astype(int) - cfa.astype(int)).max() <= 1, pattern


def test_denoising_model_removes_noise_but_keeps_brightness():
    cfa = mosaic(700, 900, noise=0.03)
    clean = mosaic(700, 900)
    out = A.denoise_mosaic(FakeRaw(cfa.copy()), blur_model)
    err = lambda a: np.abs(a.astype(float) - clean)[20:-20, 20:-20].mean()
    assert err(out) < err(cfa) * 0.6
    assert abs(out.astype(float).mean() - cfa.astype(float).mean()) < cfa.mean() * 0.01


def test_no_seams_between_tiles():
    cfa = mosaic(1100, 1100)
    out = A.denoise_mosaic(FakeRaw(cfa.copy()), blur_model).astype(float)
    r = out[0::2, 0::2]                          # 只看红通道，相邻差应当处处平滑
    d = np.abs(np.diff(r, axis=1))[10:-10, 10:-10]
    assert d.max() < 5 * np.median(d) + 30


def test_bright_lamp_in_the_dark_does_not_turn_into_coloured_blocks():
    """真模型的毛病：暗处有很亮的灯时，灯周围输出彩色方块，整块的亮度也被带偏。"""
    yy, xx = np.mgrid[0:700, 0:900]
    lamp = np.exp(-((yy - 300) ** 2 + (xx - 400) ** 2) / (2 * 25 ** 2)) * 3
    rng = np.random.default_rng(1)
    v = np.minimum(0.02 + lamp + 0.004 * rng.standard_normal(lamp.shape), 1)
    cfa = np.rint(512 + v * (16383 - 512)).astype(np.uint16)
    clean = 512 + np.minimum(0.02 + lamp, 1) * (16383 - 512)

    def model(t):
        assert t.max() <= 1.0001, "模型要的是没乘白平衡的输入"
        o = blur_model(t)
        if t.max() > 0.5:
            ys, xs = np.where(t[0].max(0) > 0.5)
            y0, x0 = ys.min() // 16 * 32 - 32, xs.min() // 16 * 32 - 32
            y0, x0 = max(y0, 0), max(x0, 0)
            box = o[0][:, y0:ys.max() * 2 + 32, x0:xs.max() * 2 + 32]
            box[...] = np.random.default_rng(2).uniform(-2, 4, box.shape)
        return o * -3

    out = A.denoise_mosaic(FakeRaw(cfa.copy()), model).astype(float)
    err = np.abs(out - clean)
    assert err.max() < 0.12 * 16383, "灯周围还有方块"
    assert np.array_equal(out[cfa >= 16383], cfa[cfa >= 16383]), "过曝的像素被改动了"
    far = lamp < 0.001
    assert err[far].mean() < np.abs(cfa - clean)[far].mean() * 0.6, "暗处没有降噪"


def test_thin_bright_line_keeps_its_colour():
    """亮度封顶重算时，细的亮线不能丢掉颜色（真实照片上从白色变成过黄色）。"""
    cfa = np.full((600, 600), 512 + 300, np.uint16)
    for (a, b), v in {(0, 0): 0.9, (0, 1): 0.7, (1, 0): 0.7, (1, 1): 0.4}.items():
        cfa[100 + a:500:2, 300 + b:303:2] = 512 + v * (16383 - 512)

    def model(t):
        o = demosaic_model()(t)
        if t.max() > 0.5:
            o[0][:, 96:512, 280:330] = 9
        return o

    out = A.denoise_mosaic(FakeRaw(cfa.copy()), model).astype(float)
    assert np.abs(out - cfa)[110:490].max() < 0.03 * 16383


def test_xtrans_and_odd_sensors_are_left_alone(tmp):
    raw = FakeRaw(mosaic(60, 60))
    raw.raw_pattern = np.zeros((6, 6), int)
    assert not A.supported(raw)
    A.use(tmp)
    with Swap(ready=lambda: True):
        before = raw.raw_image_visible.copy()
        assert A.apply(raw, __file__, 1.0) is False
        assert np.array_equal(before, raw.raw_image_visible)


def test_cancel_stops_between_tiles():
    calls = []
    try:
        A.denoise_mosaic(FakeRaw(mosaic(1100, 1100)), demosaic_model(), progress=lambda d, n: calls.append(d),
                         cancel=lambda: len(calls) >= 2)
    except A.Cancelled:
        assert len(calls) == 2
    else:
        raise AssertionError("not cancelled")


def test_strength_blends_with_the_cached_result(tmp):
    A.use(tmp)
    src = tmp / "a.nef"
    src.write_bytes(b"x")
    cfa = mosaic(40, 60)
    den = (cfa.astype(int) + 100).astype(np.uint16)
    d = A._cache_dir()
    d.mkdir(parents=True)
    np.save(d / (A._key(src) + ".npy"), den)
    with Swap(ready=lambda: True):
        raw = FakeRaw(cfa.copy())
        assert A.apply(raw, src, 0.5)
        assert np.abs(raw.raw_image_visible.astype(int) - (cfa.astype(int) + 50)).max() <= 1
        raw = FakeRaw(cfa.copy())
        assert A.apply(raw, src, 1.0) and np.array_equal(raw.raw_image_visible, den)
        raw = FakeRaw(cfa.copy())
        assert not A.apply(raw, src, 0.0) and np.array_equal(raw.raw_image_visible, cfa)
        # 原片改过（大小变了）：缓存不再算数
        src.write_bytes(b"changed")
        raw = FakeRaw(cfa.copy())
        assert not A.apply(raw, src, 1.0) and np.array_equal(raw.raw_image_visible, cfa)


def test_preview_never_computes_but_export_does(tmp):
    A.use(tmp)
    src = tmp / "b.nef"
    src.write_bytes(b"y")
    seen = []

    def compute(p):
        seen.append(p)
        raise RuntimeError("stop")
    with Swap(ready=lambda: True, compute=compute):
        assert not A.apply(FakeRaw(mosaic(20, 20)), src, 0.7)
        assert seen == []
        try:
            A.apply(FakeRaw(mosaic(20, 20)), src, 0.7, compute_missing=True)
        except RuntimeError:
            pass
        assert seen == [src]


def test_download_checks_size_and_checksum(tmp):
    A.use(tmp)
    blob = b"model-bytes" * 1000
    with Swap(SHA256=hashlib.sha256(blob).hexdigest(), SIZE=len(blob)):
        chunks = lambda url: (blob[i:i + 4096] for i in range(0, len(blob), 4096))
        prog = []
        p = A.download(lambda d, n: prog.append(d), fetch=chunks)
        assert p.read_bytes() == blob and prog[-1] == len(blob) and A.ready()
        p.unlink()
        # 内容被改过：删掉，不留半个文件
        try:
            A.download(fetch=lambda url: iter([blob[:-1] + b"!"]))
        except ValueError:
            pass
        else:
            raise AssertionError("bad checksum accepted")
        assert not A.model_path().exists() and not list(A.model_path().parent.glob("*.part"))
        # 比说好的大很多：中途就停
        try:
            A.download(fetch=lambda url: iter([blob, blob]))
        except ValueError:
            pass
        else:
            raise AssertionError("oversized download accepted")
        assert not A.model_path().exists()


def test_split_puts_ai_strength_third():
    assert split({"ai_denoise": 0.7, "exposure": 0.2}) == ((0.0, 0.0, 0.7), {"exposure": 0.2})
    assert split({"denoise": 0.3}) == ((0.3, 0.6), {})
    assert split({"ai_denoise": 0}) == ((0.0, 0.0), {})
