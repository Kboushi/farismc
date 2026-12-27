#!/bin/zsh
set -euo pipefail

export PATH="$HOME/.local/bin:$PATH"

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP_NAME="FarisMC"
BUNDLE_ID="com.farismc.app"
VERSION="$(sed -n 's/^version = "\([^"]*\)".*/\1/p' "$ROOT/pyproject.toml" | head -1)"
VERSION="${VERSION:-0.3.0}"
ARCH="$(uname -m)"
DIST="$ROOT/dist"
BUILD="$ROOT/build"
ICON_SRC="$ROOT/src/farismc/assets/icon.png"
ICONSET="$BUILD/icon.iconset"
ICON="$BUILD/icon.icns"
STAGE="$BUILD/dmg"
RW_DMG="$BUILD/$APP_NAME-rw.dmg"
BG_DIR="$BUILD/dmg_bg"
DMG="$DIST/$APP_NAME-$VERSION-$ARCH.dmg"

for tool in uv sips iconutil tiffutil hdiutil codesign osascript /usr/libexec/PlistBuddy; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    echo "缺少工具：$tool" >&2
    exit 1
  fi
done

if [ -d "/Volumes/$APP_NAME" ]; then
  echo "检测到 /Volumes/$APP_NAME 已挂载，请先推出它再重新运行。" >&2
  exit 1
fi

echo "==> 清理旧构建产物"
rm -rf "$ICONSET" "$ICON" "$STAGE" "$BUILD/pyinstaller" "$BG_DIR"
rm -rf "$DIST/$APP_NAME.app" "$RW_DMG"
rm -f "$DMG"
mkdir -p "$ICONSET" "$DIST" "$STAGE/.background"

echo "==> 生成应用图标 icon.icns"
for size in 16 32 128 256 512; do
  sips -z "$size" "$size" "$ICON_SRC" --out "$ICONSET/icon_${size}x${size}.png" >/dev/null
  sips -z "$((size * 2))" "$((size * 2))" "$ICON_SRC" --out "$ICONSET/icon_${size}x${size}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "$ICON"

echo "==> 用 PyInstaller 构建独立的 $APP_NAME.app"
cd "$ROOT"
BUNDLED_EXT="$BUILD/bundled_extensions"
BUNDLED_EX="$BUILD/bundled_examples"
rm -rf "$BUNDLED_EXT" "$BUNDLED_EX"
mkdir -p "$BUNDLED_EXT" "$BUNDLED_EX"
cp "$ROOT/extensions/macos_voice.py" "$ROOT/extensions/sing_voice.py" "$ROOT/extensions/neural_voice.py" "$BUNDLED_EXT/"
cp "$ROOT"/examples/*.fmc "$ROOT"/examples/*.lrc "$ROOT"/examples/*.md "$BUNDLED_EX/"
uv run --with pyinstaller pyinstaller \
  --noconfirm --clean --windowed \
  --name "$APP_NAME" \
  --icon "$ICON" \
  --paths "$ROOT/src" \
  --add-data "$ROOT/src/farismc/assets:farismc/assets" \
  --add-data "${BUNDLED_EXT}:farismc/assets/extensions" \
  --add-data "${BUNDLED_EX}:farismc/assets/examples" \
  --collect-all _sounddevice_data \
  --collect-all pyworld \
  --collect-all pedalboard \
  --hidden-import pkg_resources \
  --hidden-import _sounddevice \
  --hidden-import sounddevice \
  --hidden-import aalink \
  --hidden-import pedalboard_native \
  --hidden-import farismc.plugin_worker \
  --osx-bundle-identifier "$BUNDLE_ID" \
  --distpath "$DIST" \
  --workpath "$BUILD/pyinstaller/work" \
  --specpath "$BUILD/pyinstaller" \
  "$ROOT/packaging/launcher.py"
rm -rf "$BUNDLED_EXT" "$BUNDLED_EX"

APP="$DIST/$APP_NAME.app"
PLIST="$APP/Contents/Info.plist"

echo "==> 写入版本号 $VERSION 并重新签名"
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString $VERSION" "$PLIST" 2>/dev/null \
  || /usr/libexec/PlistBuddy -c "Add :CFBundleShortVersionString string $VERSION" "$PLIST"
/usr/libexec/PlistBuddy -c "Set :CFBundleVersion $VERSION" "$PLIST" 2>/dev/null \
  || /usr/libexec/PlistBuddy -c "Add :CFBundleVersion string $VERSION" "$PLIST"
/usr/libexec/PlistBuddy -c "Set :NSMicrophoneUsageDescription FarisMC 需要访问麦克风来在音频轨中录制声音。FarisMC needs microphone access to record audio tracks." "$PLIST" 2>/dev/null \
  || /usr/libexec/PlistBuddy -c "Add :NSMicrophoneUsageDescription string 'FarisMC 需要访问麦克风来在音频轨中录制声音。FarisMC needs microphone access to record audio tracks.'" "$PLIST"
codesign --force --deep -s - "$APP"
codesign --verify --deep --strict "$APP"

echo "==> 准备 DMG 内容"
cp -R "$APP" "$STAGE/$APP_NAME.app"
ln -s /Applications "$STAGE/Applications"
QT_QPA_PLATFORM=offscreen uv run python "$ROOT/packaging/make_dmg_background.py" "$BG_DIR"
tiffutil -cathidpicheck "$BG_DIR/background.png" "$BG_DIR/background@2x.png" \
  -out "$STAGE/.background/background.tiff" >/dev/null
rm -rf "$BG_DIR"

echo "==> 生成可读写 DMG 并设置 Finder 窗口布局"
hdiutil create -volname "$APP_NAME" -srcfolder "$STAGE" -ov -format UDRW -fs HFS+ "$RW_DMG" >/dev/null
MOUNT_DIR="$(hdiutil attach -noverify -noautoopen -readwrite "$RW_DMG" | tail -1 | awk -F'\t' '{print $NF}')"
if [ ! -d "$MOUNT_DIR" ]; then
  echo "挂载 DMG 失败：$MOUNT_DIR" >&2
  exit 1
fi
if ! osascript <<APPLESCRIPT
tell application "Finder"
  tell disk "$APP_NAME"
    open
    set current view of container window to icon view
    set toolbar visible of container window to false
    set statusbar visible of container window to false
    set the bounds of container window to {300, 164, 960, 612}
    set viewOptions to the icon view options of container window
    set arrangement of viewOptions to not arranged
    set icon size of viewOptions to 128
    set background picture of viewOptions to file ".background:background.tiff"
    set position of item "$APP_NAME.app" of container window to {170, 195}
    set position of item "Applications" of container window to {490, 195}
    update without registering applications
    delay 1
    close
  end tell
end tell
APPLESCRIPT
then
  hdiutil detach "$MOUNT_DIR" -force >/dev/null 2>&1 || true
  echo "设置 Finder 窗口布局失败（需要允许终端/当前程序控制 Finder）。" >&2
  exit 1
fi
sleep 1
if ! hdiutil detach "$MOUNT_DIR" >/dev/null 2>&1; then
  sleep 2
  hdiutil detach "$MOUNT_DIR" -force >/dev/null
fi

echo "==> 压缩为只读 DMG：$DMG"
hdiutil convert "$RW_DMG" -format UDZO -imagekey zlib-level=9 -o "$DMG" >/dev/null
rm -f "$RW_DMG"

echo
echo "构建完成："
ls -lh "$DMG"
echo "SHA-256：$(shasum -a 256 "$DMG" | awk '{print $1}')"
