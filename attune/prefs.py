"""个人偏好：档案、反馈事件日志和选片偏好头。

- 每个人一份档案（多人共用一台电脑时各用各的）。
- events.jsonl 只追加，是唯一的事实来源；模型都能从它重新训练。
- 偏好头是一个很小的线性模型：训练只要几秒，每次反馈都能即时更新。
"""
from __future__ import annotations

import json
import re
import threading
import time
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .exportfiles import keep_broken, write_text
from .i18n import t
from .tech import TECH_KEYS, vector

# ---------------------------------------------------------------- 特征拼装

REL_DIMS = 3  # 组内相对清晰度 3 维


def _secs(t) -> float:
    if isinstance(t, (int, float)):
        return float(t)
    try:
        return time.mktime(time.strptime(str(t)[:19], "%Y-%m-%d %H:%M:%S"))
    except ValueError:
        return float("nan")


def behavior(gid: np.ndarray, times=None) -> np.ndarray:
    """拍摄行为（不需要任何标签，导入时就能算）：
    组内第一张 / 最后一张、组内相对位置、组大小、和下一张 / 上一张的时间间隔。
    在开发者数据上：连拍组最后一张被留下的概率 39%，第一张只有 9%（拍到满意就停手）；
    组越大越可能有留片（单张 21%，8 张以上 68%）。每个人的习惯不同，权重由个人偏好头学。"""
    n = len(gid)
    B = np.zeros((n, 6), np.float32)
    t = np.array([_secs(x) for x in times], float) if times is not None else np.full(n, np.nan)
    for g in np.unique(gid):
        m = np.flatnonzero(gid == g)
        k = len(m)
        B[m, 0] = 0
        B[m[0], 0] = 1
        B[m[-1], 1] = 1
        B[m, 2] = np.linspace(0, 1, k) if k > 1 else 0.5
        B[m, 3] = np.log(k)
    if np.isfinite(t).any():
        nxt = np.append(np.diff(t), np.nan)
        prv = np.insert(np.diff(t), 0, np.nan)
        B[:, 4] = np.log1p(np.clip(np.nan_to_num(nxt, nan=600), 0, 3600))
        B[:, 5] = np.log1p(np.clip(np.nan_to_num(prv, nan=600), 0, 3600))
    return B


def assemble(E: np.ndarray, tech: list[dict], gid: np.ndarray, times=None) -> dict:
    """把图像特征、技术指标、组内相对量、拍摄行为拼成模型输入的各个部分。行需按拍摄时间排序。"""
    T = np.stack([vector(t) if "error" not in t else np.zeros(len(TECH_KEYS), np.float32) for t in tech])
    rel = np.zeros((len(gid), REL_DIMS), np.float32)
    size = np.zeros(len(gid), np.float32)
    for g in np.unique(gid):
        m = gid == g
        rel[m, :3] = T[m, :3] - T[m, :3].max(0)
        size[m] = np.log(m.sum())
    return dict(E=E.astype(np.float32), T=T, R=rel, S=size[:, None], B=behavior(gid, times))


