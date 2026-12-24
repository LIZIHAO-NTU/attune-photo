"""「本色」：还原拍摄时看到的明暗和颜色，只修正过曝、欠曝，不额外加风格。

相机 RAW 的「本色」在 truecolor 里：颜色对齐相机直出，再按需要调光影。
这个文件管解码，以及 truecolor 之前的算法（analyze + render）——以前就调过、导出过的照片，
自己合成的全景 / HDR，和「自动」建议里的 JPG 还用它。

处理都在场景线性的浮点空间里进行，RAW 和 JPEG 走同一套算子：
  解码 → 线性 RGB → 白平衡微调 → 曝光 → 局部影调压缩（救高光、提阴影）→ 胶片式影调曲线 → 饱和度 → sRGB

自动分析给出一组「中性」参数；用户偏好只作为在中性参数上的小幅偏移（bias）叠加，
所以不会把用户锁死在某种风格里。RAW 的可调范围比 JPEG 大。
"""
from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from . import camcolor
from .imageio import RAW_EXT, check_original, iso_of, load_preview, open_raw, reading
from .lens import correct
from .lens import read as read_lens

MID = 0.18


# ---------------------------------------------------------------- 色彩空间

def srgb_to_linear(x):
    x = np.clip(x, 0, 1)
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4).astype(np.float32)


def linear_to_srgb(x):
    x = np.clip(x, 0, 1)
    return np.where(x <= 0.0031308, x * 12.92, 1.055 * np.power(x, 1 / 2.4) - 0.055).astype(np.float32)


_POOL = ThreadPoolExecutor(max(2, min(8, (os.cpu_count() or 4) - 2)), "render")


def by_rows(f, h: int, step: int = 256):
    """把整张图切成横条同时算。f 收到行的切片，自己把结果写进事先分配好的数组。"""
    rows = [slice(i, min(h, i + step)) for i in range(0, h, step)]
    if len(rows) < 4:
        for r in rows:
            f(r)
    else:
        list(_POOL.map(f, rows))


def luminance(rgb):
    return (rgb @ np.array([0.2126, 0.7152, 0.0722], np.float32)).astype(np.float32)


def _camera_frame(z) -> tuple[float, float, int, int]:
    """相机直出的画面占传感器的比例（宽、高），和它的中心偏了多少像素（右、下）。
    直出比传感器略小一圈；差得多说明是机内裁切，不管它。"""
    cw, ch = getattr(z, "crop_width", 0), getattr(z, "crop_height", 0)
    if not cw or not ch:
        return 1.0, 1.0, 0, 0
    w, h = cw / z.width, ch / z.height
    if not (0.97 < w <= 1 and 0.97 < h <= 1):
        return 1.0, 1.0, 0, 0
    dx, dy = z.crop_left_margin + cw / 2 - z.width / 2, z.crop_top_margin + ch / 2 - z.height / 2
    if abs(dx) <= 2 and abs(dy) <= 2:
        return w, h, 0, 0
    dx, dy = round(dx - z.left_margin), round(dy - z.top_margin)          # 富士等：边距从整块传感器的边上算起
    if abs(dx) > z.width * (1 - w) / 2 + 2 or abs(dy) > z.height * (1 - h) / 2 + 2:
        return 1.0, 1.0, 0, 0
    # 先裁成以直出为中心，比例跟着换算
    return min(1.0, cw / (z.width - 2 * abs(dx))), min(1.0, ch / (z.height - 2 * abs(dy))), dx, dy


def _recenter(x: np.ndarray, dx: int, dy: int, flip: int, half: bool) -> np.ndarray:
    """裁掉一边，让画面中心就是相机直出的中心（也是镜头的中心）。dx、dy 是传感器方向上的，x 已经按 flip 转正。"""
    dx, dy = {3: (-dx, -dy), 5: (dy, -dx), 6: (-dy, dx)}.get(flip, (dx, dy))
    k = 2 if half else 1
    dx, dy = round(dx / k), round(dy / k)
    h, w = x.shape[:2]
    return np.ascontiguousarray(x[max(0, 2 * dy):h + min(0, 2 * dy), max(0, 2 * dx):w + min(0, 2 * dx)])


