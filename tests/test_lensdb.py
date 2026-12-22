"""Lensfun 镜头库：认镜头、公式约定、下载安全、校正把点挪到对的地方。"""
import io
import math
import tarfile

import numpy as np

from attune import lensdb

XML = b"""<lensdatabase version="2">
<camera><maker>Sony</maker><model>ILCE-7M3</model><mount>Sony E</mount><cropfactor>1.0</cropfactor></camera>
<camera><maker>Fujifilm</maker><model>X-T4</model><mount>Fujifilm X</mount><cropfactor>1.53</cropfactor></camera>
<lens><maker>Sony</maker><model>FE 24-70mm f/2.8 GM</model><mount>Sony E</mount><cropfactor>1.0</cropfactor>
 <calibration><distortion model="ptlens" focal="24" a="0.01" b="-0.03" c="0"/><distortion model="ptlens" focal="70" a="0" b="0.01" c="0"/>
 <vignetting model="pa" focal="24" aperture="2.8" distance="1000" k1="-0.5" k2="0.1" k3="0"/></calibration></lens>
<lens><maker>Sony</maker><model>FE 24-70mm f/2.8 GM II</model><mount>Sony E</mount><cropfactor>1.0</cropfactor>
 <calibration><distortion model="ptlens" focal="24" a="0.02" b="-0.04" c="0"/></calibration></lens>
<lens><maker>Fujifilm</maker><model>XF18-55mmF2.8-4 R LM OIS</model><mount>Fujifilm X</mount><cropfactor>1.53</cropfactor>
 <calibration><distortion model="poly3" focal="18" k1="-0.03"/><tca model="linear" focal="18" kr="1.0003" kb="0.9998"/></calibration></lens>
<lens><maker>Sigma</maker><model>50mm f/1.4 DG HSM | A</model><mount>Sony E</mount><mount>Canon EF</mount><cropfactor>1.0</cropfactor>
 <calibration><distortion model="poly3" focal="50" k1="0.01"/></calibration></lens>
<lens><maker>Samyang</maker><model>50mm f/1.4 AS UMC</model><mount>Canon EF</mount><cropfactor>1.0</cropfactor>
 <calibration><distortion model="poly3" focal="50" k1="0.02"/></calibration></lens>
<lens><maker>Samyang</maker><model>8mm f/3.5 Fish-Eye</model><mount>Sony E</mount><type>fisheye</type><cropfactor>1.5</cropfactor>
 <calibration><distortion model="poly3" focal="8" k1="0.02"/></calibration></lens>
</lensdatabase>"""


def _db():
    db = lensdb.Database()
    db.add(XML)
    return db


def test_lens_names_from_exif_are_matched_exactly_or_not_at_all():
    db = _db()
    sony = db.camera("SONY", "ILCE-7M3")
    fuji = db.camera("FUJIFILM", "X-T4")
    assert sony and sony.crop == 1.0 and fuji and fuji.crop == 1.53
    assert db.lens("FE 24-70mm F2.8 GM", sony).models[0] == "FE 24-70mm f/2.8 GM"
    assert db.lens("FE 24-70mm F2.8 GM II", sony).models[0] == "FE 24-70mm f/2.8 GM II"      # 二代不能认成一代
    assert db.lens("XF18-55mmF2.8-4 R LM OIS", fuji).maker == "Fujifilm"
    assert db.lens("FE 24-105mm F4 G OSS", sony) is None                                     # 库里没有就不做
    assert db.lens("50mm F1.4 DG HSM | A", sony).maker == "Sigma"                            # 转接、副厂镜头也认
    assert db.lens("50mm F1.4", sony) is None                                                # 名字太笼统、两支都可能：不猜
    assert db.lens("8mm F3.5 Fish-Eye", sony) is None                                        # 鱼眼不拉直


