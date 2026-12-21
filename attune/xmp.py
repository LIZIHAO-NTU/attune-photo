"""XMP 旁车文件：把选片结果（星级、颜色标签）写成 Lightroom / Bridge / Capture One 都能读的 .xmp。

原则：从不改动原图。默认写到用户指定的导出文件夹；只有用户明确选择「写回原文件夹」时，
才在原片旁边新建或更新 .xmp。已有的 .xmp 只改星级、标签和明确传入的裁剪。
"""
from __future__ import annotations

import math
import re
from html import escape
from itertools import product
from pathlib import Path

from . import geometry
from .i18n import t
from .exportfiles import atomic_output

CRS = "http://ns.adobe.com/camera-raw-settings/1.0/"
XMP = "http://ns.adobe.com/xap/1.0/"
_SKIP = r"<!--.*?-->|<!\[CDATA\[.*?\]\]>"

TEMPLATE = """<x:xmpmeta xmlns:x="adobe:ns:meta/" x:xmptk="Attune Photo">
 <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
  <rdf:Description rdf:about="">
  </rdf:Description>
 </rdf:RDF>
</x:xmpmeta>
"""


def crop_attrs(c: dict | None) -> dict[str, str]:
    """把裁剪换成 Camera Raw 属性。aspect 是摆正后、裁剪前的宽高比，省略时按正方形算。"""
    box = geometry.clean(c)
    if not box or "pv" in box or "ph" in box:   # 透视的算法各家不同，写进去 Lightroom 里会裁错，干脆不写
        return {}
    aspect = c.get("aspect", 1.0)
    angle = box["angle"] if abs(box["angle"]) >= 0.01 else 0.0  # 与 geometry.apply 一致
    a = math.radians(angle)
    ca, sa = math.cos(a), math.sin(a)

    # 假设 crs 以 EXIF 摆正、尚未拉直的图为准，记录框的左上和右下两个实际角点。
    # 画面逆时针转了 a，框就要绕画面中心顺时针转回 a。假设 CropAngle 顺时针为正，
    # 因而数值同号。角点定义、方向和竖拍坐标还需在 Lightroom 实测。
    def corner(x, y):
        # y 向下，以图高为单位等比旋转，再分别按宽、高归一化。
        dx, dy = (x - 0.5) * aspect, y - 0.5
        return 0.5 + (ca * dx - sa * dy) / aspect, 0.5 + sa * dx + ca * dy

    def coord(v):
        return f"{min(1.0, max(0.0, v)):.9f}".rstrip("0").rstrip(".")

    x, y = box["x"], box["y"]
    left, top = corner(x, y)
    right, bottom = corner(x + box["w"], y + box["h"])
    return {"crs:HasCrop": "True", "crs:CropAngle": f"{angle:g}", "crs:CropConstrainToWarp": "0",
            "crs:CropLeft": coord(left), "crs:CropTop": coord(top),
            "crs:CropRight": coord(right), "crs:CropBottom": coord(bottom)}


def _set_attrs(text: str, prefix: str, uri: str, attrs: dict) -> str:
    # 保留旁车里的其他设置、引号、缩进和换行。
    # 跳过注释和 CDATA 中可能出现的标签示例。
    if prefix == "xmp":
        # 星级和标签统一写成属性，删除旧元素，保留注释和 CDATA 里的示例。
        element = r"""<xmp:(Rating|Label)(?=[\s/>])(?:[^>"']|"[^"]*"|'[^']*')*?(?:/>|>.*?</xmp:\1\s*>)"""
        text = re.sub(_SKIP + "|" + element, lambda m: "" if m[1] else m[0], text, flags=re.DOTALL)
    pattern = _SKIP + r"""|(<rdf:Description\b(?:[^>"']|"[^"]*"|'[^']*')*>)"""
    tags = [m for m in re.finditer(pattern, text, re.DOTALL) if m[1]]
    if not tags:
        raise ValueError(t("不是有效的 XMP：找不到 rdf:Description"))
    # 有些旁车把星级和 Camera Raw 设置分别放在不同的 Description 里。
    attr = re.compile(r"""(\s)([\w:.-]+)\s*=\s*(?:"[^"]*"|'[^']*')""")

    def priority(t):
        names = {a[2] for a in attr.finditer(t[0])}
        return bool(names.intersection(attrs)), f"xmlns:{prefix}" in names

    m = max(tags, key=priority)
    pending = {k: escape(v) if v is not None else None for k, v in attrs.items()}

    def replace(a):
        name = a[2]
        if name not in attrs:
            return a[0]
        value = pending.pop(name, None)
        return f'{a[1]}{name}="{value}"' if value is not None else ""

    tag = attr.sub(replace, m[0])
    add = ""
    header = re.sub(_SKIP, "", text[:tags[0].start()], flags=re.DOTALL)
    if not any(a[2] == f"xmlns:{prefix}" for a in attr.finditer(header + tag)):
        add = f' xmlns:{prefix}="{uri}"'
    add += "".join(f' {name}="{value}"' for name, value in pending.items() if value is not None)
    pos = len("<rdf:Description")
    updated = tag[:pos] + add + tag[pos:]
    if prefix != "xmp":
        return text[:m.start()] + updated + text[m.end():]

    def description(t):
        if t.start() == m.start():
            return updated
        # 其他 Description 也可能残留旧星级或标签。
        return attr.sub(lambda a: "" if a[2] in attrs else a[0], t[0]) if t[1] else t[0]

    return re.sub(pattern, description, text, flags=re.DOTALL)


def sidecar_path(photo: Path, out_dir: Path | None) -> Path:
    photo = Path(photo)
    if out_dir is not None:
        return Path(out_dir) / (photo.stem + ".xmp")
    path = photo.with_suffix(".xmp")
    if path.exists():
        return path
    # 区分大小写的磁盘上也要识别大写或混合大小写的 XMP 扩展名。
    for letters in product("xX", "mM", "pP"):
        suffix = "." + "".join(letters)
        if suffix != ".xmp" and (candidate := photo.with_suffix(suffix)).is_file():
            return candidate
    return path


def write_rating(photo: str | Path, rating: int, label: str | None = None, out_dir: str | Path | None = None,
                 crop: dict | None = None, *, new: bool = False) -> Path:
    """rating: -1（拒绝）… 5；label 例如 "Green" / "Red"。无裁剪时保留已有裁剪。"""
    if not -1 <= rating <= 5:
        raise ValueError(t("rating 必须在 -1..5"))
    p = sidecar_path(Path(photo), Path(out_dir) if out_dir else None)
    p.parent.mkdir(parents=True, exist_ok=True)
    text = TEMPLATE if new or not p.exists() else p.read_bytes().decode("utf-8")
    text = _set_attrs(text, "xmp", XMP, {"xmp:Rating": str(rating), "xmp:Label": label})
    if attrs := crop_attrs(crop):
        text = _set_attrs(text, "crs", CRS, attrs)
    with atomic_output(p) as tmp:
        tmp.write_bytes(text.encode("utf-8"))
    return p


def read_rating(xmp: str | Path) -> int | None:
    t = Path(xmp).read_text("utf-8", errors="ignore")
    t = re.sub(_SKIP, "", t, flags=re.DOTALL)
    m = re.search(r"""xmp:Rating\s*=\s*["'](-?\d)["']""", t) or re.search(r"<xmp:Rating>\s*(-?\d)\s*</xmp:Rating>", t)
    return int(m.group(1)) if m else None
