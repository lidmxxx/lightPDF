#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
BUILD_PYTHON="${BUILD_PYTHON:-python3}"
BUILD_ENV="${LIGHTPDF_BUILD_ENV:-$PROJECT_DIR/.build-venv}"

cd "$PROJECT_DIR"

if [[ ! -x "$BUILD_ENV/bin/python" ]]; then
  "$BUILD_PYTHON" -m venv "$BUILD_ENV"
fi

"$BUILD_ENV/bin/python" -m pip install --disable-pip-version-check --upgrade pip
"$BUILD_ENV/bin/python" -m pip install --disable-pip-version-check -r requirements-desktop.txt
"$BUILD_ENV/bin/python" packaging/generate_icons.py
"$BUILD_ENV/bin/python" -m PyInstaller --noconfirm --clean packaging/lightpdf_macos.spec

ditto -c -k --sequesterRsrc --keepParent "dist/轻压 PDF.app" "dist/LightPDF-macOS.zip"
# PyInstaller also leaves an intermediate command-line folder next to the
# .app. It is not a user deliverable and only makes dist/ confusing.
rm -rf -- "dist/LightPDF"

echo ""
echo "构建完成："
echo "  $PROJECT_DIR/dist/轻压 PDF.app"
echo "  $PROJECT_DIR/dist/LightPDF-macOS.zip"
