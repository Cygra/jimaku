#!/bin/bash
# Build a CPU-specific binary locally. Do not copy it to a different CPU.
set -euo pipefail
cd "$(dirname "$0")/.."
source .venv/bin/activate
command -v cmake >/dev/null || python -m pip install 'cmake>=3.28,<5'
src=$(mktemp -d)
trap 'rm -rf "$src"' EXIT
curl --retry 3 -fsSL https://codeload.github.com/ggml-org/whisper.cpp/tar.gz/9386f239401074690479731c1e41683fbbeac557 | tar -xz -C "$src" --strip-components 1
cmake -S "$src" -B "$src/build" -DCMAKE_BUILD_TYPE=Release -DGGML_NATIVE=ON \
  -DGGML_METAL=OFF -DBUILD_SHARED_LIBS=OFF -DWHISPER_BUILD_TESTS=OFF \
  -DWHISPER_BUILD_SERVER=OFF -DWHISPER_CURL=OFF
cmake --build "$src/build" --target whisper-cli -j 4
install -m 755 "$src/build/bin/whisper-cli" .venv/bin/whisper-cli
