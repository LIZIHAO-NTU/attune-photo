"""AI 意图同步：把你在一张照片上的调整「按意图」同步到其他照片，而不是照搬参数。

例子：A 欠曝，你提了 +1 档；B 本来就正常。照搬参数 → B 过曝。意图同步 → 理解成「你想要这个亮度」，
B 只需要 +0.1 档。

做法：
1. 量出这次调整让 A 的「样子」变成了什么：中间调亮度、冷暖 / 色调、反差、饱和度。
2. 每一项的目标 = 一部分「和 A 调完后一样」（整组统一的感觉）+ 一部分「和 A 变化的幅度一样」（保留 B 自己的特点）。
   亮度和色偏更偏向统一，反差和饱和度更偏向保留各自的特点。
3. 在 B 的小图上搜索曝光、色温、色调、反差、饱和度，让 B 达到这些目标；HSL、分离色调、颗粒、暗角等
   「创意类」调整原样保留。全程只用小图，每张不到一秒。
"""
from __future__ import annotations

import cv2
import numpy as np

from . import versions as V
from .heal import unlink
from .i18n import source, t
from .jobs import Cancelled, Job
from .projects import require_shots
from .styles import apply_ops

FREE = ("exposure", "temp", "tint", "contrast", "saturation")
_LIMIT = {"exposure": 2.0, "temp": 1.0, "tint": 1.0, "contrast": 1.0, "saturation": 0.8}
# 目标里「和 A 调完后一样」的比重（其余是「和 A 变化幅度一样」）
# 在开发者 120 对真实修图上扫过：0.7 时只有 27% 比照搬参数更接近真实修图，0.2 / 0 时约 43%（见待办文档）
# 同场景 120 对再测：拉齐越多越差（0 → 53%，1.0 → 23%），所以实验选项只搬变化量。
W_ABS = {"L": 0.0, "a": 0.0, "b": 0.0, "contrast": 0.0, "chroma": 0.0}
DENOISE = ("denoise", "denoise_color", "ai_denoise")
_SCALE = {"L": 1.0, "a": 1.0, "b": 1.0, "contrast": 1.0, "chroma": 1.0}


def small(x: np.ndarray, side: int = 256) -> np.ndarray:
    h, w = x.shape[:2]
    k = side / max(h, w)
    return cv2.resize(x, (max(1, round(w * k)), max(1, round(h * k))), interpolation=cv2.INTER_AREA) if k < 1 else x


def measure(x: np.ndarray) -> dict:
    """一张图的整体样子（x：0–1 的 RGB）。"""
    lab = cv2.cvtColor(np.clip(x, 0, 1).astype(np.float32), cv2.COLOR_RGB2Lab).reshape(-1, 3)
    L = lab[:, 0]
    p10, p50, p90 = np.percentile(L, [10, 50, 90])
    chroma = np.hypot(lab[:, 1], lab[:, 2])
    mid = (L > 15) & (L < 90)                      # 色偏只看中间调，避免被死黑和过曝带偏
    a = float(lab[mid, 1].mean()) if mid.any() else float(lab[:, 1].mean())
    b = float(lab[mid, 2].mean()) if mid.any() else float(lab[:, 2].mean())
    return dict(L=float(p50), a=a, b=b, contrast=float(p90 - p10), chroma=float(chroma.mean()))


def distance(s: dict, t: dict) -> float:
    return float(sum(abs(s[k] - t[k]) / _SCALE[k] for k in W_ABS))


def targets(b_before: dict, a_before: dict, a_after: dict, unify: float = 1.0) -> dict:
    """unify：0 = 只搬「变化量」（B 保持自己的特点），1 = 按 W_ABS 往 A 调完的样子拉齐。"""
    return {k: unify * W_ABS[k] * a_after[k] + (1 - unify * W_ABS[k]) * (b_before[k] + a_after[k] - a_before[k])
            for k in W_ABS}


def fit_ops(x: np.ndarray, target: dict, start: dict | None = None, rounds: int = 7) -> dict:
    """在小图上搜索 FREE 里的几个参数，让 apply_ops 的结果尽量达到 target。start 里其他参数原样保留。"""
    ops = dict(start or {})
    xs = small(x)

    def cost(o):
        return distance(measure(apply_ops(xs, o)), target) + 0.5 * sum(abs(o.get(k, 0.0)) for k in FREE) * 0.2

    best = cost(ops)
    step = {"exposure": 0.5, "temp": 0.2, "tint": 0.2, "contrast": 0.2, "saturation": 0.2}
    for _ in range(rounds):
        improved = False
        for k in FREE:
            for sgn in (1, -1):
                o = dict(ops)
                o[k] = float(np.clip(o.get(k, 0.0) + sgn * step[k], -_LIMIT[k], _LIMIT[k]))
                c = cost(o)
                if c < best - 1e-4:
                    ops, best, improved = o, c, True
                    break
        if not improved:
            step = {k: v / 2 for k, v in step.items()}
    return {k: v for k, v in ops.items() if not (k in FREE and abs(v) < 1e-3)}


