"""Lensfun 开源镜头库：给尼康 Z 内置参数以外的镜头做校正（畸变、色差、暗角）。

- 镜头库不随安装包，用户第一次用到时（修图页「未做镜头校正」旁边）点一下才下载：
  Lensfun 官方的数据更新地址，压缩包约 0.5 MB，数据许可 CC BY-SA 3.0。不会自己联网。
- 只用镜头库里的数据，校正公式在这里自己实现（不带 lensfun 的程序库，安装包不变大）。
  公式和坐标约定对着 lensfunpy 1.18（开发时的参照，不随软件发布）逐点核对过（tests/test_lensdb.py）：
  · 畸变、色差：r = 到画面中心的距离 / 半对角线 × √(标定画幅比² + 1) × 标定裁切系数 / 相机裁切系数
      poly3: rd = ru(1 - k1 + k1 ru²)；poly5: rd = ru(1 + k1 ru² + k2 ru⁴)；
      ptlens: rd = ru(a ru³ + b ru² + c ru + 1 - a - b - c)
      色差在畸变后的坐标上：linear: r' = k r；poly3: r' = r(b r² + c r + v)
  · 暗角：r = 距离 / 半对角线 × 标定裁切系数 / 相机裁切系数；pa: 亮度 × (1 + k1 r² + k2 r⁴ + k3 r⁶)
  · 标定焦距之间的插值和 lensfun 不完全一样（见 _by_focal），差别在 0.1% 画面以内
- 鱼眼镜头不处理。
- 认不准镜头（名字对不上、对上好几支不同的）就不校正：宁可不做，不能做错。
"""
from __future__ import annotations

import io
import math
import re
import tarfile
import threading
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

URL = "https://lensfun.github.io/db/version_2.tar.bz2"
MAX_DOWNLOAD = 8 << 20          # 压缩包现在约 0.5 MB；太大就当作不对
MAX_FILE = 4 << 20
VIGNETTE = 0.6                  # 和尼康内置参数一样，暗角只补六成，保留拍的时候的样子
_FOLDER: Path | None = None
_LOCK = threading.Lock()
_DB = None                      # (stamp, Database)
_STAMP = 0                      # 每次下载后 +1，缓存靠它失效


def use(folder: Path) -> None:
    """服务器启动时告诉镜头库放在哪（数据目录下的 lensfun）。"""
    global _FOLDER, _DB
    _FOLDER, _DB = Path(folder), None
    _restore_old(_FOLDER)


def _restore_old(dst: Path) -> None:
    """换新镜头库换到一半失败了：把原来的放回去。"""
    old = dst.with_name(dst.name + ".old")
    if old.is_dir() and not dst.exists():
        try:
            old.rename(dst)
        except OSError:
            pass                               # 文件夹正被占用：下次启动再放


def folder() -> Path:
    if _FOLDER is None:
        from .config import default_data_dir
        return default_data_dir() / "lensfun"
    return _FOLDER


def available() -> bool:
    return any(folder().glob("*.xml"))


def stamp() -> int:
    return _STAMP


