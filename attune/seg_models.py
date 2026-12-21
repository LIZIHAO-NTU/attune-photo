"""场景识别模型（ADE20K 150 类，例如 UperNet Swin-Tiny 的 ONNX）接入蒙版。**模型还没下载，暂不启用。**

模型给每个像素 150 类的分数；这里把相关的几类加起来，变成蒙版要的几种：
天空、水、植物、建筑、山、地面、人物。类名优先读模型包里的标签文件（id2label），
没有就用 ADE20K 的标准编号。输出是 0..1 的软选区，边缘之后由蒙版那边按照片细节贴合。

推理函数可以替换，测试里用假模型检查分组、缩放和方向。
"""
from __future__ import annotations

import json
import zipfile
from pathlib import Path

import cv2
import numpy as np

from .masks import Unavailable

# 每一种蒙版由哪些类组成（按类名找；括号里是 ADE20K 标准编号，找不到标签文件时用）
GROUPS = {
    "sky": (("sky", 2),),
    "water": (("water", 21), ("sea", 26), ("river", 60), ("lake", 128), ("waterfall", 113), ("swimming pool", 109)),
    "plant": (("tree", 4), ("grass", 9), ("plant", 17), ("flower", 66), ("palm", 72)),
    "building": (("building", 1), ("house", 25), ("skyscraper", 48), ("tower", 84)),
    "mountain": (("mountain", 16), ("hill", 68), ("rock", 34)),
    "ground": (("floor", 3), ("road", 6), ("sidewalk", 11), ("earth", 13), ("field", 29), ("sand", 46), ("path", 52),
               ("land", 94), ("dirt track", 91)),
    "person": (("person", 12),),
}
MEAN = np.array([0.485, 0.456, 0.406], np.float32)
STD = np.array([0.229, 0.224, 0.225], np.float32)


def class_ids(labels: dict[int, str] | None) -> dict[str, list[int]]:
    """每种蒙版对应的类编号。labels：{编号: 类名}，类名里可能有逗号分开的同义词（如 "tree, trees"）。"""
    out = {}
    for kind, items in GROUPS.items():
        ids = []
        for name, idx in items:
            if labels:
                ids += [i for i, n in labels.items() if name in [s.strip().lower() for s in str(n).split(",")]]
            else:
                ids.append(idx)
        out[kind] = sorted(set(ids))
    return out


def softmax(z: np.ndarray) -> np.ndarray:
    z = z - z.max(0, keepdims=True)
    e = np.exp(z)
    return e / e.sum(0, keepdims=True)


class SceneModel:
    """Finder 用的模型：kinds() 列出能识别的几种，(kind, img) 返回 0..1 的选区。

    run(x[1,3,H,W]) -> logits[1,C,h,w]；size：送进模型的短边。同一张图只算一次。"""

    def __init__(self, run, labels: dict[int, str] | None = None, size: int = 512):
        self.run, self.size, self.ids = run, size, class_ids(labels)
        self._key, self._prob = None, None

    def kinds(self):
        return [k for k, v in self.ids.items() if v]

    def _probs(self, img: np.ndarray) -> np.ndarray:
        key = (img.shape, float(img[::37, ::37].sum()))
        if key != self._key:
            h, w = img.shape[:2]
            s = self.size / min(h, w)
            H, W = max(32, round(h * s / 32) * 32), max(32, round(w * s / 32) * 32)
            x = cv2.resize(np.ascontiguousarray(img, np.float32), (W, H), interpolation=cv2.INTER_AREA)
            x = ((x - MEAN) / STD).transpose(2, 0, 1)[None]
            self._prob, self._key = softmax(np.asarray(self.run(np.ascontiguousarray(x, np.float32)), np.float32)[0]), key
        return self._prob

    def __call__(self, kind, img, strokes=None) -> np.ndarray:
        ids = self.ids.get(kind)
        if not ids:
            raise Unavailable(kind)
        p = self._probs(img)
        a = p[ids].sum(0)
        h, w = img.shape[:2]
        return np.clip(cv2.resize(a, (w, h), interpolation=cv2.INTER_LINEAR), 0, 1)


def load(path: Path) -> SceneModel:
    """读模型包（ZIP：*.onnx + 可选的 config.json / labels.json，里面有 id2label）。"""
    import onnxruntime as ort
    labels = None
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        onnx = next(n for n in names if n.endswith(".onnx"))
        for n in names:
            if n.endswith(("config.json", "labels.json")):
                d = json.loads(z.read(n))
                d = d.get("id2label", d) if isinstance(d, dict) else None
                if isinstance(d, dict) and all(str(k).isdigit() for k in d):
                    labels = {int(k): v for k, v in d.items()}
        s = ort.InferenceSession(z.read(onnx), providers=["CPUExecutionProvider"])
    inp, out = s.get_inputs()[0].name, s.get_outputs()[0].name
    return SceneModel(lambda x: s.run([out], {inp: x})[0], labels)