def sync(a_before: np.ndarray, a_ops: dict, b_before: np.ndarray, unify: float = 1.0) -> dict:
    """返回 B 的参数：创意类调整照搬，基础调整按意图重新求。"""
    sa, sb = small(a_before), small(b_before)
    ma, mb = measure(sa), measure(sb)
    ma_after = measure(apply_ops(sa, a_ops))
    creative = {k: v for k, v in a_ops.items() if k not in FREE}
    return fit_ops(sb, targets(mb, ma, ma_after, unify), start={**creative, **{k: a_ops[k] for k in FREE if k in a_ops}})


def _clip(x: np.ndarray) -> tuple[float, float]:
    y = x.mean(axis=2)
    return float((y > 0.97).mean()), float((y < 0.03).mean())


def guard(a_before: np.ndarray, a_ops: dict, b_before: np.ndarray, tol: float = 0.02) -> dict:
    """以「照搬参数」为基础（开发者自己的修图习惯最接近照搬），只在照搬会让 B 的高光冲爆或暗部死黑
    明显多于 A 调完时，才把 B 的曝光往回收。"""
    sa, sb = small(a_before), small(b_before)
    hi_a, lo_a = _clip(apply_ops(sa, a_ops))
    ops = dict(a_ops)
    for _ in range(12):
        hi_b, lo_b = _clip(apply_ops(sb, ops))
        e = ops.get("exposure", 0.0)
        if hi_b > hi_a + tol and e > -_LIMIT["exposure"]:
            ops["exposure"] = e - 0.15
        elif lo_b > lo_a + tol and e < _LIMIT["exposure"]:
            ops["exposure"] = e + 0.15
        else:
            break
    return ops


