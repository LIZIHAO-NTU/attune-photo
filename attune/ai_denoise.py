"""RAW 降噪模型（darktable-ai 的 RawNIND / Okeinla）接入层。**模型还没下载，这一层暂不接进显影流程。**

模型格式按 darktable-ai 的公开说明：
- .dtmodel 是 ZIP，里面有 model_bayer.onnx（和 config.json）。
- 输入：拜耳原始数据减黑电平、除以（白电平 - 黑电平），夹到 0..1，按 R、G1、G2、B 打包成
  半尺寸 4 通道；不做白平衡；固定 512×512 一块，边缘镜像补齐。
- 输出：相机 RGB，长宽各 2 倍（回到全尺寸），亮度是「任意增益」，要按输入的平均亮度对回来；
  之后自己乘相机的色彩矩阵。没有感光度输入。

这样写成独立的一层，推理函数可以替换：测试里用一个假的「模型」检查分块、拼接、增益、颜色和方向都对，
等用户同意下载、真模型跑通以后，再接到降噪滑块上（滑块 = 原图和模型结果之间按比例混合）。
"""
from __future__ import annotations

import zipfile
from pathlib import Path

import numpy as np

TILE = 512          # 模型固定的输入大小（打包后的半尺寸像素）
OVERLAP = 32        # 相邻两块重叠，拼接时各丢一半，消掉边缘效应
NAMES = ("rawdenoise-nind", "rawdenoise-okeinla", "denoise-nind")


def find(models_dir: Path) -> Path | None:
    """数据目录 models 里已经下载好的降噪模型，没有返回 None。"""
    if not models_dir.is_dir():
        return None
    for p in sorted(models_dir.iterdir()):
        if p.suffix == ".dtmodel" and p.stem.startswith(NAMES):
            return p
    return None


def session(path: Path):
    """读 .dtmodel 里的拜耳模型，返回 run(tile[1,4,512,512]) -> [1,3,1024,1024]。"""
    import onnxruntime as ort
    with zipfile.ZipFile(path) as z:
        name = next((n for n in z.namelist() if n.endswith("model_bayer.onnx")), None) \
            or next((n for n in z.namelist() if n.endswith("model.onnx")), None)
        if name is None:
            raise ValueError("no bayer model in " + path.name)
        data = z.read(name)
    s = ort.InferenceSession(data, providers=["CPUExecutionProvider"])
    inp, out = s.get_inputs()[0].name, s.get_outputs()[0].name
    return lambda t: s.run([out], {inp: t.astype(np.float32)})[0]


