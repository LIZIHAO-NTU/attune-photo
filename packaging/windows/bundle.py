"""收集发行文件，构建前后都检查一次打包限制。"""
import os
import re
import sys
import tempfile
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB = ("index.html", "app.css", "app.js", "masks.js", "heal.js", "icon.svg")
PROXY_TOOLS = """proxy_tools (http://github.com/jtushman/proxy_tools), by Jonathan Tushman.
The package declares the MIT License but ships no license file. The standard text of that license:

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated
documentation files (the "Software"), to deal in the Software without restriction, including without limitation the
rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit
persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the
Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE
WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR
COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
"""
DIRECTML = os.environ.get("ATTUNE_BUILD_DIRECTML") == "1"


def excluded(name, directml=DIRECTML):
    name = Path(name).name.lower()
    return (name.startswith("opencv_videoio_ffmpeg") and name.endswith(".dll")
            or name.endswith((".onnx", ".onnx.data", ".safetensors", ".pth", ".pt"))
            or (not directml and name in ("directml.dll", "onnxruntime_providers_dml.dll", "directml.enabled")))


def license_files(package):
    dist = metadata.distribution(package)
    found = []
    for entry in dist.files or ():
        # wheel 的 licenses 目录还可能包含 dragon4_LICENSE.txt 等带前缀的正文。
        if ("licenses" in entry.parts or
                entry.name.lower().startswith(("license", "copying", "notice", "thirdpartynotices"))):
            dest = Path("licenses") / package / entry.parent
            found.append((str(dist.locate_file(entry)), str(dest)))
    if not found:
        raise RuntimeError(f"找不到 {package} 的许可证，请检查安装的 wheel。")
    return found


def python_license():
    base = Path(sys.base_prefix)
    for p in (base / "LICENSE.txt", base / "lib" / f"python{sys.version_info[0]}.{sys.version_info[1]}" / "LICENSE.txt"):
        if p.is_file():
            return p
    raise RuntimeError("找不到 Python 的 LICENSE.txt。")


def runtime_package(directml, providers):
    expected = "onnxruntime-directml" if directml else "onnxruntime"
    packages = ("onnxruntime", "onnxruntime-directml", "onnxruntime-gpu")
    installed = [name for name in packages if any(metadata.distributions(name=name))]
    if installed != [expected]:
        raise RuntimeError(f"本次构建需要单独使用 {expected}，请检查构建环境，不要混装推理库。")
    if "CPUExecutionProvider" not in providers:
        raise RuntimeError("当前 onnxruntime 缺少 CPU 支持。")
    if directml != ("DmlExecutionProvider" in providers):
        raise RuntimeError("构建选项与当前环境的 DirectML 支持不一致。")
    return expected


def collect_data(work):
    import onnxruntime
    import rawpy

    runtime = runtime_package(DIRECTML, onnxruntime.get_available_providers())
    if any(rawpy.flags.get("DEMOSAIC_PACK_" + pack) is not False for pack in ("GPL2", "GPL3")):
        raise RuntimeError("无法确认 LibRaw 已关闭 GPL 去马赛克算法。")

    files = [(str(ROOT / name), ".") for name in ("LICENSE", "THIRD_PARTY_NOTICES.md")]
    files += [(str(p), "attune/web/i18n") for p in (ROOT / "attune/web/i18n").glob("*.json")]
    files += [(str(ROOT / "attune/web" / name), "attune/web") for name in WEB]
    files.append((str(python_license()), "licenses/Python"))
    for package in ("numpy", "pillow", "opencv-python", "rawpy", runtime, "packaging", "protobuf"):
        files.extend(license_files(package))
    # 可选依赖和桌面窗口用到的包：装了就一起带上许可证
    for package in ("pillow-heif", "certifi", "pywebview", "pythonnet", "clr_loader", "cffi", "pycparser", "bottle",
                    "typing_extensions"):
        if any(metadata.distributions(name=package)):
            files.extend(license_files(package))
    if any(metadata.distributions(name="proxy_tools")):  # 这个包没附许可证正文，只在说明里写了 MIT
        note = Path(work) / "proxy_tools-LICENSE.txt"
        note.write_text(PROXY_TOOLS, encoding="utf-8")
        files.append((str(note), "licenses/proxy_tools"))
    if DIRECTML:
        marker = Path(work) / "directml.enabled"
        marker.write_text(runtime, encoding="utf-8")
        files.append((str(marker), "."))
    if not any(Path(src).name == "LICENSE.LibRaw" for src, _ in files):
        raise RuntimeError("rawpy 缺少 LICENSE.LibRaw，请检查对应版本的许可证。")
    version = ".".join(map(str, rawpy.libraw_version))
    tree = version
    if "+libraw" in rawpy.__version__:                     # 我们自己编译的：源码是编译流程里固定的那个提交
        flow = (ROOT / ".github/workflows/rawpy.yml").read_text(encoding="utf-8")
        tree = re.search(r"LIBRAW_COMMIT: ([0-9a-f]{40})", flow)[1]
    source = Path(work) / "LibRaw-source.txt"
    source.write_text(f"LibRaw {version} 对应源码\nhttps://github.com/LibRaw/LibRaw/tree/{tree}\n",
                      encoding="utf-8")
    files.append((str(source), "licenses/rawpy"))
    return files


def verify(folder):
    import filecmp
    import rawpy

    folder = Path(folder)
    for path in folder.rglob("*"):
        if path.is_file() and excluded(path.name):
            raise RuntimeError(f"发行目录包含不应随附的文件：{path}")
    base = folder / "_internal"
    if not (folder / "AttunePhoto.exe").is_file():
        raise RuntimeError("发行目录缺少 AttunePhoto.exe。")
    with tempfile.TemporaryDirectory() as work:
        for src, dest in collect_data(work):
            path = base / dest / Path(src).name
            if not path.is_file() or not filecmp.cmp(src, path, shallow=False):
                raise RuntimeError(f"发行文件缺失或与原件不一致：{path}")
    original = Path(rawpy.__file__).with_name("raw_r.dll")
    dlls = list(folder.rglob("raw_r.dll"))
    if len(dlls) != 1 or not filecmp.cmp(original, dlls[0], shallow=False):
        raise RuntimeError("发行目录必须有且只有一个未修改的 raw_r.dll。")


if __name__ == "__main__":
    verify(sys.argv[1])
