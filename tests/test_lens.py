"""镜头校正：读 NEF 里的系数、把弯的线拉直、没有系数时保持原样。"""
import struct

import numpy as np

from attune import benshe, lens


def _nef(path, dist=(0.0147, -0.0085, 0.0333), on=3, vig=(0.0, 0.35, 1.89, -0.19), cut=None):
    """拼一个只有必要结构的 NEF：主目录 → 子目录 → 0xC7D5 里的小 TIFF。"""
    q = lambda v: struct.pack("<ii", round(v * (1 << 20)), 1 << 20)
    d5 = b"0100" + bytes([on]) + bytes(15) + b"".join(map(q, dist)) + q(0) + bytes(32)
    v8, v6, v4, v2 = vig
    d6 = b"0100\x01" + bytes(15) + b"".join(map(q, (v8, 0, v6, 0, v4, 0, v2, 0, 1))) + bytes(24)
    d7 = b"0100\x01" + bytes(15) + b"".join(map(q, (0.0001, 0.0003, 0, 0.0002))) + struct.pack("<i", 3) + b"".join(map(q, (0, -0.001, 0, 0.0004))) + bytes(16)
    blobs, at = b"", 8 + 2 + 12 * 3 + 4
    rows = b""
    for tag, b in ((5, d5), (6, d6), (7, d7)):
        rows += struct.pack("<HHII", tag, 7, len(b), at + len(blobs))
        blobs += b
    small = b"II*\0" + struct.pack("<I", 8) + struct.pack("<H", 3) + rows + bytes(4) + blobs
    info = b"Nikon\0\x01\x01\0\0" + small
    head = b"II*\0" + struct.pack("<I", 8) + struct.pack("<H", 1) + struct.pack("<HHII", 0x14a, 4, 1, 26) + bytes(4)
    sub = struct.pack("<H", 1) + struct.pack("<HHII", 0xc7d5, 7, len(info), 26 + 18) + bytes(4)
    path.write_bytes((head + sub + info)[:cut])
    return path


def test_reads_coefficients(tmp):
    c = lens.read(_nef(tmp / "a.NEF"))
    assert np.allclose(c.dist, (0.0333, -0.0085, 0.0147), atol=1e-5)
    assert np.allclose(c.vig, (-0.19, 1.89, 0.35, 0), atol=1e-5)
    assert np.allclose(c.red, (0.0002, 0.0003, 0.0001), atol=1e-5) and np.allclose(c.blue, (0.0004, -0.001, 0), atol=1e-5)
    assert lens.read(_nef(tmp / "off.NEF", on=2)).dist == (0, 0, 0)          # 相机里关了畸变校正，跟着不校正


def test_bad_files_are_left_alone(tmp):
    full = len(_nef(tmp / "x.NEF").read_bytes())
    for cut in (0, 4, 20, 60, full // 2):
        assert lens.read(_nef(tmp / "x.NEF", cut=cut)) is None
    (tmp / "y.NEF").write_bytes(np.random.default_rng(0).bytes(5000))
    assert lens.read(tmp / "y.NEF") is None and lens.read(tmp / "没有.NEF") is None
    assert lens.read(_nef(tmp / "z.NEF", dist=(900, 0, 0))) is None          # 离谱的数值不用


def test_lines_become_straight_without_black_edges():
    """按同一个公式把直线拍弯，校正后应该是直的。"""
    W, H = 900, 600
    for dist in ((-0.14, 0.057, 0.014), (0.033, -0.009, 0.015)):
        c = lens.Lens(dist)
        k, R = lens.scale(c, W, H), np.hypot(W, H) / 2
        y, x = np.mgrid[0:H, 0:W] + 0.5
        x, y = x - W / 2, y - H / 2
        # 传感器上的点对应的真实位置：用迭代反解
        u, v = x.copy(), y.copy()
        for _ in range(60):
            q = (u * u + v * v) / R ** 2
            g = k * (1 + q * (dist[0] + q * (dist[1] + q * dist[2])))
            u, v = x / g, y / g
        bent = np.repeat((0.5 + 0.4 * np.sin(u / 14))[..., None], 3, -1).astype(np.float32)
        want = 0.5 + 0.4 * np.sin((np.arange(W) + 0.5 - W / 2) / 14)
        fixed = lens.correct(bent, c)
        assert np.abs(bent[..., 0] - want).max() > 0.1                # 确实弯了
        assert np.abs(fixed[4:-4, 4:-4, 0] - want[4:-4]).max() < 0.02


def test_vignette_brightens_corners_only_and_size_does_not_matter():
    c = lens.Lens(vig=(0.5, 1.0, 0, 0))
    a, b = (lens.correct(np.full((h, w, 3), 0.2, np.float32), c) for w, h in ((600, 400), (2400, 1600)))
    assert abs(a[200, 300, 0] - 0.2) < 1e-3 and abs(a[0, 0, 0] / 0.2 - 2.5 ** lens.VIGNETTE) < 0.02
    assert np.abs(a - b[2::4, 2::4]).max() < 0.004


def test_camera_frame():
    from types import SimpleNamespace as N
    z = dict(width=5600, height=3728, crop_left_margin=16, crop_top_margin=8, crop_width=5568, crop_height=3712)
    assert np.allclose(benshe._camera_frame(N(**z)), (5568 / 5600, 3712 / 3728))
    assert benshe._camera_frame(N(**dict(z, crop_width=3712, crop_left_margin=944))) == (1, 1)       # 机内方形裁切不跟
    assert benshe._camera_frame(N(**dict(z, crop_width=0, crop_height=0))) == (1, 1)
    assert benshe._camera_frame(N(width=100, height=80)) == (1, 1)                                   # 老版本 rawpy 没有这些字段