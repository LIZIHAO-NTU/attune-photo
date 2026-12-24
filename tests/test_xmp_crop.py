import io
import threading
from types import SimpleNamespace
from xml.etree import ElementTree as ET

import cv2
import numpy as np
from PIL import Image

from attune.denoise import split
from attune import versions
from attune.benshe import develop
from attune.exporter import ExportJob
from attune.imageio import exif_summary, load_preview
from attune.xmp import crop_attrs, write_rating

CRS = "http://ns.adobe.com/camera-raw-settings/1.0/"
BOX = dict(x=0.1, y=0.2, w=0.5, h=0.6, angle=0)


def _settings(path):
    tag = ET.parse(path).find(".//{http://www.w3.org/1999/02/22-rdf-syntax-ns#}Description")
    return {name.replace(f"{{{CRS}}}", "crs:"): value for name, value in tag.items()
            if name.startswith(f"{{{CRS}}}")}


def test_no_crop_and_zero_angle():
    for c in (None, {}, dict(x=0, y=0, w=1, h=1, angle=0)):
        assert crop_attrs(c) == {}
    assert crop_attrs(BOX) == {
        "crs:HasCrop": "True", "crs:CropConstrainToWarp": "0", "crs:CropAngle": "0",
        "crs:CropLeft": "0.1", "crs:CropTop": "0.2", "crs:CropRight": "0.6", "crs:CropBottom": "0.8",
    }


def _corners(attrs, size):
    # 由写出的对角线和角度重建四角。对角线在框上沿的投影就是上边。
    left, top, right, bottom, angle = (float(attrs["crs:Crop" + k])
                                       for k in ("Left", "Top", "Right", "Bottom", "Angle"))
    tl, br = np.array([[left, top], [right, bottom]]) * size
    direction = np.array([np.cos(np.radians(angle)), np.sin(np.radians(angle))])
    edge = ((br - tl) @ direction) * direction
    return np.array([tl, tl + edge, br, br - edge]) / size


def test_rotated_corners_match_inverse_render():
    # 独立求出画面旋转的逆矩阵，直接作用于拉直后的四个边界点。
    points = np.array([[0.1, 0.2], [0.6, 0.2], [0.6, 0.8], [0.1, 0.8]])
    for size in ((600, 600), (900, 600), (600, 900)):
        for angle in (8.25, -8.25):
            matrix = cv2.getRotationMatrix2D((size[0] / 2, size[1] / 2), angle, 1)
            expected = cv2.transform((points * size)[None], cv2.invertAffineTransform(matrix))[0] / size
            c = dict(BOX, angle=angle, aspect=size[0] / size[1])
            attrs = crop_attrs(c)
            assert float(attrs["crs:CropAngle"]) == angle
            np.testing.assert_allclose(_corners(attrs, size), expected, atol=1e-8, rtol=0)


def test_opposite_angles_mirror_about_vertical_center():
    # 水平居中的框左右翻转后，左上对应右上，右下对应左下。
    c = dict(BOX, x=0.25, y=0.15, angle=7)
    corners = _corners(crop_attrs(c), (1, 1))
    reflected = corners[[1, 0, 3, 2]]
    reflected[:, 0] = 1 - reflected[:, 0]
    np.testing.assert_allclose(_corners(crop_attrs(dict(c, angle=-7)), (1, 1)), reflected, atol=1e-8)


def test_write_crop_new_and_add_namespace(tmp):
    for name in ("新建", "已有星级"):
        photo = tmp / (name + ".NEF")
        if name == "已有星级":
            assert not _settings(write_rating(photo, 1))
        p = write_rating(photo, 4, "Green", crop=BOX)
        assert _settings(p) == crop_attrs(BOX)
        assert p.read_bytes().count(b"xmlns:crs=") == 1


def test_update_crop_preserves_other_settings_and_no_crop_keeps_edits(tmp):
    photo = tmp / "A.NEF"
    p = photo.with_suffix(".xmp")
    other = """crs:Exposure2012="+0.35"\r\n    crs:Temperature="5200" custom="保留 &amp; 不改" """
    p.write_bytes(f"""<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
 <rdf:Description xmlns:crs='{CRS}' {other}crs:HasCrop="False" crs:CropLeft = '0.4'
    crs:CropAngle="2.3" crs:CropConstrainToWarp="1"/>
</rdf:RDF>""".encode())
    crop = dict(BOX, angle=-5)
    write_rating(photo, 3, "Green", crop=crop)
    assert _settings(p) == {**crop_attrs(crop), "crs:Exposure2012": "+0.35", "crs:Temperature": "5200"}
    saved = p.read_bytes()
    assert other.encode() in saved and saved.count(b"xmlns:crs=") == 1
    for c in (None, {}):
        write_rating(photo, 5, "Green", crop=c)
        assert p.read_bytes() == saved.replace(b'xmp:Rating="3"', b'xmp:Rating="5"')


