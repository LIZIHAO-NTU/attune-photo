"""由两个 SVG 源文件生成各平台的图标。换图标时：替换 assets/icon 里的 SVG，再运行 python tools/make_icons.py。

  assets/icon/icon.svg        标准版（48 像素及以上）
  assets/icon/icon-small.svg  小尺寸版（32 像素及以下，中缝更宽）
生成：assets/icon/attune.ico（Windows）、assets/icon/attune.icns（Mac）、attune/web/icon.svg（界面和标签页）

用本机的 Edge 或 Chrome 把 SVG 画成图片，不增加依赖。两个 SVG 的画布都是 1024，圆角底板四周各留 64。
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "assets" / "icon"
BROWSERS = [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"]
FULL, TIGHT = 'viewBox="0 0 1024 1024"', 'viewBox="64 64 896 896"'


def render(svg: Path, tmp: Path) -> Image.Image:
    exe = next((b for b in BROWSERS if Path(b).exists()), None) or shutil.which("chromium") or shutil.which("google-chrome")
    if not exe:
        sys.exit("需要安装 Edge 或 Chrome 才能生成图标")
    page, png = tmp / f"{svg.stem}.html", tmp / f"{svg.stem}.png"
    page.write_text('<!doctype html><meta charset="utf-8"><style>body{margin:0}svg{display:block;width:1024px;height:1024px}</style>'
                    + svg.read_text("utf-8"), "utf-8")
    subprocess.run([exe, "--headless", "--disable-gpu", "--no-first-run", "--hide-scrollbars", "--force-device-scale-factor=1",
                    f"--user-data-dir={tmp / 'profile'}", "--default-background-color=00000000", "--window-size=1024,1024",
                    f"--screenshot={png}", page.as_uri()], check=True, timeout=60, capture_output=True)
    im = Image.open(png).convert("RGBA")
    if im.size != (1024, 1024) or im.getpixel((0, 0))[3] != 0:
        sys.exit("图标渲染不对：尺寸应为 1024，四角应透明")
    return im


def main():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        big, small = render(SRC / "icon.svg", Path(t)), render(SRC / "icon-small.svg", Path(t))
    crop = lambda im: im.crop((64, 64, 960, 960))          # Windows 图标贴边，Mac 保留留白
    ims = [crop(small if n <= 32 else big).resize((n, n), Image.Resampling.LANCZOS)
           for n in (16, 20, 24, 32, 40, 48, 64, 128, 256)]
    ims[-1].save(SRC / "attune.ico", sizes=[i.size for i in ims], append_images=ims[:-1])
    big.save(SRC / "attune.icns")
    s = (SRC / "icon-small.svg").read_text("utf-8")
    if s.count(FULL) != 1:
        sys.exit("icon-small.svg 的画布应为 1024")
    (ROOT / "attune" / "web" / "icon.svg").write_text(s.replace(FULL, TIGHT), "utf-8", newline="\n")
    print("已生成 attune.ico、attune.icns、attune/web/icon.svg")


if __name__ == "__main__":
    main()