def download(fetch=None) -> int:
    """下载并换上新的镜头库，返回镜头数。fetch(url) -> bytes 可以换成测试用的。
    只收顶层的 .xml 文件、单个不超过 4 MB；先解到临时目录、解析通过再整体换上。"""
    global _DB, _STAMP
    if fetch is None:
        def fetch(url):
            import urllib.request
            req = urllib.request.Request(url, headers={"User-Agent": "AttunePhoto"})
            with urllib.request.urlopen(req, timeout=30) as r:
                data = r.read(MAX_DOWNLOAD + 1)
            return data
    data = fetch(URL)
    if len(data) > MAX_DOWNLOAD:
        raise ValueError("lens database too large")
    files = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as t:
        for m in t.getmembers():
            name = m.name.rsplit("/", 1)[-1]
            if not m.isfile() or not re.fullmatch(r"[A-Za-z0-9_.-]+\.xml", name) or m.size > MAX_FILE:
                continue
            files[name] = t.extractfile(m).read()
    if not files:
        raise ValueError("no lens data in download")
    db = Database()
    for b in files.values():
        db.add(b)
    if not db.lenses:
        raise ValueError("no lenses in download")
    dst = folder()
    tmp = dst.with_name(dst.name + ".part")
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    for name, b in files.items():
        (tmp / name).write_bytes(b)
    with _LOCK:
        old = dst.with_name(dst.name + ".old")
        shutil.rmtree(old, ignore_errors=True)
        if dst.exists():
            dst.rename(old)
        try:
            tmp.rename(dst)
        except OSError:
            _restore_old(dst)
            raise
        shutil.rmtree(old, ignore_errors=True)
        _DB = None
        _STAMP += 1
        _profile.cache_clear()
    return len(db.lenses)


def database() -> "Database | None":
    global _DB
    with _LOCK:
        if _DB is None or _DB[0] != _STAMP:
            files = sorted(folder().glob("*.xml"))
            if not files:
                return None
            db = Database()
            for p in files:
                try:
                    db.add(p.read_bytes())
                except ET.ParseError:
                    continue
            _DB = (_STAMP, db)
        return _DB[1]


# ---------------------------------------------------------------- 镜头库

def _num(s, default=0.0):
    try:
        return float(s)
    except (TypeError, ValueError):
        return default


def _ratio(s, default=1.5):
    if not s:
        return default
    if ":" in s:
        a, b = s.split(":", 1)
        return _num(a, 3) / max(_num(b, 2), 1e-6)
    return _num(s, default)


@dataclass
class Camera:
    maker: str
    models: list
    mount: str
    crop: float


@dataclass
class LensData:
    maker: str
    models: list
    mounts: list
    crop: float
    aspect: float
    focal: tuple                            # (最短, 最长)
    dist: list = field(default_factory=list)       # (焦距, 模型, 系数)
    tca: list = field(default_factory=list)
    vig: list = field(default_factory=list)        # (焦距, 光圈, 距离, k1, k2, k3)


