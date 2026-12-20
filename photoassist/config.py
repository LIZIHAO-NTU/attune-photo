"""路径与运行配置。库代码里不写死任何个人路径。"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def default_data_dir() -> Path:
    env = os.environ.get("PHOTOASSIST_DATA")
    if env:
        return Path(env)
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/.local/share")
    return Path(base) / "photoassist"


@dataclass
class Config:
    data: Path
    model: Path | None = None      # 图像特征 / 通用先验模型 (ONNX)
    accel: Path | None = None      # 可选：额外的 onnxruntime 目录（如 DirectML 版）
    cpu: bool = False              # 强制 CPU

    @classmethod
    def load(cls, data: str | os.PathLike | None = None, model=None, accel=None, cpu=False) -> "Config":
        d = Path(data) if data else default_data_dir()
        d.mkdir(parents=True, exist_ok=True)
        m = model or os.environ.get("PHOTOASSIST_MODEL")
        a = accel or os.environ.get("PHOTOASSIST_ACCEL")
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
