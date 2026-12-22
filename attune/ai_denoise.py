"""AI 降噪（RAW）：Okeinla 1.0（darktable-ai 5.8.0 发布，NAFNet，GPL-3.0，训练数据 CC BY-SA 4.0）。

为什么是它：2026-12-22 和开发者用 Photoshop AI 降噪做的 5 张标准答案（ISO 3200–51200）比，
它最接近 PS——平坦处干净、灯光边缘利落、颜色不偏；同发布的 RawNIND 抹得太平、灯光周围有色边。

做法照 darktable 的 src/common/ai/restore_raw_bayer.c（读过它的说明后自己实现，没有复制代码）：
- 拜耳马赛克减黑电平、除以（白电平 - 黑电平），乘日光白平衡（绿 = 1，由相机的 XYZ→相机矩阵算 D65），
  按 R、G1、G2、B 打包成半尺寸 4 通道；512 一块，相邻重叠 32，边缘镜像；
- 模型输出全尺寸 3 通道（同时去马赛克），亮度是任意增益：每块按输入的平均亮度对回来（match_gain）；
- 重叠处线性羽化拼接，再按每个位置自己的颜色取回一个通道，撤销白平衡和归一化，写回一张干净的马赛克。
  后面的显影（去马赛克、颜色、「本色」）完全不变。
- 强度 0–100% = 原马赛克和降噪马赛克按比例混合，所以每张只要算一次（结果存在缓存里），拖强度是实时的。

模型不随安装包：用户第一次用时点了才下载（约 104 MB），下载后核对 SHA-256。
"""
from __future__ import annotations

import hashlib
import os
import threading
import time
import zipfile
from pathlib import Path

import numpy as np

from .jobs import Job

MODEL = "rawdenoise-okeinla"
URL = "https://github.com/darktable-org/darktable-ai/releases/download/release-5.8.0/rawdenoise-okeinla.dtmodel"
SHA256 = "57ff0cd566b0e4e9bd820c0772727388a9af85dcb4cc10c7597cf4600d3d23c8"
SIZE = 108762386
T, O = 512, 32                  # 模型输入（打包后的半尺寸像素）、相邻两块重叠
D65 = np.array([0.95047, 1.0, 1.08883])
CACHE_MAX = 3 << 30             # 降噪后的马赛克缓存最多占 3 GB，超了先删最久没用的
_DATA: Path | None = None
_RUN_LOCK = threading.Lock()    # 一次只算一张：模型和整张马赛克都占内存
_SESSIONS: dict = {}


class Cancelled(Exception):
    pass


def use(data: Path) -> None:
    global _DATA
    _DATA = Path(data)


def _data() -> Path:
    if _DATA is None:
        from .config import default_data_dir
        return default_data_dir()
    return _DATA


def model_path() -> Path:
    return _data() / "models" / f"{MODEL}.dtmodel"


def ready() -> bool:
    p = model_path()
    return p.is_file() and p.stat().st_size == SIZE


def gpu() -> bool:
    try:
        import onnxruntime as ort
        return "DmlExecutionProvider" in ort.get_available_providers()
    except Exception:
        return False


def download(progress=None, cancel=None, fetch=None) -> Path:
    """下载模型到数据目录 models 里；边下边算 SHA-256，对不上就删掉报错。
    fetch(url) -> 可迭代的字节块，测试时可以换掉。"""
    dst = model_path()
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_suffix(".part")
    if fetch is None:
        def fetch(url):
            import urllib.request
            req = urllib.request.Request(url, headers={"User-Agent": "AttunePhoto"})
            with urllib.request.urlopen(req, timeout=60) as r:
                while True:
                    b = r.read(1 << 20)
                    if not b:
                        return
                    yield b
    h = hashlib.sha256()
    done = 0
    try:
        with open(part, "wb") as f:
            for b in fetch(URL):
                if cancel and cancel():
                    raise Cancelled()
                done += len(b)
                if done > SIZE * 1.1:
                    raise ValueError("download larger than expected")
                h.update(b)
                f.write(b)
                if progress:
                    progress(done, SIZE)
        if h.hexdigest() != SHA256:
            raise ValueError("model checksum mismatch")
        os.replace(part, dst)
    finally:
        if part.exists():
            part.unlink()
    return dst


def _session():
    p = model_path()
    if p not in _SESSIONS:
        import onnxruntime as ort
        with zipfile.ZipFile(p) as z:
            data = z.read(f"{MODEL}/model_bayer.onnx")
        prov = [x for x in ("DmlExecutionProvider", "CPUExecutionProvider") if x in ort.get_available_providers()]
        s = ort.InferenceSession(data, providers=prov)
        name = s.get_inputs()[0].name
        _SESSIONS.clear()
        _SESSIONS[p] = lambda t: s.run(None, {name: t})[0]
    return _SESSIONS[p]


