"""XMP 旁车文件：把选片结果（星级、颜色标签）写成 Lightroom / Bridge / Capture One 都能读的 .xmp。

原则：从不改动原图。默认写到用户指定的导出文件夹；只有用户明确选择「写回原文件夹」时，
才在原片旁边新建或更新 .xmp（已有的 .xmp 只改 Rating / Label 两个属性，其余内容原样保留）。
"""
from __future__ import annotations

import re
from itertools import product
from pathlib import Path

TEMPLATE = """<x:xmpmeta xmlns:x="adobe:ns:meta/" x:xmptk="Attune Photo">
 <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
  <rdf:Description rdf:about=""
    xmlns:xmp="http://ns.adobe.com/xap/1.0/"
    xmp:Rating="{rating}"{label}>
  </rdf:Description>
 </rdf:RDF>
</x:xmpmeta>
"""


def _set_attr(text: str, name: str, value: str | None) -> str:
    pat = re.compile(rf'(\s){re.escape(name)}="[^"]*"')
    if value is None:
        return pat.sub("", text)
    if pat.search(text):
        return pat.sub(lambda m: f'{m.group(1)}{name}="{value}"', text, count=1)
    # 加到第一个 rdf:Description 上，并确保声明了 xmp 命名空间
    m = re.search(r"<rdf:Description\b", text)
    if not m:
        raise ValueError("不是有效的 XMP：找不到 rdf:Description")
    ins = f' {name}="{value}"'
    if 'xmlns:xmp="http://ns.adobe.com/xap/1.0/"' not in text:
        ins = ' xmlns:xmp="http://ns.adobe.com/xap/1.0/"' + ins
    return text[:m.end()] + ins + text[m.end():]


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


def write_rating(photo: str | Path, rating: int, label: str | None = None, out_dir: str | Path | None = None) -> Path:
    """rating: -1（拒绝）… 5；label 例如 "Green" / "Red"。返回写入的 .xmp 路径。"""
    if not -1 <= rating <= 5:
        raise ValueError("rating 必须在 -1..5")
    p = sidecar_path(Path(photo), Path(out_dir) if out_dir else None)
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.exists():
        text = p.read_text("utf-8")
        text = _set_attr(text, "xmp:Rating", str(rating))
        text = _set_attr(text, "xmp:Label", label)
    else:
        text = TEMPLATE.format(rating=rating, label=f'\n    xmp:Label="{label}"' if label else "")
    tmp = p.with_suffix(".xmp.tmp")
    tmp.write_text(text, "utf-8")
    tmp.replace(p)
    return p


def read_rating(xmp: str | Path) -> int | None:
    t = Path(xmp).read_text("utf-8", errors="ignore")
    m = re.search(r'xmp:Rating="(-?\d)"', t) or re.search(r"<xmp:Rating>(-?\d)</xmp:Rating>", t)
    return int(m.group(1)) if m else None
