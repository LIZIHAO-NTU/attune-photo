"""路径与运行配置。库代码里不写死任何个人路径。"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path


def default_data_dir() -> Path:
    env = os.environ.get("PHOTOASSIST_DATA")
    if env:
        return Path(env)
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "AttunePhoto"
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/.local/share")
    return Path(base) / "AttunePhoto"


@dataclass
class Config:
    data: Path
    model: Path | None = None      # 图像特征模型 (ONNX)
    accel: Path | None = None      # 可选：额外的 onnxruntime 目录（如 DirectML 版）
    cpu: bool = False              # 强制 CPU

    @classmethod
    def load(cls, data: str | os.PathLike | None = None, model=None, accel=None, cpu=False) -> "Config":
        import json
        d = Path(data) if data else default_data_dir()
        d.mkdir(parents=True, exist_ok=True)
        saved_p = d / "config.json"
        saved = json.loads(saved_p.read_text("utf-8")) if saved_p.exists() else {}
        m = model or os.environ.get("PHOTOASSIST_MODEL") or saved.get("model")
        a = accel or os.environ.get("PHOTOASSIST_ACCEL") or saved.get("accel")
        if (model or accel) and (str(model or saved.get("model")) != saved.get("model")
                                 or str(accel or saved.get("accel")) != saved.get("accel")):
            # 记住上次指定的模型 / 加速目录，下次不用再写
            saved.update({k: str(v) for k, v in (("model", model), ("accel", accel)) if v})
            saved_p.write_text(json.dumps(saved, ensure_ascii=False, indent=2), "utf-8")
        return cls(d, Path(m) if m else None, Path(a) if a else None, cpu)

    @property
    def catalog(self) -> Path:
        return self.data / "catalog.sqlite"

    @property
    def profiles(self) -> Path:
        p = self.data / "profiles"
        p.mkdir(exist_ok=True)
        return p

    @property
    def reports(self) -> Path:
        p = self.data / "reports"
        p.mkdir(exist_ok=True)
        return p
