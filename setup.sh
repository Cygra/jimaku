#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
python3 -c 'import sys; assert sys.version_info >= (3,12), "需要 Python 3.12 或更新版本"'
if [ ! -x .venv/bin/python ]; then python3 -m venv .venv; fi
source .venv/bin/activate
python -m pip install --disable-pip-version-check -q -r requirements.txt
if command -v brew >/dev/null && brew --prefix ffmpeg-full >/dev/null 2>&1; then
    export PATH="$(brew --prefix ffmpeg-full)/bin:$PATH"
fi
if ! ffmpeg -hide_banner -filters 2>/dev/null | grep ' ass ' >/dev/null || ! command -v ffprobe >/dev/null; then
    echo '需要带 libass 的 FFmpeg。请运行 brew install ffmpeg-full 再重试。' >&2
    exit 1
fi
[ -f .env ] || cp .env.example .env
chmod 600 .env
verified_download() {
    local url=$1 dest=$2 digest=$3
    if [ -f "$dest" ] && echo "$digest  $dest" | shasum -a 256 -c - >/dev/null; then return; fi
    curl --retry 3 -fSL "$url" -o "$dest.part"
    echo "$digest  $dest.part" | shasum -a 256 -c -
    mv "$dest.part" "$dest"
}
if ! command -v deno >/dev/null; then
    case "$(uname -sm)" in
        'Darwin x86_64') arch=x86_64; sum=23cf3f22b41bed39eb3b417f75420125241a6813f82d2e13c582b3d7da54f26c ;;
        'Darwin arm64') arch=aarch64; sum=ca251cc3a3e5372d6e3e45fe897f618b85b810996d23397d5c07c2581e7d0b85 ;;
        *) echo '请先安装 Deno 2' >&2; exit 1 ;;
    esac
    verified_download "https://github.com/denoland/deno/releases/download/v2.9.10/deno-$arch-apple-darwin.zip" .venv/deno.zip "$sum"
    unzip -qo .venv/deno.zip -d .venv/bin
    rm .venv/deno.zip
fi
if [ "$(uname -sm)" = 'Darwin x86_64' ] && [ ! -x .venv/bin/whisper-cli ]; then
    if ! ./scripts/native-whisper.sh; then echo '本机编译失败，尝试使用系统 whisper-cli。' >&2; fi
fi
if ! command -v whisper-cli >/dev/null; then echo '请运行 brew install whisper-cpp 再重试。' >&2; exit 1; fi
mkdir -p models
hf=https://huggingface.co/ggerganov/whisper.cpp/resolve/main
verified_download "$hf/ggml-base-q5_1.bin" models/ggml-base-q5_1.bin 422f1ae452ade6f30a004d7e5c6a43195e4433bc370bf23fac9cc591f01a8898
verified_download "$hf/ggml-small-q5_1.bin" models/ggml-small-q5_1.bin ae85e4a935d7a567bd102fe55afc16bb595bdb618e11b2fc7591bc08120411bb
verified_download "$hf/ggml-large-v3-turbo-q5_0.bin" models/ggml-large-v3-turbo-q5_0.bin 394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2
echo '安装完成。填写 .env 后运行 ./start.sh 或双击 Jimaku.command'