class Database:
    def __init__(self):
        self.cameras: list[Camera] = []
        self.lenses: list[LensData] = []

    def add(self, xml: bytes) -> None:
        root = ET.fromstring(xml)
        for c in root.iter("camera"):
            models = [m.text.strip() for m in c.findall("model") if m.text]
            maker = (c.findtext("maker") or "").strip()
            if models:
                self.cameras.append(Camera(maker, models, (c.findtext("mount") or "").strip(), _num(c.findtext("cropfactor"), 1)))
        for l in root.iter("lens"):
            models = [m.text.strip() for m in l.findall("model") if m.text]
            if not models or "fisheye" in (l.findtext("type") or "").lower():
                continue                                # 鱼眼不拉直：那是它要的效果
            crop = _num(l.findtext("cropfactor"), 1)
            aspect = _ratio(l.findtext("aspect-ratio"))
            lens = LensData((l.findtext("maker") or "").strip(), models, [m.text.strip() for m in l.findall("mount") if m.text],
                            crop, aspect, (0.0, 0.0))
            for cal in l.findall("calibration"):
                ccrop = _num(cal.get("cropfactor"), crop)
                cas = _ratio(cal.get("aspect-ratio"), aspect)
                if (ccrop, cas) != (crop, aspect):      # 一支镜头只用一套标定画幅：和镜头本身写的不一样的标定跳过
                    continue
                for d in cal.findall("distortion"):
                    m = d.get("model")
                    keys = {"poly3": ("k1",), "poly5": ("k1", "k2"), "ptlens": ("a", "b", "c")}.get(m)
                    if keys:
                        lens.dist.append((_num(d.get("focal")), m, tuple(_num(d.get(k)) for k in keys)))
                for d in cal.findall("tca"):
                    m = d.get("model")
                    if m == "linear":
                        lens.tca.append((_num(d.get("focal")), m, (_num(d.get("kr"), 1), _num(d.get("kb"), 1))))
                    elif m == "poly3":
                        lens.tca.append((_num(d.get("focal")), m, tuple(_num(d.get(k), dv) for k, dv in
                                                                       (("vr", 1), ("vb", 1), ("cr", 0), ("cb", 0), ("br", 0), ("bb", 0)))))
                for d in cal.findall("vignetting"):
                    if d.get("model") == "pa":
                        lens.vig.append((_num(d.get("focal")), _num(d.get("aperture")), _num(d.get("distance"), 1000),
                                         _num(d.get("k1")), _num(d.get("k2")), _num(d.get("k3"))))
            fs = [f for f, *_ in lens.dist] + [f for f, *_ in lens.tca] + [v[0] for v in lens.vig]
            if not fs:
                continue
            lens.focal = (min(fs), max(fs))
            self.lenses.append(lens)

    # ---- 认相机、认镜头
    def camera(self, make: str | None, model: str | None) -> Camera | None:
        if not model:
            return None
        want = _flat(model)
        mk = _flat(make or "")
        hits = []
        for c in self.cameras:
            for m in c.models:
                f = _flat(m)
                if f == want or (mk and _flat(c.maker) + f == mk + want) or (mk and f == want.removeprefix(mk)):
                    hits.append(c)
                    break
        if not hits:
            return None
        if mk:
            same = [c for c in hits if _flat(c.maker).startswith(mk[:4]) or mk.startswith(_flat(c.maker)[:4])]
            hits = same or hits
        return hits[0]

    def lens(self, name: str | None, camera: Camera | None) -> LensData | None:
        """按 EXIF 里的镜头名找。数字（焦段、光圈）必须完全一致，字母词要大部分对上；
        最好的分数有好几支不同的镜头并列时不认。"""
        if not name:
            return None
        nums, words = _tokens(name)
        if not nums:
            return None
        best, cands = -1.0, []
        for l in self.lenses:
            mount = 0.3 if camera is not None and camera.mount in l.mounts else 0.0     # 卡口对得上优先；转接的也认
            for m in l.models:
                n2, w2 = _tokens(m)
                if n2 != nums:
                    continue
                w2 = [w for w in w2 if w not in _maker_words(l.maker)]
                if not w2:
                    hit = 1.0
                else:
                    hit = sum(w in words for w in w2) / len(w2)
                    if hit < 0.6:
                        continue
                extra = sum(w not in w2 and w not in _maker_words(l.maker) for w in words)
                score = hit * 10 - extra * 0.5 + mount
                if score > best + 1e-9:
                    best, cands = score, [l]
                elif abs(score - best) < 1e-9 and l not in cands:
                    cands.append(l)
        if not cands:
            return None
        if len({(c.maker, c.models[0]) for c in cands}) > 1:
            return None
        # 同一支镜头在库里有好几套标定（全画幅、APS-C 各一套）：用裁切系数和相机最接近的
        crop = camera.crop if camera is not None else 1.0
        return min(cands, key=lambda c: abs(math.log(c.crop / crop)))