@dataclass
class Head:
    """线性偏好头：score = w·[图像特征, 技术指标, 组内相对量, 拍摄行为]。"""
    use: tuple = ("E", "T", "R", "B")
    mean: dict = field(default_factory=dict)
    std: dict = field(default_factory=dict)
    w: np.ndarray | None = None
    b: float = 0.0
    meta: dict = field(default_factory=dict)

    def _x(self, parts: dict, fit=False) -> np.ndarray:
        cols = []
        for k in self.use:
            a = parts[k]
            if k == "E":           # 图像特征已归一化，只做中心化
                if fit:
                    self.mean[k] = a.mean(0)
                    self.std[k] = np.ones(a.shape[1], np.float32)
            elif fit:
                self.mean[k] = a.mean(0)
                self.std[k] = a.std(0) + 1e-6
            cols.append((a - self.mean[k]) / self.std[k])
        return np.concatenate(cols, 1).astype(np.float32)

    def fit(self, parts: dict, y: np.ndarray, gid: np.ndarray | None = None, l2: float = 1e-3,
            listwise: float = 1.0, pointwise: float = 1.0, iters: int = 400, lr: float = 0.05,
            sample: np.ndarray | None = None) -> "Head":
        """y: 1=留下 0=淘汰；gid 相同的一组用 softmax 学「组里选哪张」。sample: 只用这些行训练。"""
        X = self._x(parts, fit=True)
        y = y.astype(np.float32)
        idx = np.arange(len(y)) if sample is None else sample
        X, y = X[idx], y[idx]
        g = gid[idx] if gid is not None else None
        n, d = X.shape
        pos = max(y.mean(), 1e-3)
        wt = np.where(y > 0, 0.5 / pos, 0.5 / max(1 - pos, 1e-3)).astype(np.float32)
        # 组 -> 行号（只要有留下、并且不止一张的组）
        groups = []
        if g is not None and listwise > 0:
            order = np.argsort(g, kind="stable")
            gs = g[order]
            cuts = np.flatnonzero(np.diff(gs)) + 1
            for part in np.split(order, cuts):
                if len(part) > 1 and 0 < y[part].sum() < len(part):
                    groups.append(part)
        w = np.zeros(d, np.float32)
        b = np.float32(0)
        m1 = np.zeros(d + 1, np.float32)
        m2 = np.zeros(d + 1, np.float32)
        reg = np.full(d, l2, np.float32)
        ne = parts["E"].shape[1] if "E" in self.use else 0
        reg[:ne] *= 10  # 图像特征维度多，正则更强，防止记住具体照片
        for it in range(1, iters + 1):
            s = X @ w + b
            gw = np.zeros(d, np.float32)
            gb = 0.0
            if pointwise > 0:
                p = 1 / (1 + np.exp(-s))
                r = wt * (p - y) * pointwise / n
                gw += X.T @ r
                gb += r.sum()
            if groups:
                r = np.zeros(n, np.float32)
                for part in groups:
                    z = s[part] - s[part].max()
                    q = np.exp(z) / np.exp(z).sum()
                    t = y[part] / y[part].sum()
                    r[part] += (q - t)
                r *= listwise / len(groups)
                gw += X.T @ r
                gb += 0  # softmax 对整体平移不敏感
            gw += reg * w
            gfull = np.append(gw, gb)
            m1 = 0.9 * m1 + 0.1 * gfull
            m2 = 0.999 * m2 + 0.001 * gfull ** 2
            step = lr * (m1 / (1 - 0.9 ** it)) / (np.sqrt(m2 / (1 - 0.999 ** it)) + 1e-8)
            w -= step[:-1]
            b -= step[-1]
        self.w, self.b = w, float(b)
        self.meta.update(n=int(n), groups=len(groups), trained=time.strftime("%Y-%m-%d %H:%M:%S"))
        return self

    def score(self, parts: dict) -> np.ndarray:
        return self._x(parts) @ self.w + self.b

    def weight(self, part: str, j: int) -> float:
        """某个输入维度（按标准化后的尺度）的权重；这个头没用到该部分时返回 0。"""
        if self.w is None or part not in self.use:
            return 0.0
        off = 0
        for k in self.use:
            if k == part:
                return float(self.w[off + j])
            off += len(self.mean[k])
        return 0.0

    def save(self, path: Path):
        np.savez_compressed(path, w=self.w, b=self.b, use=np.array(self.use),
                            **{f"mean_{k}": v for k, v in self.mean.items()},
                            **{f"std_{k}": v for k, v in self.std.items()},
                            meta=json.dumps(self.meta))

    def _drop_old_prior(self) -> "Head":
        """旧版偏好头用过第三方美学分（P，以及组内相对量的第 4 维）：去掉这两处，其余学到的偏好保留。"""
        if "P" not in self.use and len(self.mean.get("R", ())) <= REL_DIMS:
            return self
        w, off = [], 0
        for k in self.use:
            n = len(self.mean[k])
            if k != "P":
                keep = REL_DIMS if k == "R" else n
                w.append(self.w[off:off + keep])
                self.mean[k], self.std[k] = self.mean[k][:keep], self.std[k][:keep]
            off += n
        self.mean.pop("P", None)
        self.std.pop("P", None)
        self.use = tuple(k for k in self.use if k != "P")
        self.w = np.concatenate(w)
        return self

    @classmethod
    def load(cls, path: Path) -> "Head":
        z = np.load(path, allow_pickle=False)
        use = tuple(str(u) for u in z["use"])
        h = cls(use=use, w=z["w"], b=float(z["b"]), meta=json.loads(str(z["meta"])))
        h.mean = {k: z[f"mean_{k}"] for k in use}
        h.std = {k: z[f"std_{k}"] for k in use}
        return h._drop_old_prior()


# ---------------------------------------------------------------- 档案

_SAFE = re.compile(r"[^\w\-]+", re.UNICODE)
_profiles_lock = threading.RLock()
_locks = {}