# ---------------------------------------------------------------- 马赛克

def _layout(raw):
    """拜耳排列：返回 (R 在哪一行哪一列, 2x2 里每格是哪种颜色 0/1/2)；不是 2x2 拜耳（富士 X-Trans 等）返回 None。"""
    pat = np.asarray(raw.raw_pattern)
    desc = raw.color_desc.decode(errors="ignore")
    if pat.shape != (2, 2) or raw.num_colors != 3:
        return None
    try:
        cols = np.array([[{"R": 0, "G": 1, "B": 2}[desc[pat[y, x]]] for x in range(2)] for y in range(2)])
    except (KeyError, IndexError):
        return None
    if sorted(cols.ravel().tolist()) != [0, 1, 1, 2]:
        return None
    ry, rx = map(int, np.argwhere(cols == 0)[0])
    return (ry, rx), cols


def supported(raw) -> bool:
    return _layout(raw) is not None


def daylight_wb(raw) -> np.ndarray:
    M = np.asarray(raw.rgb_xyz_matrix, np.float64)[:3]
    resp = M @ D65
    if not np.all(resp > 1e-6):
        cw = np.asarray(raw.camera_whitebalance[:3], np.float64)
        return cw / cw[1] if np.all(cw > 0) else np.ones(3)
    return np.array([resp[1] / resp[0], 1.0, resp[1] / resp[2]])


def denoise_mosaic(raw, run=None, progress=None, cancel=None) -> np.ndarray:
    """整张马赛克降噪，返回和 raw_image_visible 一样大的 uint16（100% 强度）。"""
    lay = _layout(raw)
    if lay is None:
        raise ValueError("not a bayer sensor")
    (ry, rx), cols = lay
    run = run or _session()
    cfa = raw.raw_image_visible
    H, W = cfa.shape
    h2, w2 = (H - ry) // 2, (W - rx) // 2
    sub = cfa[ry:ry + 2 * h2, rx:rx + 2 * w2].astype(np.float32)
    pat = np.asarray(raw.raw_pattern)
    black = np.asarray(raw.black_level_per_channel, np.float32)
    bl = np.array([[black[pat[(ry + a) % 2, (rx + b) % 2]] for b in range(2)] for a in range(2)], np.float32)
    chan = np.array([[cols[(ry + a) % 2, (rx + b) % 2] for b in range(2)] for a in range(2)])
    rng = np.maximum(np.float32(raw.white_level) - bl, 1.0)
    wb = daylight_wb(raw).astype(np.float32)
    scale = wb[chan] / rng                                       # 每个 2x2 位置：归一化再乘白平衡
    packed = np.stack([(sub[a::2, b::2] - bl[a, b]) * scale[a, b] for a, b in ((0, 0), (0, 1), (1, 0), (1, 1))])
    out = np.zeros((3, 2 * h2, 2 * w2), np.float32)
    wsum = np.zeros((2 * h2, 2 * w2), np.float32)
    step = T - 2 * O
    pad = np.pad(packed, ((0, 0), (O, O + T), (O, O + T)), mode="reflect")
    del packed
    ramp = np.ones(2 * T, np.float32)
    r = np.linspace(0, 1, 4 * O + 2, dtype=np.float32)[1:-1]
    ramp[:4 * O], ramp[-4 * O:] = r, r[::-1]
    wgt = np.outer(ramp, ramp)
    ys, xs = list(range(0, h2, step)), list(range(0, w2, step))
    n, total = 0, len(ys) * len(xs)
    for y in ys:
        for x in xs:
            if cancel and cancel():
                raise Cancelled()
            tile = np.ascontiguousarray(pad[None, :, y:y + T, x:x + T])
            o = np.asarray(run(tile), np.float32)[0]
            t = tile[0]
            in_mean = (t[0].mean() + (t[1].mean() + t[2].mean()) / 2 + t[3].mean()) / 3
            om = float(o.mean())
            if abs(om) > 1e-6 * abs(in_mean) and om != 0:
                o *= in_mean / om
            oy, ox = 2 * (y - O), 2 * (x - O)
            y0, x0 = max(oy, 0), max(ox, 0)
            y1, x1 = min(oy + 2 * T, 2 * h2), min(ox + 2 * T, 2 * w2)
            if y1 > y0 and x1 > x0:
                sy, sx = slice(y0 - oy, y1 - oy), slice(x0 - ox, x1 - ox)
                out[:, y0:y1, x0:x1] += o[:, sy, sx] * wgt[sy, sx]
                wsum[y0:y1, x0:x1] += wgt[sy, sx]
            n += 1
            if progress:
                progress(n, total)
    out /= np.maximum(wsum, 1e-6)
    res = cfa.copy()
    view = res[ry:ry + 2 * h2, rx:rx + 2 * w2]
    for a in range(2):
        for b in range(2):
            v = out[chan[a, b], a::2, b::2] / scale[a, b] + bl[a, b]
            view[a::2, b::2] = np.clip(np.rint(v), 0, 65535).astype(np.uint16)
    return res


