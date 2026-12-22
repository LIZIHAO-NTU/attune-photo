"""分享：单个风格用「分享码」，整份档案用「档案文件」。两者分开，不混用。

- 风格分享码：一串短字符（PA1- 开头），只包含风格的参数，不含任何照片。
  LUT 风格数据太大，不能做成短码，只能用文件分享。
- 档案文件（.paprofile，本质是 zip）：包含选片偏好、构图偏好、「本色」偏好档位和自定义风格；
  **不包含**反馈日志（那是你的操作记录，只留在本机）和任何照片。
- 导入别人的风格 → 变成你的一个新风格；和已有风格重名时先问你：另起一个名字，
  还是替换你自己的同名风格（内置风格不能替换）。导入别人的档案 → 变成一份只读的「参考档案」。
"""
from __future__ import annotations

import base64
import io
import json
import re
import zipfile
import zlib
from pathlib import Path

from .i18n import source, t
from .prefs import Profile, _SAFE
from .styles import Style, clean_base

CODE_PREFIX = "PA1-"
PROFILE_EXT = ".paprofile"


# ---------------------------------------------------------------- 风格分享码

def style_code(style: Style) -> str:
    if style.lut is not None:
        raise ValueError(t("LUT 风格的数据太大，不能做成分享码，请用文件分享"))
    payload = json.dumps(dict(dict(n=style.name, o=style.ops, s=style.source, a=style.approx), **({"b": style.base} if style.base else {})),
                         ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return CODE_PREFIX + base64.urlsafe_b64encode(zlib.compress(payload, 9)).decode().rstrip("=")


def style_from_code(code: str) -> Style:
    code = re.sub(r"\s+", "", code)
    if not code.startswith(CODE_PREFIX):
        raise ValueError(t("这不是有效的风格分享码"))
    raw = code[len(CODE_PREFIX):]
    try:
        d = json.loads(zlib.decompress(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))))
    except Exception as e:
        raise ValueError(t("分享码不完整或已损坏")) from e
    if not isinstance(d.get("o"), dict):
        raise ValueError(t("分享码内容不对"))
    return Style(str(d.get("n", t("分享的风格")))[:40], source="shared", ops=d["o"], approx=bool(d.get("a")), base=clean_base(d.get("b")),
                 note=source("通过分享码导入"))


def _builtin_names() -> set[str]:
    from .styles import BUILTIN, RENAMED
    return {s.name for s in BUILTIN} | {"本色", *RENAMED}


def _own_file(profile: Profile, name: str) -> Path | None:
    """这个档案里叫这个名字的风格文件（删掉/隐藏的也算，名字被占着）。"""
    p = profile.dir / "styles" / f"{_SAFE.sub('_', name)}.json"
    return p if p.exists() else None


def name_conflict(profile: Profile, name: str) -> str | None:
    """名字和谁重了：'builtin'（内置风格，不能覆盖）、'mine'（自己的风格，可以覆盖）或 None。"""
    if name in _builtin_names():
        return "builtin"
    p = _own_file(profile, name)
    if p is None:
        return None
    return None if json.loads(p.read_text("utf-8")).get("hidden") else "mine"


def free_name(profile: Profile, base: str) -> str:
    """不和任何风格重名的名字：重名就加（1）（2）。"""
    name, i = base, 1
    while name in _builtin_names() or _own_file(profile, name):
        name = f"{base}（{i}）"
        i += 1
    return name


def save_style(profile: Profile, style: Style, overwrite: bool = False) -> str:
    """存成这个档案的一个风格。默认重名就加（1）（2），从不覆盖；
    overwrite=True 时用新内容替换自己的同名风格（内置风格永远不能被替换）。"""
    import numpy as np
    with profile.lock:
        profile.require_writable()
        if not (overwrite and name_conflict(profile, style.name) == "mine"):
            style.name = free_name(profile, style.name)
        stem = _SAFE.sub("_", style.name)
        (profile.dir / "styles" / f"{stem}.json").write_text(style.to_json(), "utf-8")
        lut = profile.dir / "styles" / f"{stem}.lut.npy"
        if style.lut is not None:
            np.save(lut, style.lut)
        elif lut.exists():
            lut.unlink()
    return style.name


