#!/bin/bash
# Builds Jarvis.app in this folder. Safe to run again. Everything it downloads
# stays in .runtime inside this folder; nothing is installed system-wide.
set -euo pipefail
cd "$(dirname "$0")"

[ "$(uname)" = Darwin ] || { echo "Jarvis is a Mac app, so this has to run on a Mac."; exit 1; }
if ! xcode-select -p >/dev/null 2>&1; then
  xcode-select --install || true
  echo "Apple's Command Line Tools are needed. Click Install in the window that opened,"
  echo "wait for it to finish, then run this same command again."
  exit 1
fi

mkdir -p .runtime
echo "1/4  Getting Python..."
if [ ! -x .runtime/uv/uv ]; then
  curl -LsSf https://astral.sh/uv/install.sh -o .runtime/uv-install.sh
  UV_INSTALL_DIR="$PWD/.runtime/uv" UV_NO_MODIFY_PATH=1 sh .runtime/uv-install.sh
fi
export UV_PYTHON_INSTALL_DIR="$PWD/.runtime/pythons"
.runtime/uv/uv python install --no-bin 3.12
python="$(.runtime/uv/uv python find --managed-python 3.12)"
ln -sfn "$("$python" -c 'import sys; print(sys.base_prefix)')" .runtime/python

echo "2/4  Getting the speech and menu-bar packages..."
.runtime/uv/uv pip install --quiet --python .runtime/python/bin/python3.12 \
  --target .runtime/packages --only-binary :all: -r requirements.txt

echo "3/4  Getting the speech model (about 500 MB, once)..."
PYTHONPATH=.runtime/packages .runtime/python/bin/python3.12 -c \
  'from faster_whisper import download_model; download_model("small.en", output_dir=".runtime/small.en")'

echo "4/4  Building Jarvis.app..."
mkdir -p Jarvis.app/Contents/MacOS
cp Info.plist Jarvis.app/Contents/Info.plist
clang -O2 -Wall -o Jarvis.app/Contents/MacOS/Jarvis launcher.c
codesign --force --sign - Jarvis.app

echo
echo "Done. Open Jarvis with:  open \"$PWD/Jarvis.app\""