# ---------------------------------------------------------------- 缓存

def _cache_dir() -> Path:
    return _data() / "cache" / "aidenoise"


def _key(path) -> str:
    st = os.stat(path)
    return hashlib.sha1(f"{os.path.abspath(path)}|{st.st_mtime_ns}|{st.st_size}|{MODEL}".encode()).hexdigest()


def cached(path) -> Path | None:
    try:
        p = _cache_dir() / (_key(path) + ".npy")
    except OSError:
        return None
    return p if p.is_file() else None


def _trim():
    files = sorted(_cache_dir().glob("*.npy"), key=lambda p: p.stat().st_mtime)
    total = sum(p.stat().st_size for p in files)
    while files and total > CACHE_MAX:
        p = files.pop(0)
        total -= p.stat().st_size
        p.unlink(missing_ok=True)


def compute(path, progress=None, cancel=None, run=None) -> Path:
    """算好这张的降噪马赛克并存进缓存；已经有就直接返回。"""
    hit = cached(path)
    if hit:
        return hit
    import rawpy
    with _RUN_LOCK:
        hit = cached(path)
        if hit:
            return hit
        with rawpy.imread(str(path)) as r:
            den = denoise_mosaic(r, run, progress, cancel)
        d = _cache_dir()
        d.mkdir(parents=True, exist_ok=True)
        dst = d / (_key(path) + ".npy")
        tmp = dst.with_suffix(".part.npy")
        np.save(tmp, den)
        os.replace(tmp, dst)
        _trim()
        return dst


def apply(raw, path, strength: float, compute_missing: bool = False) -> bool:
    """把 raw 的马赛克换成「原图和降噪结果按 strength 混合」。没算过又不让算、不支持的相机返回 False，不改。"""
    if strength <= 0 or not supported(raw) or not ready():
        return False
    p = cached(path)
    if p is None:
        if not compute_missing:
            return False
        p = compute(path)
    try:
        den = np.load(p, mmap_mode="r")
    except (OSError, ValueError):
        return False
    cfa = raw.raw_image_visible
    if den.shape != cfa.shape:
        return False
    os.utime(p)                                          # 记下最近用过，缓存满了先删别的
    k = float(min(1.0, strength))
    if k >= 0.999:
        cfa[...] = den
    else:
        base = cfa.astype(np.float32)
        cfa[...] = np.clip(np.rint(base + k * (den.astype(np.float32) - base)), 0, 65535).astype(np.uint16)
    return True


def supported_path(path) -> bool:
    try:
        import rawpy
        with rawpy.imread(str(path)) as r:
            return supported(r)
    except Exception:
        return False


# ---------------------------------------------------------------- 后台任务：下载模型、算一张

class AiJob(Job):
    """kind = "download"（下载模型）或 "run"（算一张照片）。state 和其他后台任务一样，界面按它画进度。"""

    def __init__(self, app, kind, path=None):
        from .i18n import source
        self.app, self.kind, self.path, self.cancelled = app, kind, path, False
        self.state = dict(stage=source("排队中"), done=0, total=1, eta=None, kind=kind, error=None,
                          started=time.time())
        super().__init__()

    def cancel(self):
        self.cancelled = True

    def _tick(self, done, total):
        st = self.state
        el = time.time() - st.setdefault("t0", time.time())
        st.update(done=done, total=total, eta=round(el / done * (total - done), 1) if done and el > 0.5 else None)

    def _run(self):
        from .i18n import source, t
        try:
            if self.kind == "download":
                self.state["stage"] = source("下载中")
                download(self._tick, lambda: self.cancelled)
            else:
                from .jobs import HEAVY
                with HEAVY:
                    self.state["stage"] = source("降噪中")
                    self.state["t0"] = time.time()
                    compute(self.path, self._tick, lambda: self.cancelled)
            self.state["stage"] = source("完成")
        except Cancelled:
            self.state["stage"] = source("已取消")
        except Exception as e:
            self.state["stage"] = source("出错")
            self.state["error"] = (t("模型没有下载成功，请检查网络后再试。") if self.kind == "download"
                                   else t("AI 降噪没有成功。")) + f"（{type(e).__name__}）"
            import logging
            logging.getLogger(__name__).exception("ai denoise %s failed", self.kind)
            from .feedback import note
            note(e, "ai " + self.kind)