def load_styles(profile: Profile) -> list[Style]:
    import numpy as np
    out = []
    for p in sorted((profile.dir / "styles").glob("*.json")):
        d = json.loads(p.read_text("utf-8"))
        lut_p = p.with_name(p.stem + ".lut.npy")
        out.append(Style(d["name"], d.get("source", ""), d.get("note", ""), d.get("ops", {}),
                         np.load(lut_p) if lut_p.exists() else None, d.get("approx", False), d.get("base"), bool(d.get("hidden"))))
    return out


def hide_style(profile: Profile, name: str) -> None:
    """删除自己的风格：只是不再列出，已经用了它的照片照旧。"""
    with profile.lock:
        profile.require_writable()
        for p in (profile.dir / "styles").glob("*.json"):
            d = json.loads(p.read_text("utf-8"))
            if d["name"] == name:
                p.write_text(json.dumps(dict(d, hidden=True), ensure_ascii=False), "utf-8")
                return
    raise KeyError(name)


# ---------------------------------------------------------------- 档案文件

_EXPORT_SKIP = {"events.jsonl"}
# 分享整份档案时只打包这些（白名单）：偏好模型、本色档位、风格、构图偏好。
# 操作记录、导出方案（含私人文件夹、作者）、其他任何文件都不进包。
_SHARE_GLOBS = ("heads/current.json", "heads/head-*.npz", "slots/*/*.npz", "slots/*/*.json",
                "styles/*.json", "styles/*.lut.npy", "compose.json")
_SHARE_SETTINGS = ("active_style", "slot_labels", "two_layer_presets")
_PRIVATE_META = ("migrated_from",)


def _clean_head(p: Path) -> bytes:
    """模型元数据里去掉本地路径（例如迁移时的原片文件夹）。"""
    from .prefs import Head
    h = Head.load(p)
    h.meta = {k: v for k, v in h.meta.items()
              if k not in _PRIVATE_META and not (isinstance(v, str) and (":\\" in v or v.startswith(("/", "\\\\"))))}
    out = io.BytesIO()
    h.save(out)
    return out.getvalue()


def export_profile(profile: Profile) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        s = dict(profile.settings)
        manifest = dict(format=1, name=profile.label, slots=profile.slots())
        z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False))
        z.writestr("settings.json", json.dumps({k: s[k] for k in _SHARE_SETTINGS if k in s}, ensure_ascii=False))
        files = sorted({p for g in _SHARE_GLOBS for p in profile.dir.glob(g) if p.is_file()})
        for p in files:
            rel = p.relative_to(profile.dir).as_posix()
            if rel.startswith("heads/head-"):
                z.writestr(rel, _clean_head(p))
            else:
                z.write(p, rel)
    return buf.getvalue()


def import_profile(data: bytes, root: Path) -> Profile:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = z.namelist()
        if "manifest.json" not in names:
            raise ValueError(t("这不是有效的档案文件"))
        man = json.loads(z.read("manifest.json"))
        src = json.loads(z.read("settings.json")) if "settings.json" in names else {}
        prof = Profile.create(root, t("{n}（参考）", n=man.get('name', t("分享的档案"))))
        try:
            _unpack(z, names, prof)
        except Exception:
            import shutil
            shutil.rmtree(prof.dir, ignore_errors=True)      # 导入失败不留半成品
            raise
        changes = {k: src[k] for k in _SHARE_SETTINGS if k in src}
        prof.update_settings(read_only=True, learning=False, imported_from=man.get("name"), **changes)
        return prof


def _unpack(z, names, prof):
    for n in names:
            if n in ("manifest.json", "settings.json") or n.endswith("/") or n.split("/")[-1] in _EXPORT_SKIP:
                continue
            target = (prof.dir / n).resolve()
            if prof.dir.resolve() not in target.parents:        # 防止压缩包里的路径跳出档案目录
                raise ValueError(t("档案文件里有不安全的路径"))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(z.read(n))
