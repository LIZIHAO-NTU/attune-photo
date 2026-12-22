"""图像特征提取：ONNX 模型只输出图像特征向量，不打分。

推理后端自动选择：DirectML (Windows 任意显卡) > CUDA > CoreML > CPU。
模型是从谷歌官方 SigLIP（Apache-2.0）自己导出的，导出脚本见 tools/export_siglip.py。
"""
from __future__ import annotations

import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PIL import Image

from .i18n import t
from .catalog import Catalog
from .imageio import load_preview
from .tech import measure

FEATURE_VERSION = "siglip-so400m-384-v1+tech-v1"
_PREF = ["DmlExecutionProvider", "CUDAExecutionProvider", "CoreMLExecutionProvider", "CPUExecutionProvider"]


class Embedder:
    def __init__(self, model_path, accel_dir=None, cpu=False):
        if accel_dir and "onnxruntime" not in sys.modules:
            sys.path.insert(0, str(accel_dir))
        import onnxruntime as ort
        avail = ort.get_available_providers()
        providers = ["CPUExecutionProvider"] if cpu else [p for p in _PREF if p in avail]
        self.sess = None
        while self.sess is None:
            opt = ort.SessionOptions()
            if providers[0] == "DmlExecutionProvider":
                opt.enable_mem_pattern = False
                opt.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
            try:
                self.sess = ort.InferenceSession(str(model_path), opt, providers=providers)
            except Exception:
                # 显卡用不了（没有支持 DirectX 12 的显卡、驱动太旧等）：自动退回 CPU，用户不用管
                if providers == ["CPUExecutionProvider"]:
                    raise
                providers = ["CPUExecutionProvider"]
        self.provider = self.sess.get_providers()[0]
        if [o.name for o in self.sess.get_outputs()] != ["embedding"]:
            raise ValueError(t("模型文件不对：请使用 tools/export_siglip.py 导出的图像特征模型"))
        self.input = self.sess.get_inputs()[0].name
        self.size = self.sess.get_inputs()[0].shape[-1] if isinstance(self.sess.get_inputs()[0].shape[-1], int) else 384

    def __call__(self, ims: list[Image.Image]) -> np.ndarray:
        x = np.stack([np.asarray(im.resize((self.size, self.size), Image.Resampling.BICUBIC), dtype=np.float32)
                      .transpose(2, 0, 1) for im in ims]) / 127.5 - 1
        return self.sess.run(["embedding"], {self.input: x})[0]


def _prep(row):
    path = row["jpg"] or row["raw"]
    try:
        im = load_preview(path, 1400)
        tech = measure(im)
        try:                                   # 地平线 / 竖线歪了多少：选片时提示一句，不扣分
            from .geometry import level_angle
            tech["tilt"] = level_angle(im) or 0.0
        except Exception:
            pass
        return row["id"], im, tech
    except Exception as e:  # 损坏文件：记录下来，不中断
        return row["id"], None, {"error": str(e)[:200]}


def extract(cat: Catalog, emb: Embedder, where="1", args=(), batch=8, workers=6, log=print, limit=None,
            progress=None) -> int:
    rows = cat.missing_features(FEATURE_VERSION, where, args)
    if limit:
        rows = rows[:limit]
    log(f"features: {len(rows)} to do via {emb.provider}")
    t0 = time.time()
    done = 0
    buf = []

    def flush():
        nonlocal done
        good = [b for b in buf if b[1] is not None]
        if good:
            E = emb([b[1] for b in good])
            for (sid, _, tech), e in zip(good, E):
                cat.put_features(sid, FEATURE_VERSION, e, json.dumps(tech))
        for sid, im, tech in buf:
            if im is None:
                cat.put_features(sid, FEATURE_VERSION, np.zeros(1, "float16"), json.dumps(tech))
        # 下一批解码和推理可能很慢，不能一直阻塞同时导入或迁移的连接。
        cat.commit()
        done += len(buf)
        buf.clear()
        if progress:
            progress(done, len(rows))

    from collections import deque
    with ThreadPoolExecutor(workers) as ex:
        # 限量预取：最多同时解码 workers*4 张，避免一次把所有图片读进内存
        pending = deque()
        it = iter(rows)
        for r in it:
            pending.append(ex.submit(_prep, r))
            if len(pending) >= workers * 4:
                break
        while pending:
            buf.append(pending.popleft().result())
            nxt = next(it, None)
            if nxt is not None:
                pending.append(ex.submit(_prep, nxt))
            if len(buf) >= batch:
                flush()
                if done % 400 < batch:
                    rate = done / max(time.time() - t0, 1e-6)
                    log(f"  {done}/{len(rows)}  {rate:.1f}/s  eta {(len(rows) - done) / max(rate, 1e-6) / 60:.0f} min")
        flush()
    log(f"features done: {done} in {(time.time() - t0) / 60:.1f} min")
    return done
