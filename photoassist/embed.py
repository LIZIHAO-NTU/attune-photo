"""图像特征提取：ONNX 模型输出 (通用先验分, 图像特征向量)。

推理后端自动选择：DirectML (Windows 任意显卡) > CUDA > CoreML > CPU。
通用先验分只用于冷启动时的参考，不当作「美丑」的判断标准。
"""
from __future__ import annotations

import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PIL import Image

from .catalog import Catalog
from .imageio import load_preview
from .tech import measure

FEATURE_VERSION = "siglip-aes25-v1+tech-v1"
_PREF = ["DmlExecutionProvider", "CUDAExecutionProvider", "CoreMLExecutionProvider", "CPUExecutionProvider"]


class Embedder:
    def __init__(self, model_path, accel_dir=None, cpu=False):
        if accel_dir and "onnxruntime" not in sys.modules:
            sys.path.insert(0, str(accel_dir))
        import onnxruntime as ort
        avail = ort.get_available_providers()
        providers = ["CPUExecutionProvider"] if cpu else [p for p in _PREF if p in avail]
        opt = ort.SessionOptions()
        if providers[0] == "DmlExecutionProvider":
            opt.enable_mem_pattern = False
            opt.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        self.sess = ort.InferenceSession(str(model_path), opt, providers=providers)
        self.provider = self.sess.get_providers()[0]
        self.input = self.sess.get_inputs()[0].name
        self.size = self.sess.get_inputs()[0].shape[-1] if isinstance(self.sess.get_inputs()[0].shape[-1], int) else 384

    def __call__(self, ims: list[Image.Image]) -> tuple[np.ndarray, np.ndarray]:
        x = np.stack([np.asarray(im.resize((self.size, self.size), Image.Resampling.BICUBIC), dtype=np.float32)
                      .transpose(2, 0, 1) for im in ims]) / 127.5 - 1
        out = self.sess.run(None, {self.input: x})
        return out[0][:, 0], out[1]


def _prep(row):
    path = row["jpg"] or row["raw"]
    try:
        im = load_preview(path, 1400)
        return row["id"], im, measure(im)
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
            prior, E = emb([b[1] for b in good])
            for (sid, _, tech), p, e in zip(good, prior, E):
                cat.put_features(sid, FEATURE_VERSION, float(p), e, json.dumps(tech))
        for sid, im, tech in buf:
            if im is None:
                cat.put_features(sid, FEATURE_VERSION, float("nan"), np.zeros(1, "float16"), json.dumps(tech))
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
                    cat.commit()
                    rate = done / max(time.time() - t0, 1e-6)
                    log(f"  {done}/{len(rows)}  {rate:.1f}/s  eta {(len(rows) - done) / max(rate, 1e-6) / 60:.0f} min")
        flush()
    cat.commit()
    log(f"features done: {done} in {(time.time() - t0) / 60:.1f} min")
    return done