def test_update_separate_descriptions(tmp):
    p = tmp / "A.xmp"
    comment = f'<!-- <rdf:Description xmlns:crs="{CRS}" crs:CropAngle="8"/> -->'
    p.write_text(f"""<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
 xmlns:xmp="http://ns.adobe.com/xap/1.0/">
 {comment}
 <rdf:Description xmp:Rating="2"/>
 <rdf:Description xmlns:crs="{CRS}" crs:Exposure2012="+0.8"
crs:CropAngle = '4'/>
</rdf:RDF>""", encoding="utf-8")
    write_rating(tmp / "A.NEF", 5, "Green", crop=BOX)
    assert comment in p.read_text("utf-8")
    rating, settings = ET.parse(p).getroot()
    assert rating.get("{http://ns.adobe.com/xap/1.0/}Rating") == "5"
    assert not any(key.startswith(f"{{{CRS}}}") for key in rating.keys())
    assert settings.get(f"{{{CRS}}}CropAngle") == "0"
    assert settings.get(f"{{{CRS}}}Exposure2012") == "+0.8"


def test_import_and_render_use_upright_coordinates(tmp):
    # 左黑右白，顺时针转正后上黑下白，逆时针转正后相反。
    im = Image.new("RGB", (300, 200), "black")
    im.paste("white", (150, 0, 300, 200))
    for orientation in (6, 8):
        src = tmp / f"{orientation}.jpg"
        exif = Image.Exif()
        exif[0x0112] = orientation
        im.save(src, exif=exif)
        info = exif_summary(src)
        rendered, _, _ = develop(src, size=300)
        for image in (load_preview(src, 300), rendered):
            assert image.size == (info["width"], info["height"]) == (200, 300)
            assert (image.getpixel((100, 40))[0] < image.getpixel((100, 260))[0]) == (orientation == 6)


def test_export_uses_selected_crop_only_for_originals(tmp):
    src = tmp / "A.jpg"
    exif = Image.Exif()
    exif[0x0112] = 6
    Image.new("RGB", (300, 200)).save(src, exif=exif)
    before = src.read_bytes()
    row = dict(id=1, folder=str(tmp), stem="A", raw=None, jpg=str(src), **exif_summary(src))
    assert (row["width"], row["height"]) == (200, 300)
    crop = dict(BOX, angle=6)
    rec = versions.ensure(dict(selected=[1]))
    versions.set_edit(rec, 1, dict(style="本色", crop=crop))
    versions.create(rec, "无裁剪")
    app = SimpleNamespace(
        projects=SimpleNamespace(get=lambda pid: rec),
        profile=SimpleNamespace(read_events=lambda: [], log=lambda *a, **k: None),
        cat=SimpleNamespace(lock=threading.RLock(), shots=lambda where: [row]),
        base_render=lambda sid, size, cache: np.asarray(load_preview(src, size), np.float32) / 255,
        split=lambda sid, tweak, wait=True: split(tweak),
    )

    def export(name, **options):
        folder = tmp / name
        job = ExportJob(app, "p", str(folder), size=0, version="v1", **options)
        job._run()
        assert job.state["stage"] == "完成", job.state
        return folder

    expected = crop_attrs(dict(crop, aspect=2 / 3))
    both = export("一起", originals="all")
    assert _settings(both / "原片" / "A.xmp") == expected
    assert not (both / "成片" / "A.xmp").exists()
    with Image.open(both / "成片" / "A.jpg") as im:
        assert im.size == (100, 180)
    assert not _settings(export("只出成片") / "A.xmp")
    assert _settings(export("只出原片", originals="raw", fmt="none") / "A.xmp") == expected
    assert not _settings(export("九图", originals="all", overrides={1: dict(style="本色")}) / "原片" / "A.xmp")
    assert src.read_bytes() == before and not src.with_suffix(".xmp").exists()

    # 模拟只有 RAW、目录里缺尺寸时的已转正预览，不应为写旁车去渲染成片。
    raw = tmp / "B.NEF"
    raw.write_bytes(b"RAW")
    side = write_rating(raw, 2, crop=BOX)
    original_side = side.read_bytes()
    row.update(raw=str(raw), jpg=None, width=None, height=None)
    thumb = io.BytesIO()
    load_preview(src, 300).save(thumb, "JPEG")
    app.thumb = lambda sid, size: thumb.getvalue()
    del app.base_render
    assert _settings(export("仅RAW", originals="raw", fmt="none") / "B.xmp") == expected
    copied = export("只复制", originals="raw", fmt="none", xmp=False)
    assert (copied / "B.xmp").read_bytes() == side.read_bytes() == original_side
