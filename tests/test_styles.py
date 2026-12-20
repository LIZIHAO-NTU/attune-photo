import numpy as np

from photoassist.styles import BUILTIN, apply, load_cube, load_lightroom_preset


def _img():
    rng = np.random.default_rng(0)
    g = np.linspace(0, 1, 64, dtype=np.float32)
    x = np.stack(np.meshgrid(g, g), -1)
    return np.concatenate([x, rng.random((64, 64, 1), dtype=np.float32)], -1)


def test_identity_cube_and_strength(tmp):
    n = 9
    lines = ["TITLE \"id\"", f"LUT_3D_SIZE {n}"]
    for b in range(n):
        for g in range(n):
            for r in range(n):
                lines.append(f"{r / (n - 1):.6f} {g / (n - 1):.6f} {b / (n - 1):.6f}")
    p = tmp / "id.cube"
    p.write_text("\n".join(lines), "utf-8")
    s = load_cube(p)
    x = _img()
    assert np.abs(apply(x, s) - x).max() < 1e-4
    assert np.abs(apply(x, BUILTIN[0], 0.0) - x).max() == 0


def test_cube_channel_order(tmp):
    """红色通道变化最快：把 R 和 B 互换的 LUT 必须真的互换。"""
    n = 5
    lines = [f"LUT_3D_SIZE {n}"]
    for b in range(n):
        for g in range(n):
            for r in range(n):
                lines.append(f"{b / (n - 1)} {g / (n - 1)} {r / (n - 1)}")
    p = tmp / "swap.cube"
    p.write_text("\n".join(lines), "utf-8")
    x = np.array([[[1.0, 0.25, 0.0]]], np.float32)
    y = apply(x, load_cube(p))
    assert np.allclose(y[0, 0], [0.0, 0.25, 1.0], atol=1e-4)


def test_builtins_change_image_and_stay_in_range():
    x = _img()
    for s in BUILTIN:
        y = apply(x, s, 1.0)
        assert y.min() >= 0 and y.max() <= 1 and np.abs(y - x).mean() > 0.01, s.name
        half = apply(x, s, 0.5)
        assert np.abs(half - (x + 0.5 * (y - x))).max() < 1e-5


LR = """<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
<rdf:Description rdf:about="" xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/"
 crs:Exposure2012="+1.00" crs:Saturation="-100" crs:Temperature="5000" crs:Clarity2012="+20">
 <crs:Name><rdf:Alt><rdf:li xml:lang="x-default">我的预设</rdf:li></rdf:Alt></crs:Name>
</rdf:Description></rdf:RDF></x:xmpmeta>"""


def test_lightroom_preset(tmp):
    p = tmp / "p.xmp"
    p.write_text(LR, "utf-8")
    s = load_lightroom_preset(p)
    assert s.name == "我的预设" and s.approx and "Clarity2012" in s.note
    x = np.full((8, 8, 3), 0.3, np.float32)
    x[..., 0] = 0.4
    y = apply(x, s)
    assert y.mean() > x.mean() + 0.05             # +1 档更亮
    assert np.ptp(y[0, 0]) < 1e-3                 # 饱和度 -100 → 灰