def profile_lock(folder: Path):
    # 切走再切回时，后台任务可能还持有同一档案的旧对象。导出方案也共用这把锁。
    with _profiles_lock:
        return _locks.setdefault(folder.resolve(), threading.RLock())


class ReadOnlyProfile(ValueError):
    def __init__(self):
        super().__init__(t("这是只读的参考档案，请先切换到你自己的档案再修改。"))


def _available(parent: Path, name: str) -> str:
    base = _SAFE.sub("_", name)
    candidate, i = base, 1
    while (parent / candidate).exists():
        candidate = f"{base}_{i}"
        i += 1
    return candidate


def _write_json(path: Path, data: dict):
    tmp = path.with_suffix(".tmp")
    write_text(tmp, path, json.dumps(data, ensure_ascii=False, indent=2))


class Profile:
    """一个人的偏好档案：反馈日志 + 选片偏好头的版本 + 多套调色风格。"""

    def __init__(self, root: Path, name: str):
        self.name = name
        root = Path(root)
        with _profiles_lock:
            root.mkdir(parents=True, exist_ok=True)
            # 显示名不变。先找旧档案，只有新档案才分配带序号的目录。
            self.dir = next((d for d, n in _profiles(root) if n == name), None)
            if self.dir is None:
                self.dir = root / _available(root, name or "default")
                self.dir.mkdir()
            self.events = self.dir / "events.jsonl"
            self.settings_path = self.dir / "settings.json"
            self.lock = profile_lock(self.dir)
            new = not self.settings_path.exists()
            if new or not self.settings.get("read_only"):
                for folder in ("heads", "styles", "slots"):
                    (self.dir / folder).mkdir(exist_ok=True)
            if new:
                _write_json(self.settings_path, dict(name=name, learning=True, two_layer_presets=True,
                                                    experience=None, active_style="默认", read_only=False,
                                                    created=time.strftime("%Y-%m-%d %H:%M:%S")))

    @classmethod
    def create(cls, root: Path, name: str):
        with _profiles_lock:
            taken = set(list_profiles(root))
            shown = {label for _, label in profile_labels(root)}
            base, i = name, 1
            while name in taken or name in shown:
                name = f"{base}（{i}）"
                i += 1
            p = cls(root, name)
            if name != base and base not in shown:       # 只是和别人改名前的内部名字撞了：显示的还是想要的名字
                p.update_settings(label=base)
            return p

    # 显示的名字和头像。项目、学到的东西都按 name 认人，所以改名只改显示的名字，name 永远不变
    @property
    def label(self) -> str:
        return self.settings.get("label") or self.name

    def rename(self, root: Path, label: str):
        label = " ".join(str(label).split())[:30]
        if not label:
            raise ValueError(t("名字不能为空"))
        with _profiles_lock:
            if any(shown == label and name != self.name for name, shown in profile_labels(root)):
                raise ValueError(t("已经有叫「{name}」的用户了", name=label))
            self.update_settings(label=label)

    def set_avatar(self, data: bytes | None):
        """头像缩成 256 的小方图存在档案里，不留原图和拍摄信息；分享档案时不带。data 为空就去掉头像。"""
        import io
        from PIL import Image, ImageOps
        from . import imageio  # noqa: F401  （让 HEIC 也能打开）
        path = self.dir / "avatar.jpg"
        with self.lock:
            self.require_writable()
            if not data:
                path.unlink(missing_ok=True)
                return
            try:
                with Image.open(io.BytesIO(data)) as im:
                    im.draft("RGB", (512, 512))
                    im = ImageOps.exif_transpose(im)
                    if im.mode in ("RGBA", "LA", "P"):
                        im = im.convert("RGBA")
                        im = Image.alpha_composite(Image.new("RGBA", im.size, "white"), im)
                    im = ImageOps.fit(im.convert("RGB"), (256, 256), Image.LANCZOS, centering=(.5, .4))
            except Exception:
                raise ValueError(t("这个文件不是能打开的图片，换一张试试。")) from None
            tmp = path.with_suffix(".tmp")
            im.save(tmp, "JPEG", quality=90)
            tmp.replace(path)

    # 「本色」偏好档位
    def slot_dir(self, slot: str | None = None) -> Path:
        s = slot or self.settings.get("active_style") or "默认"
        d = self.dir / "slots" / (_SAFE.sub("_", s) or "默认")
        if not d.exists() and not self.settings.get("read_only"):
            d.mkdir(parents=True, exist_ok=True)
        return d

    def slots(self) -> list[str]:
        current = self.slot_dir().name
        return sorted({current} | {p.name for p in (self.dir / "slots").glob("*") if p.is_dir()})

    def new_slot(self, name: str | None = None) -> str:
        """「重新开始」：新建一个空的档位并切换过去，旧档位原样保留，随时可以切回。"""
        with self.lock:
            self.require_writable()
            self.slot_dir()  # 原档位即使还没学过，也要保留
            # 日期单独算：英文系统的 strftime 不认格式里的中文，会直接报错
            n = _available(self.dir / "slots", name or t("新的开始%Y-%m-%d").replace("%Y-%m-%d", time.strftime("%Y-%m-%d")))
            self.slot_dir(n)
            self.update_settings(active_style=n)
            self.log("settings", active_style=n)
            return n

    def use_slot(self, name: str):
        with self.lock:
            self.require_writable()
            name = _SAFE.sub("_", name)
            if name not in self.slots():
                raise KeyError(name)
            self.update_settings(active_style=name)

    def rename_slot(self, name: str, label: str):
        """只改显示的名字，文件夹不动：正在用这个档位的后台任务不受影响。"""
        label = " ".join(str(label).split())[:30]
        with self.lock:
            labels = dict(self.require_writable().get("slot_labels") or {})
            if name not in self.slots():
                raise KeyError(name)
            if not label:
                raise ValueError(t("名字不能为空"))
            if any(labels.get(n, n) == label for n in self.slots() if n != name):
                raise ValueError(t("已经有叫「{name}」的档位了", name=label))
            self.update_settings(slot_labels={**labels, name: label})

    def delete_slot(self, name: str):
        """删掉一个档位和它学到的东西。至少留一个；删的是正在用的，就换到「默认」或剩下的第一个。"""
        import shutil
        with self.lock:
            s = self.require_writable()
            rest = [n for n in self.slots() if n != name]
            if len(rest) == len(self.slots()):
                raise KeyError(name)
            if not rest:
                raise ValueError(t("至少要留一个档位"))
            labels = {k: v for k, v in (s.get("slot_labels") or {}).items() if k != name}
            active = s["active_style"]
            if active == name:
                active = "默认" if "默认" in rest else rest[0]
            shutil.rmtree(self.dir / "slots" / name)
            (self.dir / "color" / f"{name}.json").unlink(missing_ok=True)
            self.update_settings(active_style=active, slot_labels=labels)

    # 设置
    @property
    def settings(self) -> dict:
        with self.lock:
            s = json.loads(self.settings_path.read_text("utf-8"))
            # 旧档位的设置里可能带全角括号，磁盘上一直用下划线。
            s["active_style"] = _SAFE.sub("_", s.get("active_style") or "默认")
            return s

    def require_writable(self) -> dict:
        s = self.settings
        if s.get("read_only"):
            raise ReadOnlyProfile()
        return s

    def update_settings(self, **changes) -> dict:
        with self.lock:
            s = self.require_writable()
            s.update(changes)
            _write_json(self.settings_path, s)
            return s

    def save_settings(self, s: dict):
        self.update_settings(**s)

    # 反馈事件（只追加）
    def log(self, kind: str, **data):
        """kind: keep / reject / add(用户把漏选的加回) / remove(用户去掉推荐) / pick_in_group / ab / slider ..."""
        with self.lock:
            s = self.settings
            if s.get("read_only") or (not s.get("learning", True) and kind != "settings"):
                return  # 浏览、选片和导出时的附带记录不写入参考档案
            rec = dict(t=time.strftime("%Y-%m-%d %H:%M:%S"), kind=kind, **data)
            with self.events.open("a+b") as f:
                # 上次没写完就断电的话，最后半行单独留着，别把新的一条接在它后面
                if f.tell() and (f.seek(-1, 2), f.read(1))[1] != b"\n":
                    f.write(b"\n")
                f.write((json.dumps(rec, ensure_ascii=False) + "\n").encode("utf-8"))

    def read_events(self) -> list[dict]:
        with self.lock:
            if not self.events.exists():
                return []
            data = self.events.read_text("utf-8", errors="replace")
        out = []
        for line in data.split("\n"):
            if line.strip():
                try:
                    rec = json.loads(line)
                except ValueError:         # 写了一半的行跳过，其他记录照常用
                    continue
                if isinstance(rec, dict) and "kind" in rec and str(rec.get("shot", 0)).isdigit():
                    out.append(rec)
        return out

    # 偏好头版本：新版本只在不比旧版本差时才启用
    def save_head(self, head: Head, score: float | None = None, activate: bool | None = None) -> Path:
        """保存一个新版本。activate=None 时：分数不比当前版本差才启用。"""
        with self.lock:
            self.require_writable()
            stamp = time.strftime("%Y%m%d-%H%M%S")
            p = self.dir / "heads" / f"head-{stamp}-{uuid.uuid4().hex}.npz"
            head.meta["holdout"] = score
            with p.open("xb") as f:
                head.save(f)
            cur = self.current_head_meta()
            if cur is None and (p.parent / "current.json").exists():
                keep_broken(p.parent / "current.json")
            if activate is None:
                old = cur.get("holdout") if cur else None
                activate = old is None or score is None or score >= old - 1e-9
            if activate:
                history = self._history(cur) + [cur["file"]] if cur else []
                _write_json(p.parent / "current.json", dict(file=p.name, holdout=score, history=history))
            return p

    def current_head_meta(self) -> dict | None:
        with self.lock:
            try:
                m = json.loads((self.dir / "heads" / "current.json").read_text("utf-8"))
                # 文件坏了就当作还没学过：导入和选片照常，按默认的来
                return m if isinstance(m, dict) and (self.dir / "heads" / str(m["file"])).is_file() else None
            except (FileNotFoundError, ValueError, KeyError):
                return None

    def _history(self, cur: dict) -> list[str]:
        # 新版本只回退到真正启用过的模型。旧档案没有记录，沿用原来的时间顺序。
        if "history" in cur:
            return cur["history"]
        return sorted(p.name for p in (self.dir / "heads").glob("head-*.npz") if p.name < cur["file"])

    def current_head(self) -> Head | None:
        m = self.current_head_meta()
        try:
            return Head.load(self.dir / "heads" / m["file"]) if m else None
        except (ValueError, KeyError, TypeError, EOFError, zipfile.BadZipFile) as e:
            from . import feedback
            feedback.note(e, "head")
            return None

    def damaged(self) -> bool:
        """选片偏好的文件在，但读不出来。"""
        return (self.dir / "heads" / "current.json").exists() and self.current_head() is None

    def rollback(self) -> str | None:
        """回到上一个版本的偏好头。"""
        with self.lock:
            self.require_writable()
            cur = self.current_head_meta()
            history = self._history(cur) if cur else []
            if not history:
                return None
            heads = self.dir / "heads"
            prev = {p.name: p for p in heads.glob("head-*.npz")}[history.pop()]
            score = Head.load(prev).meta.get("holdout")
            _write_json(heads / "current.json", dict(file=prev.name, holdout=score, history=history))
            return prev.name


