#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

PDF_PYTHON="${PDF_PYTHON:-python3}"

if ! "$PDF_PYTHON" -c "import PIL, pypdf, pypdfium2, reportlab" 2>/dev/null; then
  echo "首次运行请先安装依赖："
  echo "  $PDF_PYTHON -m pip install -r requirements.txt"
  exit 1
fi

exec "$PDF_PYTHON" app.py "$@"
