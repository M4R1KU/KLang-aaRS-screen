#!/usr/bin/env bash
# Builds the Linux package: the frontend, the frozen app (PyInstaller) and a tar.gz with an installer for the current user (packaging/linux/install.sh).
# It has to be run on Linux (PyInstaller cannot build for another system), once per processor type, and the app needs a glibc at least as new as the one it was built on:
# build on the oldest system you want to support (an Ubuntu 22.04 machine or container runs on most current ones).
#
#   packaging/build-linux.sh [--skip-frontend] [--clean]
#
# Result: build/dist/klang-aars-screen/ (the app as a folder) and build/installer/KLang-aaRS-Screen-<version>-linux-<arch>.tar.gz. See packaging/README.md.
set -euo pipefail

SKIP_FRONTEND=0; CLEAN=0
for arg in "$@"; do
  case "$arg" in
    --skip-frontend) SKIP_FRONTEND=1 ;;
    --clean) CLEAN=1 ;;
    *) echo "unknown option $arg"; exit 2 ;;
  esac
done

[ "$(uname)" = "Linux" ] || { echo "This script builds the Linux package and has to run on Linux."; exit 1; }
cd "$(dirname "$0")/.."
step() { printf '\n== %s\n' "$1"; }
PYI=(uv run --no-dev --with "pyinstaller>=6.10")   # only what the app needs plus PyInstaller: not torch, Boltz ... (the optional extras)

[ "$CLEAN" = 1 ] && { step "Removing build/"; rm -rf build; }

if [ "$SKIP_FRONTEND" = 0 ]; then
  step "Building the frontend"
  (cd frontend && npm ci && npm run build)
fi
[ -f frontend/dist/index.html ] || { echo "frontend/dist is missing: build the frontend (do not use --skip-frontend)"; exit 1; }

step "Freezing the app (PyInstaller)"
"${PYI[@]}" pyinstaller packaging/klang_aars_screen.spec --noconfirm --distpath build/dist --workpath build/pyinstaller
APP="build/dist/klang-aars-screen"
[ -x "$APP/klang-aars-screen" ] || { echo "PyInstaller did not make $APP/klang-aars-screen"; exit 1; }

step "Smoke test"
"$APP/klang-aars-screen" --version

step "Making the tar.gz"
VERSION="$("${PYI[@]}" python -c 'from core.version import __version__; print(__version__)')"
ARCH="$(uname -m)"
NAME="KLang-aaRS-Screen-${VERSION}-linux-${ARCH}"
STAGE="$(mktemp -d)/$NAME"
mkdir -p "$STAGE" build/installer
cp -a "$APP" "$STAGE/klang-aars-screen"
cp packaging/linux/install.sh packaging/linux/klang-aars-screen.desktop packaging/icon.png "$STAGE/"
chmod +x "$STAGE/install.sh"
tar -C "$(dirname "$STAGE")" -czf "build/installer/$NAME.tar.gz" "$NAME"
rm -rf "$(dirname "$STAGE")"
echo; echo "Package: build/installer/$NAME.tar.gz   (unpack it, then run ./install.sh)"
echo "The app as a folder: $APP/klang-aars-screen"
