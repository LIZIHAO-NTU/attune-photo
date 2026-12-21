"""自然语言微调：「再暖一点」「天空更蓝」「别那么灰」→ 参数调整。

完全本地的规则解析，不联网、不用模型。听不懂的部分如实告诉用户，不瞎猜。
每条指令也记进档案，作为调色偏好的信号（例如你总说「再暖一点」）。
"""
from __future__ import annotations

import re

# (关键词, ops 增量, 说明, 反方向的说明)：增量乘以程度系数，否定时取反
_RULES: list[tuple[tuple[str, ...], dict, str, str]] = [
    (("暖", "黄一点", "温暖"), dict(temp=0.15), "更暖", "更冷"),
    (("冷", "清冷", "蓝调"), dict(temp=-0.15), "更冷", "更暖"),
    (("亮", "提亮", "明亮"), dict(exposure=0.25), "更亮", "更暗"),
    (("暗", "压暗"), dict(exposure=-0.25), "更暗", "更亮"),
    (("对比", "反差", "通透", "层次"), dict(contrast=0.2), "反差更大", "反差更小"),
    (("柔和", "平淡", "柔一点"), dict(contrast=-0.2), "反差更小", "反差更大"),
    (("灰", "发灰", "雾"), dict(contrast=0.15, blacks=-0.3), "去灰", "去灰"),
    (("鲜艳", "饱和", "浓郁", "色彩更", "艳"), dict(vibrance=0.2), "更鲜艳", "更淡"),
    (("淡", "素", "低饱和", "清淡"), dict(saturation=-0.15), "更淡", "更鲜艳"),
    (("天空更蓝", "天更蓝", "蓝天", "天空蓝"), dict(hsl={"Blue": [0, 0.25, -0.15], "Aqua": [0, 0.15, -0.1]}), "天空更蓝", "天空更淡"),
    (("绿", "植物", "树叶"), dict(hsl={"Green": [0, 0.2, 0], "Yellow": [0, 0.1, 0]}), "绿色更鲜", "绿色更淡"),
    (("肤色", "皮肤", "脸"), dict(hsl={"Orange": [0, -0.1, 0.15]}), "肤色更通透", "肤色更浓"),
    (("高光", "过曝", "太亮的地方", "天空过"), dict(highlights=-0.3), "压高光", "压高光"),
    (("阴影", "暗部", "死黑", "黑的地方"), dict(shadows=0.3), "提阴影", "提阴影"),
    (("胶片", "复古", "怀旧"), dict(fade=0.04, grain=0.25), "加点胶片感", "去掉胶片感"),
    (("暗角",), dict(vignette=-0.3), "加暗角", "去掉暗角"),
]
_NEG = ("别", "不要", "不用", "太", "少点", "少一点", "减少", "去掉", "没那么", "不那么")
_LITTLE = ("一点", "一些", "稍微", "微微", "略", "点儿")
_MUCH = ("很多", "非常", "多一些", "多点", "更加", "大幅", "特别")
# 「和」当连接词切开，但「柔和」「饱和」「温和」「平和」里的「和」不能切（T10 L06）
_SPLIT = re.compile(r"[，,。.；;、\s]+|然后|并且|同时|再把|另外|(?<![柔饱温平])和|还有")


def _scale(ops: dict, k: float) -> dict:
    out = {}
    for key, v in ops.items():
        if key == "hsl":
            out[key] = {b: [x * k for x in vals] for b, vals in v.items()}
        else:
            out[key] = v * k
    return out


def merge(a: dict, b: dict) -> dict:
    out = {k: (dict(v) if k == "hsl" else v) for k, v in a.items()}
    for k, v in b.items():
        if k == "hsl":
            h = out.setdefault("hsl", {})
            for band, vals in v.items():
                old = h.get(band, [0, 0, 0])
                h[band] = [o + n for o, n in zip(old, vals)]
        else:
            out[k] = out.get(k, 0.0) + v
    return out


def parse(text: str) -> tuple[dict, list[str], list[str]]:
    """返回 (ops 增量, 听懂的部分, 没听懂的片段)。"""
    ops, understood, unknown = {}, [], []
    for part in filter(None, (p.strip() for p in _SPLIT.split(text or ""))):
        hit = False
        cands = [(len(k), k, delta, label, anti) for keys, delta, label, anti in _RULES for k in keys if k in part]
        for _, key, delta, label, anti in sorted(cands, key=lambda c: -c[0])[:1]:  # 最具体（最长）的关键词优先
            before = part[:part.index(key)]
            k = 1.0
            if any(w in part for w in _LITTLE):
                k = 0.5
            if any(w in part for w in _MUCH):
                k = 1.6
            neg = any(w in before for w in _NEG) or ("太" in part and key not in ("太亮的地方",))
            if label == "去灰" and neg:      # 「别那么灰」= 去灰，不是反过来
                neg = False
            if label in ("压高光", "提阴影"):  # 「高光太亮」「阴影太黑」本身就是要修
                neg = False
            ops = merge(ops, _scale(delta, -k if neg else k))
            understood.append((anti if neg else label) + ("（一点）" if k < 1 else "（多一些）" if k > 1 else ""))
            hit = True
        if not hit:
            unknown.append(part)
    return ops, understood, unknown
