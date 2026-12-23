"""AI 降噪（RAW）：Okeinla 1.0（darktable-ai 5.8.0 发布，NAFNet，GPL-3.0，训练数据 CC BY-SA 4.0）。

为什么是它：2026-12-22 和开发者用另一款商业软件的 AI 降噪做的 5 张参考图（ISO 3200–51200）比，
它最接近参考图——平坦处干净、灯光边缘利落、颜色不偏；同发布的 RawNIND 抹得太平、灯光周围有色边。

做法照 darktable 的 src/common/ai/restore_raw_bayer.c（读过它的说明后自己实现，没有复制代码）：
- 拜耳马赛克减黑电平、除以（白电平 - 黑电平），不乘白平衡（模型自带的配置 wb_norm = none），
  按 R、G1、G2、B 打包成半尺寸 4 通道；512 一块，相邻重叠 32，边缘镜像；
- 模型输出全尺寸 3 通道（同时去马赛克），亮度是任意增益：每块按输入的平均亮度对回来（match_gain）；
- 暗画面里有很亮的灯时，模型会在灯周围输出彩色方块（模型本身的问题）：和原图对不上的地方，把亮度封顶后重算，
  封顶盖住的亮处用原片（见 _run_tile）；已经过曝的像素也一律保留原片；
- 重叠处线性羽化拼接，再按每个位置自己的颜色取回一个通道，撤销归一化，写回一张干净的马赛克。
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

from .download import Cancelled  # noqa: F401（测试和任务里用 A.Cancelled）
from .jobs import Job

MODEL = "rawdenoise-okeinla"
URL = "https://github.com/darktable-org/darktable-ai/releases/download/release-5.8.0/rawdenoise-okeinla.dtmodel"
SHA256 = "57ff0cd566b0e4e9bd820c0772727388a9af85dcb4cc10c7597cf4600d3d23c8"
SIZE = 108762386
T, O = 512, 32                  # 模型输入（打包后的半尺寸像素）、相邻两块重叠
CAP = 0.25                      # 重算时送进模型的亮度上限（1 = 传感器饱和）：高于这个，暗处的亮灯就可能出方块
ALGO = 2                        # 降噪的算法改了就加一：旧的缓存不再用
CACHE_MAX = 3 << 30             # 降噪后的马赛克缓存最多占 3 GB，超了先删最久没用的
_DATA: Path | None = None
_RUN_LOCK = threading.Lock()    # 一次只算一张：模型和整张马赛克都占内存
_SESSIONS: dict = {}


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
    """下载模型到数据目录 models 里；边下边核对 SHA-256，对不上就删掉报错。"""
    from .download import fetch_file
    return fetch_file(URL, model_path(), SIZE, SHA256, progress, cancel, fetch)


def _session():
    p = model_path()
    if p not in _SESSIONS:
        import onnxruntime as ort
        with zipfile.ZipFile(p) as z:
            data = z.read(f"{MODEL}/model_bayer.onnx")
        prov = [x for x in ("DmlExecutionProvider", "CPUExecutionProvider") if x in ort.get_available_providers()]
        try:
            s = ort.InferenceSession(data, providers=prov)
        except Exception:
            if prov == ["CPUExecutionProvider"]:
                raise
            s = ort.InferenceSession(data, providers=["CPUExecutionProvider"])     # 显卡用不了就用 CPU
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


def _blocks(x, n=8):
    """每个 n×n 小块的平均。"""
    c, h, w = x.shape
    return x.reshape(c, h // n, n, w // n, n).mean((2, 4))


def _smooth(x, lo, hi):
    k = np.clip((x - lo) / (hi - lo), 0, 1)
    return k * k * (3 - 2 * k)


def _plain(u):
    """用原片的地方也去掉一点噪点（亮的灯上看得见）：开方以后噪点大小差不多一样，再做保边的平滑。"""
    import cv2
    s = np.sqrt(np.maximum(u, 0))
    out = []
    for c in s:
        h, w = (n // 8 * 8 for n in c.shape)
        cut = lambda x: x[:h, :w].reshape(h // 8, 8, w // 8, 8).transpose(0, 2, 1, 3).reshape(-1, 64)
        level = cut(c).mean(1)
        d = np.median(np.abs(cut(c - cv2.medianBlur(c, 3))), 1)[(level > 0.25) & (level < 0.85)]
        # 只看最平的那些小块：把灯丝、亮线这样的细节当成噪点，会被抹掉
        sd = 1.4826 * float(np.percentile(d, 25)) if d.size else 0.0
        out.append(cv2.bilateralFilter(c, 9, 4 * sd, 3) ** 2 if sd > 1e-4 else c * c)
    return np.stack(out)


def _infer(run, u):
    """跑一次模型，返回 (全尺寸 3 通道, 按拜耳位置取回的 4 通道)。输出的亮度是任意倍数，用小块亮度比的中位数对回来：
    按整块平均对的话，灯周围的方块会把整块的亮度带偏。"""
    o = np.asarray(run(u[None]), np.float32)[0]
    q = np.stack([o[0, 0::2, 0::2], o[1, 0::2, 1::2], o[1, 1::2, 0::2], o[2, 1::2, 1::2]])
    a, b = _blocks(u).mean(0), _blocks(q).mean(0)
    ok = np.abs(b) > 1e-9
    k = float(np.median(a[ok] / b[ok])) if ok.any() else 1.0
    return o * k, q * k


def _wrong(u, q):
    """模型输出和原图对不上的地方（每 8×8 一格）。降噪只该去掉噪点：小块的平均亮度不该变，差别也不该远大于噪点。"""
    import cv2
    d = u - q
    level, mean = np.maximum(_blocks(u), 0), np.abs(_blocks(d))
    rms = np.sqrt(_blocks(d * d))
    sd = np.median(rms, axis=(1, 2), keepdims=True)
    # 噪点最多随亮度的平方根变大
    sd = sd * np.sqrt(np.maximum(1, level / np.maximum(np.median(level, axis=(1, 2), keepdims=True), 1e-6)))
    # 灯的边缘本来就会差一点：按周围最亮的那格放宽，不然到处都要重算
    near = np.stack([cv2.dilate(c, np.ones((3, 3))) for c in level])
    return ((mean > sd + 0.12 * near + 0.002) | (rms > 4 * sd + 0.3 * near)).any(0)


def _run_tile(run, u):
    """一块：先正常降噪；有对不上的地方，那里换成封顶后重算的结果，封顶以上的和仍然不对的用原片。"""
    import cv2
    o, q = _infer(run, u)
    bad = _wrong(u, q) if u.max() > CAP else None
    if bad is not None and bad.any():
        h, w = o.shape[1:]
        # 往外多盖一圈再羽化，接缝看不出来
        spread = lambda m: cv2.GaussianBlur(cv2.resize(cv2.dilate(m.astype(np.float32), np.ones((5, 5))), (w, h),
                                                       interpolation=cv2.INTER_LINEAR), (0, 0), 8)
        k = np.clip(spread(bad) * 1.5, 0, 1)
        v = np.minimum(u, CAP)
        o2, q2 = _infer(run, v)
        plain = np.stack([cv2.resize(c, (w, h), interpolation=cv2.INTER_LINEAR) for c in (u[0], (u[1] + u[2]) / 2, u[3])])
        # 封过顶的像素颜色不对，旁边几个像素也会被模型带偏：连着一圈都用原片，细的亮线也盖得住
        top = cv2.GaussianBlur(cv2.dilate(_smooth(plain.max(0), CAP * 0.6, CAP * 0.9), np.ones((11, 11))), (0, 0), 2)
        keep = np.maximum(top, np.clip(spread(_wrong(v, q2)) * 1.5, 0, 1))
        o2 = o2 + keep * (plain - o2)
        return o + k * (o2 - o), k * keep
    return o, None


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
    scale = 1 / rng                                              # 每个 2x2 位置：归一化
    packed = np.stack([(sub[a::2, b::2] - bl[a, b]) * scale[a, b] for a, b in ((0, 0), (0, 1), (1, 0), (1, 1))])
    out = np.zeros((3, 2 * h2, 2 * w2), np.float32)
    wsum = np.zeros((2 * h2, 2 * w2), np.float32)
    keep = np.zeros((2 * h2, 2 * w2), np.float32)                # 哪些地方用原片
    step = T - 2 * O
    soft = None
    pad = np.pad(packed, ((0, 0), (O, O + T), (O, O + T)), mode="reflect")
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
            tile = np.ascontiguousarray(pad[:, y:y + T, x:x + T])
            o, orig = _run_tile(run, tile)
            oy, ox = 2 * (y - O), 2 * (x - O)
            y0, x0 = max(oy, 0), max(ox, 0)
            y1, x1 = min(oy + 2 * T, 2 * h2), min(ox + 2 * T, 2 * w2)
            if y1 > y0 and x1 > x0:
                sy, sx = slice(y0 - oy, y1 - oy), slice(x0 - ox, x1 - ox)
                out[:, y0:y1, x0:x1] += o[:, sy, sx] * wgt[sy, sx]
                wsum[y0:y1, x0:x1] += wgt[sy, sx]
                if orig is not None:
                    keep[y0:y1, x0:x1] += orig[sy, sx] * wgt[sy, sx]
            n += 1
            if progress:
                progress(n, total)
    out /= np.maximum(wsum, 1e-6)
    keep /= np.maximum(wsum, 1e-6)
    if keep.any():
        soft = _plain(packed)
    res = cfa.copy()
    view = res[ry:ry + 2 * h2, rx:rx + 2 * w2]
    for a in range(2):
        for b in range(2):
            v = out[chan[a, b], a::2, b::2] / scale[a, b] + bl[a, b]
            src = sub[a::2, b::2]
            # 快饱和的像素没有看得见的噪点；改低一点点，后面就认不出它是过曝，会偏色
            if soft is not None:
                v += keep[a::2, b::2] * (soft[2 * a + b] / scale[a, b] + bl[a, b] - v)
            v += _smooth(packed[2 * a + b], 0.85, 0.95) * (src - v)
            view[a::2, b::2] = np.clip(np.rint(v), 0, 65535).astype(np.uint16)
    return res


# ---------------------------------------------------------------- 缓存

def _cache_dir() -> Path:
    return _data() / "cache" / "aidenoise"


def _key(path) -> str:
    st = os.stat(path)
    return hashlib.sha1(f"{os.path.abspath(path)}|{st.st_mtime_ns}|{st.st_size}|{MODEL}|{ALGO}".encode()).hexdigest()


def cached(path) -> Path | None:
    try:
        p = _cache_dir() / (_key(path) + ".npy")
    except OSError:
        return None
    if not p.is_file():
        return None
    try:
        np.load(p, mmap_mode="r")
    except (ValueError, EOFError):             # 写坏了、只写了一半：重新算
        try:
            p.unlink()
        except OSError:
            pass
        return None
    except OSError:
        return None
    return p


def _trim():
    files = []
    for p in _cache_dir().glob("*.npy"):
        try:
            s = p.stat()
        except OSError:                    # 刚被「清理缓存」删掉
            continue
        files.append((s.st_mtime, s.st_size, p))
    total = sum(f[1] for f in files)
    for _, size, p in sorted(files):
        if total <= CACHE_MAX:
            break
        total -= size
        p.unlink(missing_ok=True)


def compute(path, progress=None, cancel=None, run=None) -> Path:
    """算好这张的降噪马赛克并存进缓存；已经有就直接返回。"""
    hit = cached(path)
    if hit:
        return hit
    from .imageio import open_raw, reading
    with _RUN_LOCK:
        hit = cached(path)
        if hit:
            return hit
        with open_raw(path) as r, reading(path):
            den = denoise_mosaic(r, run, progress, cancel)
        d = _cache_dir()
        d.mkdir(parents=True, exist_ok=True)
        dst = d / (_key(path) + ".npy")
        tmp = dst.with_suffix(".part.npy")
        try:
            np.save(tmp, den)
            os.replace(tmp, dst)
        except BaseException:                  # 磁盘满了：别把写了一半的留下占地方
            tmp.unlink(missing_ok=True)
            raise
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
    from .imageio import OriginalError, open_raw, reading
    try:
        with open_raw(path) as r, reading(path):
            return supported(r)
    except OriginalError:                  # 读不了和「这种相机不支持」是两回事
        raise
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
                with self.heavy():
                    self.state["stage"] = source("降噪中")
                    self.state["t0"] = time.time()
                    compute(self.path, self._tick, lambda: self.cancelled)
            self.state["stage"] = source("完成")
        except Cancelled:
            self.state["stage"] = source("已取消")
        except Exception as e:
            self.state["stage"] = source("出错")
            from .imageio import OriginalError
            self.state["error"] = str(e) if isinstance(e, OriginalError) else (t("模型没有下载成功，请检查网络后再试。") if self.kind == "download"
                                   else t("AI 降噪没有成功。")) + f"（{type(e).__name__}）"
            import logging
            logging.getLogger(__name__).exception("ai denoise %s failed", self.kind)
            from .feedback import note
            note(e, "ai " + self.kind)
