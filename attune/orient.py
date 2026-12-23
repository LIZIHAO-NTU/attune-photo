"""照片方向：相机朝天、朝地拍时常把方向记错，这里补转 90°。

方向是照片本身的事（和 EXIF 里的方向标记一样），不属于某个调色版本，所以在最底层读图时就转好：
缩略图、选片、调整、导出看到的都是转好的。原图不动，记录存在数据目录的 orient.json 里。

转之前画过的蒙版、去污点、裁剪框，按同样的方向换算坐标，跟着一起转。
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path

import numpy as np

_LOCK = threading.Lock()
_MAP: dict[str, int] = {}
_COUNT: dict[str, int] = {}            # 这次打开软件以来转过几次
_FILE: Path | None = None


def _key(path) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


def load(data_dir) -> None:
    global _FILE
    _FILE = Path(data_dir) / "orient.json"
    try:
        raw = json.loads(_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = {}
    with _LOCK:
        _MAP.clear()
        _MAP.update({k: int(v) % 4 for k, v in raw.items() if isinstance(v, int) and int(v) % 4})


def get(path) -> int:
    """顺时针转了几个 90°（0–3）。"""
    if not path or not _MAP:
        return 0
    with _LOCK:
        return _MAP.get(_key(path), 0)


def turns(path) -> int:
    """转过几次。渲染前后各看一眼：转过去又转回来时方向相同，次数不同，中间算的那张不能用。"""
    with _LOCK:
        return _COUNT.get(_key(path), 0) if path else 0


def turn(paths, quarter: int) -> int:
    """paths：同一张照片的 JPG / RAW。quarter：+1 顺时针，-1 逆时针。返回新的方向。"""
    paths = [p for p in paths if p]
    with _LOCK:
        k = (_MAP.get(_key(paths[0]), 0) + quarter) % 4
        for p in paths:
            _COUNT[_key(p)] = _COUNT.get(_key(p), 0) + 1
            if k:
                _MAP[_key(p)] = k
            else:
                _MAP.pop(_key(p), None)
        data = dict(_MAP)
    if _FILE is not None:
        tmp = _FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=0), encoding="utf-8")
        tmp.replace(_FILE)
    return k


def move(old, new) -> None:
    """原片换了地方（移动硬盘换了盘符）：补转的记录跟着搬过去。"""
    with _LOCK:
        k = _MAP.pop(_key(old), 0)
        if not k:
            return
        _MAP[_key(new)] = k
        data = dict(_MAP)
    if _FILE is not None:
        tmp = _FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=0), encoding="utf-8")
        tmp.replace(_FILE)


def apply_array(x: np.ndarray, path) -> np.ndarray:
    k = get(path)
    return np.ascontiguousarray(np.rot90(x, -k)) if k else x


def apply_pil(im, path):
    k = get(path)
    return im.rotate(-90 * k, expand=True) if k else im


# ---------------------------------------------------------------- 坐标换算

def _pt(x, y, q):
    """相对坐标 (x, y) 在画面顺时针转 q 个 90° 之后的位置。"""
    for _ in range(q % 4):
        x, y = 1 - y, x
    return x, y


def _flat(pts, q):
    out = []
    for i in range(0, len(pts) - 1, 2):
        out.extend(round(v, 5) for v in _pt(pts[i], pts[i + 1], q))
    return out


def turn_edit(edit: dict, q: int) -> dict:
    """把一张照片的调整（蒙版、去污点、裁剪）跟着画面转 q 个 90°。"""
    q %= 4
    if not q or not edit:
        return edit
    e = dict(edit)
    masks = []
    for m in e.get("masks") or []:
        parts = []
        for p in m.get("parts") or []:
            p = dict(p)
            if p.get("strokes"):
                p["strokes"] = [dict(s, p=_flat(s.get("p") or [], q)) for s in p["strokes"]]
            if p.get("kind") == "linear":
                p["x0"], p["y0"] = _pt(p.get("x0", 0.5), p.get("y0", 0.2), q)
                p["x1"], p["y1"] = _pt(p.get("x1", 0.5), p.get("y1", 0.6), q)
            if p.get("kind") == "radial":
                p["cx"], p["cy"] = _pt(p.get("cx", 0.5), p.get("cy", 0.5), q)
                a = p.get("angle", 0) + 90 * q          # 图像坐标 y 朝下，顺时针转画面 = 角度加 90
                p["angle"] = (a + 180) % 360 - 180
            parts.append(p)
        masks.append(dict(m, parts=parts))
    if "masks" in e:
        e["masks"] = masks
    if e.get("heal"):
        # 来源位置交给后台重新找（换算后的偏移在新画面里不一定还合适）
        e["heal"] = [{k: v for k, v in dict(s, p=_flat(s.get("p") or [], q)).items() if k not in ("dx", "dy")}
                     for s in e["heal"]]
    c = e.get("crop")
    if c:
        x, y, w, h, pv, ph = c["x"], c["y"], c["w"], c["h"], c.get("pv", 0), c.get("ph", 0)
        for _ in range(q):                            # 拉直的角度不变；竖直、水平透视换过来
            x, y, w, h, pv, ph = 1 - y - h, x, h, w, ph, -pv
        e["crop"] = dict({k: v for k, v in c.items() if k not in ("pv", "ph")}, x=round(x, 5), y=round(y, 5),
                         w=round(w, 5), h=round(h, 5), **{k: v for k, v in (("pv", pv), ("ph", ph)) if v})
    return e
