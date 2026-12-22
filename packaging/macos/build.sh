#!/bin/bash
# 在 macOS（Apple 芯片）上生成 dist/macos/AttunePhoto.app 和 AttunePhoto-<版本>-mac-arm64.dmg。
# 用法：bash packaging/macos/build.sh [python]   （环境里要有项目依赖、pillow-heif、certifi 和 PyInstaller 6）
set -euo pipefail
PY="${1:-python3}"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"

"$PY" -c "import sys, platform; sys.exit(0 if sys.platform == 'darwin' and platform.machine() == 'arm64' else 1)" \
  || { echo "need macOS on Apple silicon (arm64)"; exit 1; }
VERSION="$("$PY" -c "import attune; print(attune.__version__)")"

"$PY" packaging/macos/attune_mac.py --self-test
"$PY" -m PyInstaller --clean --noconfirm --distpath dist/macos --workpath build/macos packaging/macos/AttunePhoto.spec

APP="dist/macos/AttunePhoto.app"
for f in "$APP"/Contents/Resources/LICENSE "$APP"/Contents/Resources/THIRD_PARTY_NOTICES.md; do
  [ -f "$f" ] || [ -f "${f/Resources/Frameworks}" ] || { echo "missing $f"; exit 1; }
done
if find "$APP" -name '*.onnx' | grep -q .; then echo "model files must not be bundled"; exit 1; fi

# 随附的库不能要求比 AttunePhoto.spec 里写的更新的 macOS，否则旧一点的系统打不开
NEED="$(find "$APP" -type f \( -name '*.so' -o -name '*.dylib' -o -path '*/MacOS/*' \) -print0 | { xargs -0 -n1 otool -l 2>/dev/null || true; } | awk '$1=="minos"{print $2}' | sort -V | tail -1)"
echo "highest macOS version needed by bundled libraries: $NEED"
[ -n "$NEED" ] && [ "${NEED%%.*}" -le 14 ] || { echo "bundled libraries need macOS $NEED"; exit 1; }

# 没有 Apple 开发者证书：整个 .app 做一次临时签名（Apple 芯片上不签名的程序根本不能运行）
codesign --force --deep --sign - "$APP"
codesign --verify --deep --strict "$APP"
"$APP/Contents/MacOS/AttunePhoto" --self-test

DMG="dist/macos/AttunePhoto-$VERSION-mac-arm64.dmg"
STAGE="$(mktemp -d)"
cp -R "$APP" "$STAGE/"
ln -s /Applications "$STAGE/Applications"
rm -f "$DMG"
hdiutil create -volname "Attune Photo $VERSION" -srcfolder "$STAGE" -ov -format UDZO "$DMG"
rm -rf "$STAGE"
shasum -a 256 "$DMG"
echo "built $DMG"