def _flat(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


_MAKERS = {"canon", "nikon", "nikkor", "sony", "fujifilm", "fujinon", "fuji", "sigma", "tamron", "tokina", "samyang",
           "olympus", "panasonic", "leica", "lumix", "pentax", "ricoh", "zeiss", "viltrox", "ttartisan", "7artisans", "laowa",
           "om", "system", "digital"}


def _maker_words(maker: str) -> set:
    return set(_tokens(maker)[1]) | _MAKERS


def _tokens(s: str):
    """(数字集合, 字母词列表)。'XF18-55mmF2.8-4 R LM OIS' -> ({18,55,2.8,4}, [xf, mm, f, r, lm, ois])"""
    s = s.lower().replace(",", ".")
    s = re.sub(r"(\d)mm", r"\1 ", s)                    # 18-55mmF2.8 -> 18-55 F2.8
    s = re.sub(r"(?<![a-z])f/?(?=\d)", " ", s)
    nums = set()
    for n in re.findall(r"\d+(?:\.\d+)?", s):
        v = float(n)
        nums.add(f"{v:g}")
    words = [w for w in re.findall(r"[a-z]+", s) if w not in ("mm", "f")]
    return frozenset(nums), words


# ---------------------------------------------------------------- 按焦段、光圈插值

def _by_focal(rows, focal):
    """rows: (焦距, 模型, 系数)。标定焦距之间按 1/焦距 做三次 Hermite 插值（切线按间距换算）。
    畸变大致随 1/焦距 变化；在整个镜头库上和 lensfun 本身的结果比，中位差 0.6 像素、95% 在 4 像素以内（6000 像素宽）。"""
    if not rows:
        return None
    model = rows[0][1]
    rows = sorted({r[0]: r for r in rows if r[1] == model}.values(), key=lambda r: -1 / max(r[0], 1e-3))
    for r in rows:
        if abs(r[0] - focal) < 1e-3:
            return model, r[2]
    X = [-1 / max(r[0], 1e-3) for r in rows]
    x = -1 / max(focal, 1e-3)
    if len(rows) == 1 or x <= X[0]:
        return model, rows[0][2]
    if x >= X[-1]:
        return model, rows[-1][2]
    i = max(j for j in range(len(X)) if X[j] < x)
    t = (x - X[i]) / (X[i + 1] - X[i])
    t2, t3 = t * t, t * t * t
    c = []
    for k in range(len(rows[i][2])):
        y2, y3 = rows[i][2][k], rows[i + 1][2][k]
        tg2 = (y3 - rows[i - 1][2][k]) * (X[i + 1] - X[i]) / (X[i + 1] - X[i - 1]) if i > 0 else y3 - y2
        tg3 = (rows[i + 2][2][k] - y2) * (X[i + 1] - X[i]) / (X[i + 2] - X[i]) if i + 2 < len(rows) else y3 - y2
        c.append((2 * t3 - 3 * t2 + 1) * y2 + (t3 - 2 * t2 + t) * tg2 + (-2 * t3 + 3 * t2) * y3 + (t3 - t2) * tg3)
    return model, tuple(c)


def _vignetting(lens: LensData, focal, aperture, distance):
    """按 lensfun 的办法：在（焦距、1/光圈、1/距离）空间里按距离反比加权。"""
    if not lens.vig:
        return None
    f0, f1 = lens.focal
    df = (f1 - f0) or 1.0
    best = None
    ws, acc = 0.0, np.zeros(3)
    for f, a, d, *k in lens.vig:
        dist = math.sqrt(((f - focal) / df) ** 2 + (4 / a - 4 / aperture) ** 2 + (0.1 / d - 0.1 / distance) ** 2)
        if dist < 1e-4:
            return tuple(k)
        w = 1 / dist ** 3.5
        ws += w
        acc += w * np.array(k)
        best = dist if best is None else min(best, dist)
    if best is None or best > 1:            # 离最近的标定太远，不做
        return None
    return tuple(acc / ws)


# ---------------------------------------------------------------- 一张照片的校正参数

@dataclass(frozen=True)
class Profile:
    lens: str                       # 认出来的镜头（显示用）
    C: float                        # 畸变 / 色差的半径换算
    Cv: float                       # 暗角的半径换算
    dist: tuple | None              # (模型, 系数)
    tca: tuple | None
    vig: tuple | None


def profile_for(make, model, lens_name, focal, fnum, distance=1000.0) -> Profile | None:
    db = database()
    if db is None or not focal:
        return None
    cam = db.camera(make, model)
    if cam is None:
        return None
    lens = db.lens(lens_name, cam)
    if lens is None:
        return None
    ratio = lens.crop / max(cam.crop, 1e-3)
    C = math.sqrt(lens.aspect ** 2 + 1) * ratio
    dist = _by_focal(lens.dist, focal)
    tca = _by_focal(lens.tca, focal)
    vig = _vignetting(lens, focal, fnum or 8.0, distance or 1000.0) if fnum else None
    if dist is None and tca is None and vig is None:
        return None
    return Profile(f"{lens.maker} {lens.models[0]}".strip(), C, ratio, dist, tca, vig)


HEAD = 1 << 20      # 只读文件开头 1 MB


def _tiff_fields(buf: bytes, base: int) -> dict:
    """buf[base:] 是一段 TIFF：读 IFD0 和 EXIF 子目录里的厂商、机型、镜头、焦距、光圈。越界的一律跳过。"""
    import struct
    E = "<" if buf[base:base + 2] == b"II" else ">"
    out = {}

    def ifd(off, depth=0):
        at = base + off
        if off <= 0 or at + 2 > len(buf) or depth > 1:
            return
        n, = struct.unpack_from(E + "H", buf, at)
        if n > 400 or at + 2 + 12 * n > len(buf):
            return
        for i in range(n):
            tag, kind, count, raw = struct.unpack_from(E + "HHI4s", buf, at + 2 + 12 * i)
            size = {2: 1, 5: 8, 10: 8, 3: 2, 4: 4}.get(kind, 1) * count
            pos = base + struct.unpack(E + "I", raw)[0] if size > 4 else at + 2 + 12 * i + 8
            if pos + size > len(buf) or size > 4096:
                continue
            if kind == 2 and tag in (271, 272, 0xA434, 0xA433):
                v = buf[pos:pos + size].split(b"\x00")[0].decode("latin-1").strip()
                if v:
                    out.setdefault(tag, v)
            elif kind in (5, 10) and tag in (0x920A, 0x829D):
                a, b = struct.unpack_from(E + ("II" if kind == 5 else "ii"), buf, pos)
                if b:
                    out.setdefault(tag, a / b)
            elif tag == 0x8769 and kind in (4, 13):
                ifd(struct.unpack(E + "I", raw)[0], depth + 1)

    ifd(struct.unpack_from(E + "I", buf, base + 4)[0])
    return out


def _raw_exif(path: str):
    """从 RAW 文件开头的 TIFF / EXIF 结构里读：厂商、机型、镜头、焦距、光圈。
    NEF、ARW、CR2、DNG、PEF、ORF、RW2 本身就是 TIFF；CR3、RAF 里面也嵌着 TIFF 块。
    （相机内嵌预览的 EXIF 常常不写镜头名，所以不用它。）读不到返回 None。"""
    try:
        with open(path, "rb") as f:
            buf = f.read(HEAD)
    except OSError:
        return None
    got = {}
    for m in re.finditer(rb"II\*\x00|MM\x00\*", buf):
        try:
            for k, v in _tiff_fields(buf, m.start()).items():
                got.setdefault(k, v)
        except Exception:
            continue
        if all(k in got for k in (271, 272, 0xA434, 0x920A, 0x829D)):
            break
    if 272 not in got:
        return None
    return got.get(271), got.get(272), got.get(0xA434), got.get(0x920A), got.get(0x829D)


from functools import lru_cache


@lru_cache(maxsize=256)
def _profile(path: str, mtime: float, stamp_: int) -> Profile | None:
    ex = _raw_exif(path)
    if ex is None:
        return None
    try:
        return profile_for(*ex)
    except Exception:
        return None


def profile(path) -> Profile | None:
    """这张 RAW 在镜头库里的校正参数；没下载镜头库、认不出镜头都返回 None。"""
    if not available():
        return None
    import os
    try:
        mt = os.path.getmtime(path)
    except OSError:
        return None
    return _profile(str(path), mt, _STAMP)


# ---------------------------------------------------------------- 校正

def _geom(model, k, r):
    if model == "poly3":
        return 1 - k[0] + k[0] * r * r
    if model == "poly5":
        r2 = r * r
        return 1 + k[0] * r2 + k[1] * r2 * r2
    a, b, c = k                                      # ptlens
    return a * r * r * r + b * r * r + c * r + 1 - a - b - c


def _tca(model, k, r, ch):
    if model == "linear":
        return k[0] if ch == 0 else k[1]
    v, c, b = (k[0], k[2], k[4]) if ch == 0 else (k[1], k[3], k[5])
    return b * r * r + c * r + v


def scale(p: Profile, W: int, H: int) -> float:
    """整体缩放多少刚好没有黑边：沿画框一圈取最严的一处（只看畸变）。"""
    if p.dist is None:
        return 1.0
    hd = math.hypot(W, H) / 2
    t = np.linspace(0, 1, 256)
    edge = np.concatenate([np.stack([t * W / 2, np.full_like(t, H / 2)], 1), np.stack([np.full_like(t, W / 2), t * H / 2], 1)])
    ru = np.hypot(edge[:, 0], edge[:, 1]) / hd * p.C
    lo, hi = 0.5, 2.0
    for _ in range(40):                                  # 找最大的 c，使边上的点采样都不出界
        c = (lo + hi) / 2
        f = _geom(*p.dist, ru * c) * c
        if (np.abs(edge[:, 0] * f) <= W / 2 + 1e-6).all() and (np.abs(edge[:, 1] * f) <= H / 2 + 1e-6).all():
            lo = c
        else:
            hi = c
    return lo


def coords(p: Profile, px, py, w: int, h: int, c: float = 1.0):
    """输出图上的点（相对画面中心的像素坐标）→ 红、绿、蓝各自在原图上的放大率，和暗角的亮度系数（未打六折）。"""
    hd = math.hypot(w, h) / 2
    d = np.sqrt(px * px + py * py)
    ru = d / hd * p.C * c
    g = (_geom(*p.dist, ru) if p.dist else np.ones_like(ru)) * c          # 输出 → 原图的放大率
    rd = ru / c * g                                                         # 原图上的半径（畸变坐标）
    zs = [g * _tca(*p.tca, rd, 0) if p.tca else g, g, g * _tca(*p.tca, rd, 2) if p.tca else g]
    gain = None
    if p.vig is not None:
        rv = d * g / hd * p.Cv
        r2 = rv * rv
        k1, k2, k3 = p.vig
        gain = 1 / np.maximum(1 + r2 * (k1 + r2 * (k2 + r2 * k3)), 1e-3)
    return zs, gain


def correct(x: np.ndarray, p: Profile) -> np.ndarray:
    """x：线性 RGB 浮点图（任意缩小倍数）。输出和 x 一样大。"""
    from .benshe import by_rows
    h, w = x.shape[:2]
    c = scale(p, w, h)
    out = np.empty((h, w, 3), np.float32)
    xs = np.arange(w, dtype=np.float32) - (w - 1) / 2
    planes = [np.ascontiguousarray(x[..., i]) for i in range(3)]

    def band(rows):
        ys = (np.arange(rows.start, rows.stop, dtype=np.float32) - (h - 1) / 2)[:, None]
        zs, gain = coords(p, xs, ys, w, h, c)
        if gain is not None:
            gain = np.clip(gain, 1, 16) ** np.float32(VIGNETTE)
        for i in range(3):
            z = np.broadcast_to(np.asarray(zs[i], np.float32), (len(ys), w))
            v = cv2.remap(planes[i], (xs * z + (w - 1) / 2).astype(np.float32), (ys * z + (h - 1) / 2).astype(np.float32),
                          cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_REPLICATE)
            np.maximum(v * gain if gain is not None else v, 0, out=out[rows, :, i])

    by_rows(band, h)
    return out