class SyncJob(Job):
    """从发起同步时的版本读取调整，完成后只写回这个版本。"""

    def __init__(self, app, pid: str, src: int, targets: list[int], adapt: bool = False,
                 version: str | None = None, masks: bool = False, heal: bool = False,
                 denoise: bool = False):
        """adapt=False（默认）：照搬参数。在开发者 240 对真实修图上，照搬最接近本人的修法；
        按意图适配是实验选项（见待办文档里的评测）。"""
        from .server import job_app
        self.app, self.pid, self.src, self.adapt = job_app(app), pid, int(src), adapt
        self.heal = heal            # 连同去污点：灰尘总在传感器的同一处，来源在每张上重新找
        self.denoise = denoise      # 连同降噪；不勾就每张保留自己的
        self.masks = masks          # 连同蒙版：天空、主体这类选区会在每张照片上重新识别
        self.targets = [int(t) for t in targets if int(t) != int(src)]
        rec = app.projects.get(pid)
        require_shots(rec, [self.src, *self.targets])
        self.vid = V.get(rec, version)["id"]
        self.edit = V.edit_of(rec, self.src, self.vid)
        self.state = dict(stage=source("理解你的调整"), done=0, total=len(self.targets), error=None, said=[])
        super().__init__()

    def _base(self, sid, style, strength):
        from .styles import apply
        x = small(self.app.base_render(sid, 512, cache=False))
        return apply(x, self.app.find_style(style, sid), strength) if style and style != "本色" else x

    def _run(self):
        try:
            app = self.app
            e = self.edit
            style, strength, tweak = e.get("style", "本色"), float(e.get("strength", 1.0)), e.get("tweak") or {}
            a0 = self._base(self.src, style, strength)
            self.tick(said=explain(a0, tweak), stage=source("同步"))
            out = {}
            for k, sid in enumerate(self.targets):
                adjustment = sync(a0, tweak, self._base(sid, style, strength)) if self.adapt else dict(tweak)
                out[sid] = dict(style=style, strength=strength, tweak=adjustment, synced_from=self.src, adapted=self.adapt)
                self.tick(done=k + 1)

            def write_edits(rec):
                require_shots(rec, [self.src, *self.targets])
                try:
                    edits = V.get(rec, self.vid)["edits"]
                except KeyError:
                    raise ValueError(t("同步时使用的调色版本已删除，未写入调整")) from None
                for sid, ed in out.items():
                    old = edits.get(str(sid)) or {}
                    if not self.denoise:
                        own = old.get("tweak") or {}
                        ed["tweak"] = {**{k: v for k, v in ed["tweak"].items() if k not in DENOISE},
                                       **{k: own[k] for k in DENOISE if k in own}}
                    if old.get("crop"):                     # 裁剪是每张自己的，不跟着同步
                        ed = dict(ed, crop=old["crop"])
                    ms = e.get("masks") if self.masks else old.get("masks")
                    if ms:
                        ed = dict(ed, masks=ms)
                    sp = unlink(e.get("heal") or []) if self.heal else old.get("heal")
                    if sp:
                        ed = dict(ed, heal=sp)
                    edits[str(sid)] = ed

            app.projects.update(self.pid, write_edits)
            app.profile.log("sync", project=self.pid, src=self.src, n=len(out), said=self.state["said"])
            # 写了什么也告诉页面：正开着其中一张在改的话，自动保存可能刚好把同步的盖掉，页面要能补回来
            self.state["wrote"] = {str(i): {k: ed[k] for k in ("style", "strength", "tweak")} for i, ed in out.items()}
            if self.denoise and tweak.get("ai_denoise"):
                self._denoise_all(list(out))
            self.state.update(stage=source("完成"), done=len(out), total=len(out), part=0)
        except Cancelled:                                # 全部算完才一次写回，中途取消等于没同步过
            self.state.update(stage=source("已取消"))
        except Exception as ex:
            from . import feedback
            feedback.note(ex, "sync")
            self.state.update(stage=source("出错"), error=str(ex))

    def _denoise_all(self, ids):
        """调整已经写好，再把每张的 AI 降噪算出来，打开就能看到。中途取消只是不再算，剩下的导出时会算。"""
        from . import ai_denoise as A
        from . import feedback
        states = {i: self.app.ai_state(i) for i in ids}
        todo = [i for i in ids if states[i]["supported"] and not states[i]["done"]]
        self.state.update(ai_ids=todo, ai_left=len(todo), ai_no=sum(not states[i]["supported"] for i in ids))
        if not todo or not A.ready():
            return
        self.state.update(stage=source("AI 降噪"), done=0, total=len(todo))
        try:
            with self.heavy():
                for k, i in enumerate(todo):
                    self.tick(done=k, part=0)
                    try:
                        A.compute(self.app._shot_files(i)["raw"], lambda d, n: self.state.update(part=d / n),
                                  lambda: self.cancelled)
                        self.state["ai_left"] -= 1
                    except Cancelled:
                        raise
                    except Exception as ex:              # 一张算不了（原片读不到、磁盘满），别的接着算
                        feedback.note(ex, "sync ai")
        except Cancelled:
            pass


def explain(a_before: np.ndarray, a_ops: dict) -> list[str]:
    """用一句话说清这次调整的意图（给界面上显示「我理解你想要……」）。"""
    sa = small(a_before)
    m0, m1 = measure(sa), measure(apply_ops(sa, a_ops))
    out = []
    d = m1["L"] - m0["L"]
    if abs(d) > 3:
        out.append(source("整体更亮") if d > 0 else source("整体更暗"))
    m0 = measure(apply_ops(sa, {"exposure": a_ops["exposure"]})) if "exposure" in a_ops else m0   # 冷暖不算提亮带来的变化
    # 反差、饱和度也会带动冷暖的读数，那不是你想要的「更暖」：只看其他调整带来的
    tone = ("contrast", "saturation", "vibrance", "highlights", "shadows", "whites", "black", "dehaze")
    hue = measure(apply_ops(sa, {k: v for k, v in a_ops.items() if k not in tone}))
    d = hue["b"] - m0["b"]
    if abs(d) > 1.5:
        out.append(source("更暖") if d > 0 else source("更冷"))
    d = hue["a"] - m0["a"]
    if abs(d) > 1.5:
        out.append(source("偏品红") if d > 0 else source("偏绿"))
    # 提亮本身就会拉大反差、让颜色变浓：反差和浓淡跟「只改曝光、冷暖」的结果比，才是你真正的意图
    base = measure(apply_ops(sa, {k: a_ops[k] for k in ("exposure", "temp", "tint") if k in a_ops}))
    d = m1["contrast"] - base["contrast"]
    if abs(d) > 3:
        out.append(source("反差更大") if d > 0 else source("反差更柔"))
    d = m1["chroma"] - base["chroma"]
    if abs(d) > 1.5:
        out.append(source("颜色更浓") if d > 0 else source("颜色更淡"))
    if any(k in a_ops for k in ("hsl", "split", "grain", "vignette", "fade", "bw")):
        out.append(source("保留你的创意调整（HSL、颗粒、暗角等）"))
    return out or [source("变化很小")]
