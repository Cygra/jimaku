#!/bin/bash
set -eu
cd "$(dirname "$0")"
source .venv/bin/activate
export PATH="$PWD/.venv/bin:/usr/local/opt/ffmpeg-full/bin:/opt/homebrew/opt/ffmpeg-full/bin:/usr/local/bin:/opt/homebrew/bin:$PATH"
exec python -m uvicorn app.main:app --host 127.0.0.1 --port 8765 --no-access-log --no-proxy-headers
