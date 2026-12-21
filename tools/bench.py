"""用合成图测调色和导出，运行 python tools/bench.py，进度写入标准错误。"""
import argparse
import sys
import tempfile
from pathlib import Path
from statistics import median
from time import perf_counter
from types import SimpleNamespace

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from attune import outfmt, styles
from attune.exporter import ExportJob

PREVIEW = (1400, 933)
FULL = (6000, 4000)
CURVE = [[0, 0], [0.3, 0.25], [0.7, 0.75], [1, 1]]
OPS = dict(
    denoise=0.35, denoise_color=0.4, exposure=0.3, temp=0.2, tint=-0.1, dehaze=0.3,
    highlights=-0.4, shadows=0.3, whites=0.2, blacks=-0.2, fade=0.04, contrast=0.25,
    curve=CURVE, curve_r=CURVE, curve_g=CURVE, curve_b=CURVE, texture=0.3, clarity=0.25,
    hsl={name: [(-1)**i * 12, 0.2, -0.1] for i, name in enumerate(styles.HSL_BANDS)},
    saturation=0.2, vibrance=0.25,
    split=dict(shadow=[220, 0.3], highlight=[40, 0.25], balance=0.1),
    grade=dict(shadow=[240, 0.2], mid=[100, 0.1], high=[35, 0.15], balance=-0.2),
    sharpen=0.4, bw=[0.35, 0.55, 0.1], glow=0.2, vignette=-0.4, grain=0.25,
)


def synthetic(width, height):
    """三色渐变叠加细纹和固定种子的噪声。"""
    x = np.linspace(0, 1, width, dtype=np.float32)[None, :]
    y = np.linspace(0, 1, height, dtype=np.float32)[:, None]
    image = np.random.default_rng(42).standard_normal((height, width, 3), dtype=np.float32)
    image *= 0.025
    image[..., 0] += x
    image[..., 1] += y
    image[..., 2] += 1 - (x + y) / 2
    image += (0.06 * np.sin(x * width * 1.3) * np.cos(y * height * 0.85))[..., None]
    return np.clip(image, 0, 1, out=image)


def measure(fn, repeats):
    times = []
    for _ in range(repeats):
        start = perf_counter()
        result = fn()
        times.append((perf_counter() - start) * 1000)
        del result
    return median(times)


def adjustments(image, repeats):
    for name in [*OPS, "全部参数"]:
        ops = {name: OPS[name]} if name in OPS else OPS
        ms = measure(lambda: styles.apply_ops(image, ops), repeats)
        print(f"{image.shape[1]} {name} {ms:.2f} ms", file=sys.stderr, flush=True)
        yield name, ms, (None, None, None, None)


class TimedExport(ExportJob):
    """在实际导出流程的阶段边界打点，原尺寸时缩放直接返回。"""

    def _resize(self, x):
        self.render_end = perf_counter()
        return super()._resize(x)

    def _output_sharpen(self, x):
        self.resize_end = perf_counter()
        return super()._output_sharpen(x)


def exports(image, repeats, folder):
    # 用内存中的合成图代替解码和本色处理。四种格式用同一组彩色调整。
    app = SimpleNamespace(base_render=lambda sid, need, cache: image)
    tweak = {key: OPS[key] for key in ("exposure", "shadows", "saturation", "vignette")}
    job = ExportJob(app, "", folder, size=3000)
    resize = measure(lambda: job._resize(image), repeats)
    yield "仅缩放至 3000×2000", resize, (None, resize, None, None)
    for fmt in ("jpeg", "tiff16", "webp", "avif"):
        name, ext, _ = outfmt.FORMATS[fmt]
        job = TimedExport(app, "", folder, size=0, fmt=fmt, sharpen="screen")
        path = Path(folder) / ("bench" + ext)
        samples = []
        for _ in range(repeats):
            start = perf_counter()
            x, _ = job._render(1, {}, {"style": "本色", "tweak": tweak}, None)   # (sid, ov, 调色, 裁剪)
            sharp_end = perf_counter()
            outfmt.save(x, path, fmt, job.quality)
            end = perf_counter()
            samples.append((end - start, job.render_end - start, job.resize_end - job.render_end,
                            sharp_end - job.resize_end, end - sharp_end))
            del x
            path.unlink()
        total, *parts = [median(col) * 1000 for col in zip(*samples)]
        print(f"{name} {total:.2f} ms", file=sys.stderr, flush=True)
        yield f"导出 {name}", total, parts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=3, help="每项次数，默认 3")
    parser.add_argument("--section", choices=("preview", "full", "export"), help="只跑指定部分")
    args = parser.parse_args()
    if args.repeats < 2:
        parser.error("每项至少测两次")

    rows = []
    styles.apply_ops(synthetic(*PREVIEW), OPS)  # 预热，避免首次加载影响单项排名
    if args.section in (None, "preview"):
        rows.extend((PREVIEW, *row) for row in adjustments(synthetic(*PREVIEW), args.repeats))
    if args.section != "preview":
        image = synthetic(*FULL)
        if args.section in (None, "full"):
            rows.extend((FULL, *row) for row in adjustments(image, args.repeats))
        if args.section in (None, "export"):
            with tempfile.TemporaryDirectory(dir=ROOT) as folder:
                rows.extend((FULL, *row) for row in exports(image, args.repeats, folder))

    print(f"每项 {args.repeats} 次，单位为毫秒。总耗时和各阶段分别取中位数。")
    if args.section in (None, "export"):
        print("原尺寸导出从合成的本色图开始，调整曝光、阴影、饱和度和暗角，屏幕锐化，质量 95。")
        print("原尺寸跳过缩放，单独测量缩至长边 3000 像素。编码含写盘。")
    print()
    print("| 输入尺寸 | 项目 | 总耗时 | 渲染 | 缩放 | 输出锐化 | 编码 | 预览超时 |")
    print("|---|---|---:|---:|---:|---:|---:|---|")
    for (w, h), name, ms, parts in sorted(rows, key=lambda row: -row[2]):
        stages = " | ".join(f"{v:.2f}" if v is not None else "—" for v in parts)
        flag = "**>50 ms**" if (w, h) == PREVIEW and ms > 50 else ""
        print(f"| {w}×{h} | {name} | {ms:.2f} | {stages} | {flag} |")


if __name__ == "__main__":
    main()
