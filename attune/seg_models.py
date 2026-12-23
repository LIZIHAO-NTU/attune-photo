"""场景识别模型（ADE20K 150 类，例如 UperNet Swin-Tiny 的 ONNX）接入蒙版。用在「保护人物」和「人物」蒙版（见 people.py）。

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
    np.exp(z, out=z)
    z /= z.sum(0, keepdims=True)
    return z


class SceneModel:
    """Finder 用的模型：kinds() 列出能识别的几种，(kind, img) 返回 0..1 的选区。

    run(x[1,3,H,W]) -> logits[1,C,h,w]；size：送进模型的短边。同一张图只算一次。"""

    def __init__(self, run, labels: dict[int, str] | None = None, size: int = 512, square: int = 0):
        self.run, self.size, self.square, self.ids = run, size, square, class_ids(labels)
        self._key, self._prob = None, None

    def kinds(self):
        return [k for k, v in self.ids.items() if v]

    def _probs(self, img: np.ndarray) -> dict[str, np.ndarray]:
        key = (img.shape, float(img[::37, ::37].sum()))
        if key != self._key:
            h, w = img.shape[:2]
            s = self.size / min(h, w)
            H, W = max(32, round(h * s / 32) * 32), max(32, round(w * s / 32) * 32)
            if self.square:                 # 导出时固定了输入大小的模型
                H = W = self.square
            x = cv2.resize(np.ascontiguousarray(img, np.float32), (W, H), interpolation=cv2.INTER_AREA)
            x = ((x - MEAN) / STD).transpose(2, 0, 1)[None]
            p = softmax(np.asarray(self.run(np.ascontiguousarray(x, np.float32)), np.float32)[0])
            # 只留用得上的几种：150 类全留着要三百多 MB
            self._prob, self._key = {k: p[i].sum(0) for k, i in self.ids.items() if i}, key
        return self._prob

    def __call__(self, kind, img, strokes=None) -> np.ndarray:
        if not self.ids.get(kind):
            raise Unavailable(kind)
        a = self._probs(img)[kind]
        h, w = img.shape[:2]
        return np.clip(cv2.resize(a, (w, h), interpolation=cv2.INTER_LINEAR), 0, 1)


def load(path: Path, square: int = 0) -> SceneModel:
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
        opt = ort.SessionOptions()      # 不留缓冲池：不然用过一次就一直占着 2 GB 内存（只慢约 0.3 秒）
        opt.enable_cpu_mem_arena = opt.enable_mem_pattern = False
        s = ort.InferenceSession(z.read(onnx), opt, providers=["CPUExecutionProvider"])
    inp, out = s.get_inputs()[0].name, s.get_outputs()[0].name
    return SceneModel(lambda x: s.run([out], {inp: x})[0], labels, square=square)


class SubjectModel:
    """主体 / 背景（BiRefNet 这类「找画面主体」的模型）。run(x[1,3,S,S]) -> logits[1,1,S,S]。"""

    def __init__(self, run, size: int = 1024):
        self.run, self.size = run, size
        self._key, self._a = None, None

    def kinds(self):
        return ["subject", "background"]

    def __call__(self, kind, img, strokes=None) -> np.ndarray:
        key = (img.shape, float(img[::37, ::37].sum()))
        if key != self._key:
            h, w = img.shape[:2]
            x = cv2.resize(np.ascontiguousarray(img, np.float32), (self.size, self.size), interpolation=cv2.INTER_AREA)
            x = ((x - MEAN) / STD).transpose(2, 0, 1)[None]
            z = np.asarray(self.run(np.ascontiguousarray(x, np.float32)), np.float32).reshape(self.size, self.size)
            a = 1 / (1 + np.exp(-z)) if z.min() < 0 or z.max() > 1 else z      # 有的导出已经过了 sigmoid
            self._a, self._key = cv2.resize(a, (w, h), interpolation=cv2.INTER_LINEAR), key
        return np.clip(self._a if kind == "subject" else 1 - self._a, 0, 1)


SAM_MEAN = np.array([123.675, 116.28, 103.53], np.float32)
SAM_STD = np.array([58.395, 57.12, 57.375], np.float32)


def stroke_points(strokes, W: int, H: int, per: int = 4) -> tuple[np.ndarray, np.ndarray]:
    """笔画 → 点提示：「想要」的笔画取几点当正例（1），「不要」的当反例（0）。坐标是像素。"""
    pts, lab = [], []
    for s in strokes or []:
        p = np.asarray(s["p"], np.float32).reshape(-1, 2)
        for q in p[np.linspace(0, len(p) - 1, min(per, len(p))).round().astype(int)]:
            pts.append((q[0] * W, q[1] * H))
            lab.append(0 if s.get("e") else 1)
    return np.array(pts, np.float32).reshape(-1, 2), np.array(lab, np.float32)


class SamModel:
    """点一下 / 涂几笔选物体（MobileSAM，segment-anything 标准 ONNX 接口）。

    encode(x[1,3,1024,1024]) -> 图像特征；decode(特征, 点[1,N,2], 标签[1,N], 原图尺寸) -> logits[1,1,H,W]。
    同一张图的特征只算一次，之后每次改笔画只跑很快的解码。"""

    def __init__(self, encode, decode, size: int = 1024):
        self.encode, self.decode, self.size = encode, decode, size
        self._key, self._emb, self._scale = None, None, 1.0

    def kinds(self):
        return ["object"]

    def __call__(self, kind, img, strokes=None) -> np.ndarray:
        h, w = img.shape[:2]
        pts, lab = stroke_points(strokes, w, h)
        if not (lab == 1).any():
            return np.zeros((h, w), np.float32)
        key = (img.shape, float(img[::37, ::37].sum()))
        if key != self._key:
            s = self.size / max(h, w)
            x = cv2.resize(np.ascontiguousarray(img, np.float32) * 255, (round(w * s), round(h * s)), interpolation=cv2.INTER_AREA)
            x = (x - SAM_MEAN) / SAM_STD
            pad = np.zeros((self.size, self.size, 3), np.float32)
            pad[:x.shape[0], :x.shape[1]] = x
            self._emb, self._scale, self._key = self.encode(pad.transpose(2, 0, 1)[None]), s, key
        z = np.asarray(self.decode(self._emb, (pts * self._scale)[None], lab[None], (h, w)), np.float32).reshape(h, w)
        return (z > 0).astype(np.float32)


class Models:
    """几个模型合在一起交给 Finder：每一种用第一个能识别它的模型。"""

    def __init__(self, *models):
        self.models = [m for m in models if m is not None]

    def kinds(self):
        return [k for m in self.models for k in m.kinds()]

    def __call__(self, kind, img, strokes=None):
        for m in self.models:
            if kind in m.kinds():
                return m(kind, img, strokes)
        raise Unavailable(kind)