def _profiles(root: Path):
    for path in Path(root).glob("*/settings.json"):
        try:
            with profile_lock(path.parent):
                name = json.loads(path.read_text("utf-8"))["name"]
        except (ValueError, KeyError, TypeError):
            # 单个档案的设置不完整时，保留原目录，其他档案仍可使用。
            continue
        if isinstance(name, str):
            yield path.parent, name


def profile_labels(root: Path) -> list[tuple[str, str]]:
    """每个档案的（内部名字，显示的名字）。"""
    return [(u["name"], u["label"]) for u in list_users(root)]


def list_users(root: Path) -> list[dict]:
    out = []
    with _profiles_lock:
        for folder, name in _profiles(root):
            s = json.loads((folder / "settings.json").read_text("utf-8"))
            try:
                stamp = str((folder / "avatar.jpg").stat().st_mtime_ns)
            except OSError:
                stamp = ""
            out.append(dict(name=name, label=s.get("label") or name, avatar=stamp))
    return sorted(out, key=lambda u: u["label"])


def avatar_file(root: Path, name: str) -> Path | None:
    with _profiles_lock:
        path = next((d / "avatar.jpg" for d, n in _profiles(root) if n == name), None)
    return path if path and path.is_file() else None


def list_profiles(root: Path) -> list[str]:
    with _profiles_lock:
        return sorted(name for _, name in _profiles(root))


def remember_profile(data: Path, name: str):
    """记住正在用的档案，下次打开还是它：项目按档案分开显示，换回默认档案会像项目丢了。"""
    try:
        _write_json(Path(data) / "last_profile.json", {"profile": name})
    except OSError:
        pass                                  # 记不住不影响使用


def last_profile(data: Path, root: Path) -> str:
    try:
        name = json.loads((Path(data) / "last_profile.json").read_text("utf-8"))["profile"]
    except (OSError, ValueError, KeyError, TypeError):
        return "default"
    return name if Path(root).exists() and name in list_profiles(root) else "default"