def pack(raw: np.ndarray, colors: np.ndarray, black, white: float) -> np.ndarray:
    """拜耳数据 → [4, H/2, W/2]（R, G1, G2, B），已减黑电平、归一化。

    colors：每个像素是哪种滤色（0=R，1=G，2=B，3=第二个 G），即 rawpy 的 raw_colors_visible。
    排列不是 RGGB 的（GRBG 等）先错开一行或一列，变成 RGGB 再打包（模型要求 force_rggb）。"""
    c = colors[:2, :2]
    for dy in (0, 1):
        for dx in (0, 1):
            q = colors[dy:dy + 2, dx:dx + 2]
            if q[0, 0] == 0 and q[1, 1] == 2:
                break
        else:
            continue
        break
    else:
        raise ValueError(f"not a bayer sensor: {c.tolist()}")
    raw, colors = raw[dy:, dx:], colors[dy:, dx:]
    h, w = (raw.shape[0] // 2) * 2, (raw.shape[1] // 2) * 2
    raw, colors = raw[:h, :w].astype(np.float32), colors[:h, :w]
    bl = np.asarray(black, np.float32)
    x = (raw - bl[colors]) / (np.float32(white) - bl[colors])
    x = np.clip(x, 0, 1)
    return np.stack([x[0::2, 0::2], x[0::2, 1::2], x[1::2, 0::2], x[1::2, 1::2]]), (dy, dx)


def infer(packed: np.ndarray, run, tile: int = TILE, overlap: int = OVERLAP, progress=None) -> np.ndarray:
    """分块跑模型再拼回来。packed [4, h, w] → 相机 RGB [3, 2h, 2w]。"""
    _, h, w = packed.shape
    step = tile - 2 * overlap
    ny, nx = max(1, -(-h // step)), max(1, -(-w // step))
    H, W = ny * step + 2 * overlap, nx * step + 2 * overlap
    pad = np.pad(packed, ((0, 0), (overlap, H - h - overlap), (overlap, W - w - overlap)), mode="reflect")
    out = np.zeros((3, 2 * ny * step, 2 * nx * step), np.float32)
    for j in range(ny):
        for i in range(nx):
            t = pad[None, :, j * step:j * step + tile, i * step:i * step + tile]
            y = np.asarray(run(np.ascontiguousarray(t)), np.float32)[0]
            o = 2 * overlap
            out[:, 2 * j * step:2 * (j + 1) * step, 2 * i * step:2 * (i + 1) * step] = y[:, o:o + 2 * step, o:o + 2 * step]
            if progress:
                progress(j * nx + i + 1, ny * nx)
    return out[:, :2 * h, :2 * w]


def match_gain(cam: np.ndarray, packed: np.ndarray) -> np.ndarray:
    """模型输出的亮度是任意增益：每个通道按输入的平均值对回来（G 用两个绿通道的平均）。"""
    want = np.array([packed[0].mean(), (packed[1].mean() + packed[2].mean()) / 2, packed[3].mean()], np.float32)
    have = cam.reshape(3, -1).mean(1)
    return cam * (want / np.maximum(have, 1e-8))[:, None, None]


# sRGB（D65）原色 → XYZ
XYZ_RGB = np.array([[0.412453, 0.357580, 0.180423],
                    [0.212671, 0.715160, 0.072169],
                    [0.019334, 0.119193, 0.950227]], np.float64)


def rgb_cam(cam_xyz) -> np.ndarray:
    """相机到线性 sRGB 的矩阵，和 dcraw / LibRaw 的算法一样：XYZ→相机矩阵乘 sRGB 原色，
    每行归一到和为 1（白还是白），再求逆。rawpy 的 color_matrix 在这里拿不到值（全 0），所以自己算。"""
    cam_rgb = np.asarray(cam_xyz, np.float64)[:3, :3] @ XYZ_RGB
    cam_rgb = cam_rgb / cam_rgb.sum(1, keepdims=True)
    return np.linalg.inv(cam_rgb).astype(np.float32)


def to_linear_srgb(cam: np.ndarray, wb, cam_xyz) -> np.ndarray:
    """相机 RGB [3,H,W] → 线性 sRGB [H,W,3]：先乘相机白平衡（绿 = 1），再乘相机到 sRGB 的矩阵。"""
    wb = np.asarray(wb[:3], np.float32)
    wb = wb / wb[1]
    m = rgb_cam(cam_xyz)
    x = np.tensordot(m, cam * wb[:, None, None], axes=1)
    return np.clip(np.moveaxis(x, 0, -1), 0, None)


def orient(x: np.ndarray, flip: int) -> np.ndarray:
    """按 LibRaw 的 flip 转正：3 = 180°，5 = 逆时针 90°，6 = 顺时针 90°。"""
    return {3: lambda a: a[::-1, ::-1], 5: lambda a: np.rot90(a, 1), 6: lambda a: np.rot90(a, -1)}.get(flip, lambda a: a)(x)


def denoise_raw(path, run, progress=None) -> np.ndarray:
    """读一张 RAW，用模型降噪，返回和 rawpy 显影（相机白平衡、sRGB、线性）同方向、同尺寸的线性图。"""
    import rawpy
    with rawpy.imread(str(path)) as r:
        packed, (dy, dx) = pack(r.raw_image_visible, r.raw_colors_visible, r.black_level_per_channel, r.white_level)
        wb, m, flip = list(r.camera_whitebalance), np.array(r.rgb_xyz_matrix), r.sizes.flip
        size = (r.sizes.height, r.sizes.width)
    cam = match_gain(infer(packed, run, progress=progress), packed)
    x = to_linear_srgb(cam, wb, m)
    # 打包时可能错开了一行一列：补回原来的尺寸，和 rawpy 显影的画面对齐
    h, w = size
    x = np.pad(x, ((dy, max(0, h - dy - x.shape[0])), (dx, max(0, w - dx - x.shape[1])), (0, 0)), mode="edge")[:h, :w]
    return np.ascontiguousarray(orient(x, flip))