def decode_linear(path: str | Path, size: int = 1600, ai: float = 0.0, ai_compute: bool = False,
                  sharp: bool = False, info: dict | None = None) -> tuple[np.ndarray, bool]:
    """返回 (线性 sRGB 浮点图, 是否 RAW)。

    RAW 的线性数据本身没有「曝光意图」，这里用相机内嵌预览（相机自己的测光与渲染）
    的中间调亮度做锚点，把 RAW 调到和相机看到的一样亮，再交给自动分析做小幅修正。

    ai：AI 降噪强度 0..1。算过的照片在显影前把马赛克换成降噪后的（见 ai_denoise）；
    没算过的照片只有 ai_compute（导出）时才现算，预览不会卡住。
    sharp：完整解码时还原拍摄的轻微模糊（见 capture）。合成全景、HDR 用的底片不做，免得叠加。
    info：给一个空字典，相机 RAW 会填上 white（亮度乘了多少）和 ref（相机直出的小图，读不出就没有）。
    """
    p = Path(path)
    check_original(p)
    if p.suffix.lower() in RAW_EXT:
        import rawpy
        with open_raw(p) as r, reading(p):
            fw, fh, dx, dy = _camera_frame(r.sizes)   # 显影以后 sizes 会变，先记下来
            flip = r.sizes.flip
            r_width, r_height = r.sizes.width, r.sizes.height
            # 预览用半尺寸解码（快 4 倍）；导出大图时要的尺寸超过半尺寸，才完整解码
            half = size * 2 <= max(r.sizes.width, r.sizes.height) * 1.02
            if ai > 0:
                from . import ai_denoise
                try:
                    ai_denoise.apply(r, p, ai, ai_compute)
                except Exception:
                    import logging
                    logging.getLogger(__name__).exception("ai denoise skipped")
            # 富士 X-Trans 是 6×6 排列，半尺寸解码会在树叶、发丝边上留下彩色的点：预览改成快速的完整解码再缩一半
            fine = half and np.shape(r.raw_pattern) == (6, 6)
            no_colour = camcolor.missing(r)
            rgb = r.postprocess(use_camera_wb=True, no_auto_bright=True, output_bps=16, gamma=(1, 1),
                                half_size=half and not fine, highlight_mode=rawpy.HighlightMode.Blend,
                                demosaic_algorithm=rawpy.DemosaicAlgorithm.LINEAR if fine else None,
                                output_color=rawpy.ColorSpace.sRGB)
        if fine:
            rgb = cv2.resize(rgb, (rgb.shape[1] // 2, rgb.shape[0] // 2), interpolation=cv2.INTER_AREA)
        x = rgb.astype(np.float32) / 65535
        del rgb
        cam = camcolor.matrix_for(p) if no_colour else None
        if cam is not None:
            x = np.clip(x @ cam.T, 0, 1)
        if dx or dy:
            x = _recenter(x, dx, dy, flip, half)
        lens = read_lens(p)
        h, w = x.shape[:2]
        if (h > w) != (r_height > r_width):
            fw, fh = fh, fw
        w, h = round(w * fw), round(h * fh)
        if lens is not None:
            x = correct(x, lens, (w, h))
        else:
            from . import lensdb          # 别的品牌、转接镜头：下载过 Lensfun 镜头库、又认得出这支镜头才校正
            prof = lensdb.profile(p)
            if prof is not None:
                x = lensdb.correct(x, prof)
        if lens is None and (h, w) != x.shape[:2]:
            y0, x0 = (x.shape[0] - h) // 2, (x.shape[1] - w) // 2
            x = np.ascontiguousarray(x[y0:y0 + h, x0:x0 + w])
        from .capture import defringe, restore
        x = defringe(x, half)
        h, w = x.shape[:2]
        s = size / max(h, w)
        sharp = sharp and not half
        if s < 1 and not sharp:
            x = cv2.resize(x, (round(w * s), round(h * s)), interpolation=cv2.INTER_AREA)
        from . import orient
        white = 1.0
        x = np.ascontiguousarray(orient.apply_array(x, p))      # 预览已经按用户补转的方向转好，要先转成一样再逐点比亮度
        try:
            cam = np.asarray(load_preview(p, 512), np.float32) / 255
            ref = srgb_to_linear(cam)
            if info is not None:
                info["ref"] = cam
            yr, yx = luminance(ref), luminance(cv2.resize(x, ref.shape[1::-1], interpolation=cv2.INTER_AREA))
            white = _camera_gain(yr, yx)
            x = x * np.float32(white)
        except Exception:
            pass
        if info is not None:
            info["white"] = white
        if sharp:
            x = restore(x, white, iso_of(p), ai)
            if s < 1:                      # 先还原再缩小
                h, w = x.shape[:2]
                x = cv2.resize(x, (round(w * s), round(h * s)), interpolation=cv2.INTER_AREA)
        return x, True
    if p.suffix.lower() in (".tif", ".tiff"):
        # 16 位 TIFF（例如合成的全景）按 16 位读，Pillow 会把它压成 8 位，调色时容易断层
        # 不用 cv2.imread：Windows 上它打不开带中文的路径（中文用户名、中文文件名），会悄悄退回 8 位
        a = cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_UNCHANGED)
        gray = a is not None and a.dtype == np.uint16 and a.ndim == 2          # 黑白的
        if gray or a is not None and a.dtype == np.uint16 and a.ndim == 3 and a.shape[2] >= 3:
            x = cv2.cvtColor(a if gray else a[..., :3], cv2.COLOR_GRAY2RGB if gray else cv2.COLOR_BGR2RGB).astype(np.float32) / 65535
            s = size / max(x.shape[:2])
            if s < 1:
                x = cv2.resize(x, (round(x.shape[1] * s), round(x.shape[0] * s)), interpolation=cv2.INTER_AREA)
            from . import orient
            # 我们自己合成的全景 / HDR 存的是没套曲线的「场景亮度」，要像 RAW 一样完整显影；
            # 别处导出的 16 位 TIFF 已经调过色，只叠加调整
            merged, lin = is_merged(p), None
            if not merged and not gray:
                from . import icc
                with Image.open(p) as im:
                    lin = icc.to_linear(x, im.info.get("icc_profile"))
            return orient.apply_array(srgb_to_linear(x) if lin is None else lin, p), merged
    im = load_preview(p, size)                 # 已经按用户补转的方向转好
    return srgb_to_linear(np.asarray(im, np.float32) / 255), False


def _camera_gain(yr: np.ndarray, yx: np.ndarray) -> float:
    """RAW 要乘多少才和相机直出一样亮。yr：直出的亮度；yx：RAW 的亮度，同样大小。
    相机的 JPEG 有影调曲线，只在中间调比较，取中位数比值。
    满画面漆黑、只有一小块亮的（月亮、星空、远处的灯火），中间调的像素很少，也要照样对齐，不然整张会暗一档半。"""
    for low in (0.02, 0.005):
        m = (yr > low) & (yr < 0.6) & (yx > 1e-4)
        if m.sum() > 60:
            return float(np.clip(np.median(yr[m] / yx[m]), 0.25, 16))
    return 1.0


# ---------------------------------------------------------------- 参数

@dataclass
class Params:
    ev: float = 0.0          # 曝光（档）
    temp: float = 0.0        # 冷暖：>0 更暖（约等于 R/B 增益的 log2 差）
    tint: float = 0.0        # 绿-品：>0 更品红
    compress: float = 0.0    # 局部影调压缩 0..1（救高光、提阴影）
    contrast: float = 1.0    # 影调曲线斜率，1 = 中性
    sat: float = 1.0         # 饱和度倍数
    pref: float = 0.0        # ev 里有多少来自用户偏好：高光处要减弱
    legacy: bool = False     # 用以前的高光处理（那时已经调好的照片，颜色不能变）
    clip: bool = False       # 超出屏幕的颜色照以前那样直接截掉（同上，0.2.2 及以前调好的照片）

    def __add__(self, b: "Bias") -> "Params":
        return Params(self.ev + b.ev, self.temp + b.temp, self.tint + b.tint,
                      float(np.clip(self.compress + b.compress, 0, 1)) if b.compress else self.compress, self.contrast * b.contrast, self.sat * b.sat,
                      self.pref + b.ev, self.legacy, self.clip)


@dataclass
class Bias:
    """用户偏好：叠加在自动参数上的小偏移。全零 = 纯「本色」。"""
    ev: float = 0.0
    temp: float = 0.0
    tint: float = 0.0
    compress: float = 0.0
    contrast: float = 1.0
    sat: float = 1.0

    def clamp(self, raw: bool) -> "Bias":
        k = 1.0 if raw else 0.6          # JPEG 模式收窄范围
        return Bias(float(np.clip(self.ev, -1.0 * k, 1.0 * k)), float(np.clip(self.temp, -.3 * k, .3 * k)),
                    float(np.clip(self.tint, -.15 * k, .15 * k)), float(np.clip(self.compress, -.3, .3)),
                    float(np.clip(self.contrast, 1 - .25 * k, 1 + .25 * k)), float(np.clip(self.sat, 1 - .3 * k, 1 + .3 * k)))


# ---------------------------------------------------------------- 自动分析

def analyze(x: np.ndarray, raw: bool) -> Params:
    """为一张照片算出「中性还原」所需的参数。大图先缩小再看，预览和导出得到同样的参数。"""
    s = 1400 / max(x.shape[:2])
    if s < 1:
        x = cv2.resize(x, (round(x.shape[1] * s), round(x.shape[0] * s)), interpolation=cv2.INTER_AREA)
    Y = luminance(x)
    valid = Y < 0.98
    ly = np.log2(np.maximum(Y[valid] if valid.any() else Y, 1e-5))
    # 曝光：输入已经对齐到相机的测光结果，这里只做小幅修正。
    # 夜景、暗调（大面积很暗）不提亮，保留「夜」的感觉；明显欠曝 / 过曝才往中灰靠。
    key = float(np.mean(np.clip(ly, -12, 2)))
    dark_frac = float((Y < 0.01).mean())
    night = dark_frac > 0.35 or key < np.log2(MID) - 3.5
    ev = 0.0 if night else 0.35 * (np.log2(MID) - key)
    lim = 1.0 if raw else 0.6
    ev = float(np.clip(ev, -lim, lim))
    # 白平衡：只校正明显的偏色（灰边算法），并且只校正一半，日落的暖色不会被洗掉
    g = cv2.GaussianBlur(x, (0, 0), 1.0)
    gx = np.abs(cv2.Sobel(g, cv2.CV_32F, 1, 0)) + np.abs(cv2.Sobel(g, cv2.CV_32F, 0, 1))
    m = (Y > 0.01) & (Y < 0.9)
    e = gx[m].mean(0) if m.any() else np.ones(3)
    e = e / max(e[1], 1e-6)
    strength = 0.0 if night else 0.35     # 夜景的灯光颜色就是现场的颜色，不校正
    temp = -strength * float(np.log2(max(e[0], 1e-3) / max(e[2], 1e-3)))
    tint = strength * float(np.log2(max(e[1], 1e-3) / max(np.sqrt(e[0] * e[2]), 1e-3)))
    temp = float(np.clip(temp, -0.15, 0.15))
    tint = float(np.clip(tint, -0.06, 0.06))
    # 局部压缩：只在亮度跨度超过屏幕能显示的范围时才压；夜景只救高光，不提阴影
    lo, hi = np.percentile(np.log2(np.maximum(Y * 2 ** ev, 1e-5)), [1, 99.5])
    span = hi - lo
    compress = float(np.clip((span - 8.0) / 6.0, 0, 0.6))
    if night:
        compress = -compress              # 负值 = 只压高光
    contrast = float(np.clip(1.0 + (6.0 - span) * 0.02, 0.97, 1.08))
    # RAW 的色彩矩阵输出偏「平」，看起来比现场淡。在开发者的 160 对样本上，
    # 相机直出的平均彩度是 RAW 中性输出的 1.156 倍，所以 RAW 默认补到接近现场观感。
    sat = 1.15 if raw else 1.0
    return Params(ev=ev, temp=temp, tint=tint, compress=compress, contrast=contrast, sat=sat)


# ---------------------------------------------------------------- 渲染

def _tone(l, k):
    """胶片式特性曲线（对数域 logistic）：中灰保持中灰，高光柔和地滚降到白。"""
    l0 = float(np.log(1 / MID - 1) / k)               # 换成普通数字：NumPy 的双精度标量会让整张图按双精度算，慢二十倍
    return 1 / (1 + np.exp((l - l0) * float(-k * np.log(2) * 1.4427)))


# 高光：以前本该纯白的地方只到 220（满 255），学到的偏好又把整张一起压暗，天空和白衣服会发灰。
# 数值在 69 张白天、26 张夜景 RAW 上和相机直出比出来的：亮部基本持平，死白的面积仍比直出少。
HILIGHT = 0.5            # 中灰以上逐渐往白推，中灰以下不动
PREF_FLOOR = 0.4         # 偏好的曝光在最亮处只剩四成
NIGHT_COMPRESS = 0.5     # 夜景压高光的力度


# 灯牌、霓虹灯：整体不算亮，但红、蓝、紫单独一个通道已经超出屏幕，直接截掉会糊成一块纯色，颜色也会跑偏。
# 改成慢慢收住：四成按通道收（保持鲜艳），四分之一整体压暗，其余变浅。白的地方（三个通道一样亮）不受影响。
GLOW_FROM = 0.8


def _glow(o):
    """o：线性 RGB，原地改。只动最亮的通道超过 GLOW_FROM 的像素。"""
    at = o.max(-1) > GLOW_FROM
    if not at.any():
        return
    v = o[at]
    m, g = v.max(-1), np.clip(luminance(v), 0, 1)
    k = np.minimum(np.maximum(GLOW_FROM, g), 0.999)
    hit = m > k
    v, m, g, k = v[hit], m[hit][:, None], g[hit][:, None], k[hit][:, None]

    def soft(a):
        return np.where(a > k, k + (1 - k) * (1 - np.exp(-np.maximum(a - k, 0) / (1 - k))), a)

    f = soft(m)
    pale = g + (v - g) * np.clip((f - g) / np.maximum(m - g, 1e-6), 0, 1)
    at[at] = hit
    o[at] = 0.4 * soft(v) + 0.25 * v * (f / m) + 0.35 * pale


def render(x: np.ndarray, p: Params, raw: bool = True) -> np.ndarray:
    """线性 RGB -> sRGB [0,1]。

    RAW：完整套用影调曲线。JPEG：相机已经套过一次曲线，这里只叠加「调整量」，
    参数全为中性时输出和原 JPEG 一致。
    """
    h, w = x.shape[:2]
    wb = np.array([2 ** (p.temp / 2 - p.tint / 3), 2 ** (p.tint * 2 / 3), 2 ** (-p.temp / 2 - p.tint / 3)], np.float32)
    gain = np.float32(2 ** p.ev) * wb
    Y, L = np.empty((h, w), np.float32), np.empty((h, w), np.float32)
    new = raw and not p.legacy

    def first(r):
        Y[r] = np.maximum(luminance(x[r] * gain), 1e-6)
        L[r] = np.log2(Y[r] / MID)
        if new and p.pref:
            m = L[r] - p.pref
            s = np.clip(m / 3.0, 0, 1)
            L[r] = m + p.pref * (1 - (1 - PREF_FLOOR) * s * s * (3 - 2 * s))

    by_rows(first, h)
    base = None
    if p.compress != 0:
        # 低分辨率上做保边平滑得到「底层亮度」，只压缩底层，细节保留。
        # 高光压缩用全力，阴影提亮只用一半（阴影提多了画面会发灰）；compress<0 时只压高光。
        s = 512 / max(h, w)
        small = cv2.resize(L, (max(1, round(w * s)), max(1, round(h * s))), interpolation=cv2.INTER_AREA)
        base = cv2.bilateralFilter(small, 9, 1.5, 8)
        base = cv2.resize(base, (w, h), interpolation=cv2.INTER_LINEAR)
    c = abs(p.compress) * (NIGHT_COMPRESS if new and p.compress < 0 else 1)
    lift = 0.0 if p.compress < 0 else 0.5 * c
    Yd = np.empty((h, w), np.float32)

    def second(r):
        l = L[r]
        if base is not None:
            g = base[r]
            l = l - np.where(g > 1.0, (g - 1.0) * c, 0) - np.where(g < -2.0, (g + 2.0) * lift, 0)
        if new:
            u = np.maximum(l, 0)
            l = l + HILIGHT * u * u / (u + 1)
        if raw:
            Yd[r] = _tone(l, 1.0 * p.contrast)
        else:
            y0 = np.maximum(luminance(x[r]), 1e-6)
            Yd[r] = np.clip(y0 * _tone(l, p.contrast) / _tone(np.log2(y0 / MID), 1.0), 0, 1)

    by_rows(second, h)
    if raw:
        # 黑点：最暗的 0.2% 像素压到接近纯黑，去掉曲线带来的发灰
        k = max(1, max(h, w) // 2000)
        b = float(np.percentile(Yd[::k, ::k], 0.2)) * 0.9
    out = np.empty((h, w, 3), np.float32)

    def third(r):
        yd = Yd[r]
        if raw:
            yd = np.clip((yd - b) / (1 - b), 0, 1)
        o = x[r] * gain * (yd / Y[r])[..., None]
        # 高光接近白时向白色收拢，避免高光溢色
        t = np.clip((yd - 0.8) / 0.2, 0, 1)[..., None]
        o = o * (1 - t) + yd[..., None] * t
        if p.sat != 1:
            g = luminance(o)[..., None]
            o = g + (o - g) * p.sat
        if new and not p.clip:
            _glow(o)
        out[r] = linear_to_srgb(o)

    by_rows(third, h)
    return out


def prepare(path, size: int, lively: bool = True, **kw):
    """返回 (线性图, 是否按 RAW 显影, look)。look 是这张照片的「本色」；不是相机 RAW 时是 None，用 analyze + render。"""
    info = {}
    x, raw = decode_linear(path, size, info=info, **kw)
    if not info:
        return x, raw, None
    from .imageio import light_of
    from .truecolor import Look
    return x, raw, Look(x, info.get("ref"), info["white"], light_of(path), lively)


def show(x, raw, look, bias: Bias | None = None, old: bool = False, legacy: bool = False, clip: bool = False):
    """显影。old：用 0.3.1 以前的算法。返回 (sRGB 浮点图, 参数)。"""
    if look is not None and not old:
        return look.render(x, bias=bias.clamp(raw) if bias else None), Params(ev=look.ev)
    p = analyze(x, raw)
    p.legacy, p.clip = legacy, clip
    if bias is not None:
        p = p + bias.clamp(raw)
    return render(x, p, raw), p


def develop_float(path, bias: Bias | None = None, size: int = 1600, legacy: bool = False, clip: bool = False,
                  auto: dict | None = None, jpg_auto: bool = False, old: bool = False, lively: bool = True, **kw) -> tuple[np.ndarray, Params, bool]:
    """保留「本色」的浮点 sRGB 结果，供高位深导出继续调整。kw 交给 decode_linear（AI 降噪）。
    auto：给一个空字典，就把「本色」调了多少换算成滑块的数值填进去。
    JPG、HEIC 这类已经由相机或作者调过一次颜色，默认保持原样；jpg_auto：照样自动调（以前就调好的照片）。
    old：用 0.3.1 以前的「本色」（那时已经调过、导出过的照片，颜色不能变）。lively=False：0.3.3 以前的，不提亮灰蒙蒙的照片。"""
    if old:
        x, raw = decode_linear(path, size, sharp=True, **kw)
        look = None
    else:
        x, raw, look = prepare(path, size, lively, sharp=True, **kw)
    if not raw and not jpg_auto:
        return linear_to_srgb(x), Params(), raw
    out, p = show(x, raw, look, bias, old, legacy, clip)
    if auto is not None:
        from .autolook import auto_ops, solve, used
        if look is None:
            auto.update(auto_ops(x, out, p, raw))
        else:
            k = max(1, round(max(x.shape[:2]) / 500))
            auto.update(solve(look.render(np.ascontiguousarray(x[::k, ::k]), light=False), out[::k, ::k], used(look, bias)))
    return out, p, raw


def develop(path, bias: Bias | None = None, size: int = 1600, **kw) -> tuple[Image.Image, Params, bool]:
    out, p, raw = develop_float(path, bias, size, **kw)
    return Image.fromarray(np.rint(out * 255).astype(np.uint8)), p, raw


# ---------------------------------------------------------------- 从成片学习「本色」偏好

def lab_stats(im: Image.Image) -> dict:
    a = np.asarray(im.convert("RGB").resize((256, 256 * im.height // max(im.width, 1) or 1)), np.uint8)
    lab = cv2.cvtColor(a, cv2.COLOR_RGB2LAB).astype(np.float32)
    L, A, B = lab[..., 0] * 100 / 255, lab[..., 1] - 128, lab[..., 2] - 128
    C = np.hypot(A, B)
    return dict(L50=float(np.median(L)), L5=float(np.percentile(L, 5)), L95=float(np.percentile(L, 95)),
                a=float(A.mean()), b=float(B.mean()), C=float(C.mean()), Lstd=float(L.std()))


def implied_bias(benshe: dict, final: dict) -> Bias:
    """把「本色结果」和「用户成片」之间的统计差，换算成一组近似的偏好偏移。"""
    ev = (final["L50"] - benshe["L50"]) / 14.0          # 中间调 L* 约 14 = 1 档
    temp = (final["b"] - benshe["b"]) / 40.0 - (final["a"] - benshe["a"]) / 120.0
    tint = (final["a"] - benshe["a"]) / 60.0
    contrast = (final["Lstd"] + 1) / (benshe["Lstd"] + 1)
    sat = (final["C"] + 1) / (benshe["C"] + 1)
    return Bias(ev=ev, temp=temp, tint=tint, contrast=contrast, sat=sat)


def median_bias(bs: list[Bias]) -> Bias:
    if not bs:
        return Bias()
    d = {k: float(np.median([getattr(b, k) for b in bs])) for k in asdict(Bias())}
    return Bias(**d)


def is_merged(p) -> bool:
    """软件自己合成、存在数据目录 merged 里的照片（全景、HDR）。"""
    p = Path(p)
    return p.parent.name == "merged" and p.stem.startswith(("pano_", "hdr_", "stack_", "mean_", "median_", "hdrpano_")) and p.suffix.lower() in (".tif", ".tiff")
