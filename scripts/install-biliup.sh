#!/bin/bash
# Optional, local-only CLI for Jimaku. Do not change the default Rust toolchain.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
version=1.5.1
commit=13b5fb2076516a2ff867d3123c6734a7eff55497
toolchain=1.95.0
root=$PWD/.venv
build=$root/biliup-build
dest=$root/bin/biliup
if [[ ! -x "$root/bin/python" ]]; then
    echo '请先运行 ./setup.sh。' >&2
    exit 1
fi
mkdir -p "$build"
cd "$build"
case "$(uname -sm)" in
    'Darwin x86_64')
        if [[ $(sysctl -in sysctl.proc_translated 2>/dev/null || true) == 1 ]]; then
            echo '请在 Apple 芯片 Mac 的原生终端运行，关闭 Rosetta 后重试。' >&2
            exit 1
        fi
        xcode-select -p >/dev/null || { echo '请先运行 xcode-select --install。' >&2; exit 1; }
        for tool in git node npm rustup cargo; do
            command -v "$tool" >/dev/null || { echo "缺少 $tool，请先安装。" >&2; exit 1; }
        done
        if ! rustup run "$toolchain" rustc --version >/dev/null 2>&1; then
            rustup toolchain install "$toolchain" --profile minimal --no-self-update
        fi
        if [[ ! -d src/.git ]]; then
            git clone --depth 1 --branch "v$version" https://github.com/biliup/biliup.git src
        fi
        cd src
        if [[ "$(git rev-parse HEAD)" != "$commit" ]] || ! git diff --quiet HEAD; then
            echo 'biliup 构建目录与指定源码不符，请移走 .venv/biliup-build/src 后重试。' >&2
            exit 1
        fi
        export NEXT_TELEMETRY_DISABLED=1
        npm ci --prefer-offline --no-audit --no-fund
        npm run build
        # Avoid full LTO on memory-constrained Intel Macs.
        export CARGO_NET_GIT_FETCH_WITH_CLI=true CARGO_NET_RETRY=5
        export CARGO_PROFILE_RELEASE_LTO=false CARGO_PROFILE_RELEASE_CODEGEN_UNITS=16
        export CARGO_PROFILE_RELEASE_OPT_LEVEL=1
        cargo +"$toolchain" build --locked --release -j "${BILIUP_BUILD_JOBS:-4}" -p biliup-cli --bin biliup
        binary=$PWD/target/release/biliup
        arch=x86_64
        ;;
    'Darwin arm64')
        pkg=biliupR-v$version-aarch64-macos
        curl -fLSs --retry 3 "https://github.com/biliup/biliup/releases/download/v$version/$pkg.tar.xz" -o "$pkg.tar.xz"
        echo "538ed573e478f92b764d7000b1e36b08d1f7803cff6257725b51115b13126edd  $pkg.tar.xz" | shasum -a 256 -c -
        tar -xJf "$pkg.tar.xz" "$pkg/biliup"
        binary=$PWD/$pkg/biliup
        arch=arm64
        ;;
    *) echo '此脚本适用于 macOS。' >&2; exit 1 ;;
esac
file "$binary" | grep "Mach-O.*$arch"
"$binary" --version | grep -Fx "biliup-cli $version"
"$binary" auth login --help >/dev/null
"$binary" video precheck --help >/dev/null
"$binary" video publish --help >/dev/null
"$binary" season sections --help >/dev/null
install -m 700 "$binary" "$dest.new"
mv -f "$dest.new" "$dest"
echo "已安装 $dest"