def test_formulas_match_lensfun():
    """有 lensfunpy（开发环境）时，拿它的镜头库逐点核对：畸变 + 色差的位置、暗角的亮度。"""
    try:
        import glob
        import os
        import lensfunpy as lf
    except ImportError:
        return
    mine = lensdb.Database()
    for p in glob.glob(os.path.join(os.path.dirname(lf.__file__), "db_files", "*.xml")):
        mine.add(open(p, "rb").read())
    ref = lf.Database()
    W, H = 600, 400
    ys, xs = np.mgrid[0:H:10, 0:W:10].astype(np.float64)
    px, py = xs - (W - 1) / 2, ys - (H - 1) / 2
    checked = 0
    for model, cam_model in (("E 16mm f/2.8", "NEX-7"), ("E 16mm f/2.8", "ILCE-7M3"), ("FE 24-70mm f/4 ZA OSS", "ILCE-7M3"),
                             ("Canon EF 24-105mm f/4L IS USM", "Canon EOS 5D Mark III")):
        Ls = [l for l in ref.lenses if l.model == model]
        cams = [c for c in ref.cameras if c.model == cam_model]
        if not Ls or not cams:
            continue
        L, cam = Ls[0], cams[0]
        m = [x for x in mine.lenses if x.models[0] == model and abs(x.crop - L.crop_factor) < 1e-3][0]
        f = sorted({r[0] for r in m.dist})[0]
        ap = sorted({v[1] for v in m.vig})[0] if m.vig else 8.0
        ratio = m.crop / cam.crop_factor
        p = lensdb.Profile("", math.sqrt(m.aspect ** 2 + 1) * ratio, ratio, lensdb._by_focal(m.dist, f),
                           lensdb._by_focal(m.tca, f), lensdb._vignetting(m, f, ap, 1000.0))
        mod = lf.Modifier(L, cam.crop_factor, W, H)
        mod.initialize(f, ap, 1000, scale=1.0, pixel_format=np.float32, flags=lf.ModifyFlags.DISTORTION | lf.ModifyFlags.TCA)
        sp = mod.apply_subpixel_geometry_distortion()[::10, ::10]
        zs, gain = lensdb.coords(p, px, py, W, H)
        r = np.hypot(px, py) / (math.hypot(W, H) / 2) * p.C
        inside = r < 1.0                                    # 标定范围以内
        for i in range(3):
            err = np.hypot(px * zs[i] + (W - 1) / 2 - sp[..., i, 0], py * zs[i] + (H - 1) / 2 - sp[..., i, 1])[inside]
            assert err.max() * 10 < 1.5, (model, cam_model, i, err.max() * 10)        # 换算到 6000 像素宽不到 1.5 像素
        if p.vig is not None:
            mod = lf.Modifier(L, cam.crop_factor, W, H)
            mod.initialize(f, ap, 1000, scale=1.0, pixel_format=np.float32, flags=lf.ModifyFlags.VIGNETTING)
            img = np.ones((H, W, 3), np.float32)
            mod.apply_color_modification(img)
            g = img[::10, ::10, 1]
            ok = (g > 1e-3) & (g < 4) & inside
            assert np.abs(gain / g - 1)[ok].max() < 0.01
        checked += 1
    assert checked >= 2


def _tar(members):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:bz2") as t:
        for name, data, kind in members:
            info = tarfile.TarInfo(name)
            if kind == "link":
                info.type, info.linkname = tarfile.SYMTYPE, "/etc/passwd"
                t.addfile(info)
            else:
                info.size = len(data)
                t.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def test_download_keeps_only_plain_xml_files_and_refreshes(tmp):
    lensdb.use(tmp / "lensfun")
    try:
        assert not lensdb.available() and lensdb.profile(tmp / "x.NEF") is None
        before = lensdb.stamp()
        up = ".." + "/"
        data = _tar([("good.xml", XML, "file"), (up + "evil.xml", XML, "file"), ("sub/" + up + up + "x.xml", b"<a/>", "file"),
                     ("link.xml", b"", "link"), ("run.exe", b"MZ", "file")])
        n = lensdb.download(fetch=lambda url: data)
        assert n == 10                                     # 两份同样的库各 5 支（鱼眼不算）
        # 只按文件名放进镜头库文件夹：带路径的也落在文件夹里面，链接和别的文件都不要
        assert sorted(p.name for p in (tmp / "lensfun").iterdir()) == ["evil.xml", "good.xml", "x.xml"]
        assert not (tmp / "evil.xml").exists() and not (tmp / "x.xml").exists()
        assert not any(p.suffix == ".exe" or p.is_symlink() for p in tmp.rglob("*"))
        assert lensdb.available() and lensdb.stamp() == before + 1
        assert lensdb.database().lens("XF18-55mmF2.8-4 R LM OIS", None) is not None
        try:
            lensdb.download(fetch=lambda url: _tar([("bad.txt", b"x", "file")]))
            raise AssertionError("should refuse")
        except ValueError:
            pass
        assert lensdb.available() and len(list((tmp / "lensfun").iterdir())) == 3       # 下载失败，旧的镜头库还在
    finally:
        lensdb.use(tmp / "none")


def test_correction_moves_a_point_to_where_the_lens_put_it():
    W, H = 300, 200
    p = lensdb.Profile("t", math.sqrt(1.5 ** 2 + 1), 1.0, ("poly3", (-0.05,)), None, None)   # 桶形畸变
    c = lensdb.scale(p, W, H)
    zs, _ = lensdb.coords(p, np.array([100.0]), np.array([60.0]), W, H, c)
    sx, sy = 100 * zs[1][0] + (W - 1) / 2, 60 * zs[1][0] + (H - 1) / 2        # 原图上那个点
    x = np.zeros((H, W, 3), np.float32)
    x[int(round(sy)) - 1:int(round(sy)) + 2, int(round(sx)) - 1:int(round(sx)) + 2] = 1
    y = lensdb.correct(x, p)
    yy, xx = np.unravel_index(np.argmax(y[..., 1]), (H, W))
    assert abs(xx - ((W - 1) / 2 + 100)) <= 1.5 and abs(yy - ((H - 1) / 2 + 60)) <= 1.5
    # 没有黑边：四角都有内容
    full = lensdb.correct(np.ones((H, W, 3), np.float32), p)
    assert full[[0, 0, -1, -1], [0, -1, 0, -1]].min() > 0.99
