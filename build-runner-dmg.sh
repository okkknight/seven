#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ $# -ne 2 ]]; then
  echo "Usage: $0 arm64|amd64 /path/to/runner-bootstrap.json" >&2
  exit 2
fi
arch=$1
bootstrap=$2
case "$arch" in
  arm64) swift_arch=arm64 ;;
  amd64) swift_arch=x86_64 ;;
  *) echo "Unsupported Mac architecture: $arch" >&2; exit 2 ;;
esac

stage=$(mktemp -d)
trap 'rm -r "$stage"' EXIT
app="$stage/Personal Agent Runner.app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
./build-runners.sh "darwin/$arch"
cp "dist/runner-darwin-$arch" "$app/Contents/MacOS/runner"
cp runner/macos/Info.plist "$app/Contents/Info.plist"
cp "$bootstrap" "$app/Contents/Resources/runner-bootstrap.json"
cp THIRD_PARTY_LICENSES.txt "$app/Contents/Resources/"
xcrun swiftc -parse-as-library -swift-version 5 -O -target "$swift_arch-apple-macos12.0" runner/macos/Launcher.swift \
  -o "$app/Contents/MacOS/Launcher"
codesign --force --sign - "$app/Contents/MacOS/runner"
codesign --force --sign - "$app"
codesign --verify --deep --strict "$app"
ln -s /Applications "$stage/Applications"
hdiutil create -quiet -ov -format UDZO -volname "Personal Agent Runner" -srcfolder "$stage" \
  "dist/runner-darwin-$arch.dmg"
