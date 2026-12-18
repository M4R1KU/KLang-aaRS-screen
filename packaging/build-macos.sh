#!/usr/bin/env bash
# Builds the macOS app: the frontend, the frozen app (PyInstaller) as "KLang aaRS Screen.app", and a .dmg to hand out.
# It has to be run on a Mac (PyInstaller cannot build for another system), once per processor type: an Apple Silicon Mac makes the arm64 app, an Intel Mac the x86_64 one.
#
#   packaging/build-macos.sh [--skip-frontend] [--clean] [--no-dmg]
#
# Signing (optional; without it the app is ad-hoc signed, which runs, but Gatekeeper asks the user to allow it once: right-click the app, Open):
#   CODESIGN_IDENTITY="Developer ID Application: Name (TEAMID)"   signs the app and the .dmg with the hardened runtime
#   NOTARY_PROFILE=<keychain profile made with `xcrun notarytool store-credentials`>   also notarizes the .dmg and staples the ticket
#
# Result: build/dist/KLang aaRS Screen.app and build/installer/KLang-aaRS-Screen-<version>-<arch>.dmg. See packaging/README.md.
set -euo pipefail

SKIP_FRONTEND=0; CLEAN=0; DMG=1
for arg in "$@"; do
  case "$arg" in
    --skip-frontend) SKIP_FRONTEND=1 ;;
    --clean) CLEAN=1 ;;
    --no-dmg) DMG=0 ;;
    *) echo "unknown option $arg"; exit 2 ;;
  esac
done

[ "$(uname)" = "Darwin" ] || { echo "This script builds the macOS app and has to run on a Mac."; exit 1; }
cd "$(dirname "$0")/.."
step() { printf '\n== %s\n' "$1"; }

[ "$CLEAN" = 1 ] && { step "Removing build/"; rm -rf build; }

if [ "$SKIP_FRONTEND" = 0 ]; then
  step "Building the frontend"
  (cd frontend && npm ci && npm run build)
fi
[ -f frontend/dist/index.html ] || { echo "frontend/dist is missing: build the frontend (do not use --skip-frontend)"; exit 1; }

step "Freezing the app (PyInstaller)"
uv run --no-dev --with "pyinstaller>=6.10" pyinstaller packaging/klang_aars_screen.spec --noconfirm --distpath build/dist --workpath build/pyinstaller
APP="build/dist/KLang aaRS Screen.app"
[ -d "$APP" ] || { echo "PyInstaller did not make $APP"; exit 1; }

step "Smoke test"
"$APP/Contents/MacOS/klang-aars-screen" --version

VERSION="$(uv run --no-dev python -c 'from core.version import __version__; print(__version__)')"
ARCH="$(uname -m)"   # arm64 or x86_64

if [ -n "${CODESIGN_IDENTITY:-}" ]; then
  step "Signing the app (hardened runtime)"
  codesign --force --deep --options runtime --timestamp --entitlements packaging/entitlements.plist --sign "$CODESIGN_IDENTITY" "$APP"
  codesign --verify --deep --strict --verbose=2 "$APP"
fi

if [ "$DMG" = 1 ]; then
  step "Making the .dmg"
  mkdir -p build/installer
  STAGE="$(mktemp -d)"
  cp -R "$APP" "$STAGE/"
  ln -s /Applications "$STAGE/Applications"
  OUT="build/installer/KLang-aaRS-Screen-${VERSION}-${ARCH}.dmg"
  rm -f "$OUT"
  hdiutil create -volname "KLang aaRS Screen" -srcfolder "$STAGE" -ov -format UDZO "$OUT"
  rm -rf "$STAGE"
  if [ -n "${CODESIGN_IDENTITY:-}" ]; then
    codesign --force --timestamp --sign "$CODESIGN_IDENTITY" "$OUT"
    if [ -n "${NOTARY_PROFILE:-}" ]; then
      step "Notarizing (this waits for Apple)"
      xcrun notarytool submit "$OUT" --keychain-profile "$NOTARY_PROFILE" --wait
      xcrun stapler staple "$OUT"
    fi
  fi
  echo; echo "Disk image: $OUT"
fi
echo; echo "The app: $APP"
