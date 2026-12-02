#!/usr/bin/env bash
# Build libc++abi and libc++ for wasm32-wasip1 with modern (exnref) EH.
#
# The wasi-sdk in the pinned cross image ships `eh/` runtimes built with the
# legacy encoding, which Wasmtime rejects. This rebuilds both libraries from the
# LLVM revision the SDK was built from (`occt.lock`), with
# `-mllvm -wasm-use-legacy-eh=false`, then runs kernel/eh_probe.cpp through
# `check-eh-probe.sh`.
#
# Environment:
#   BUILD_ROOT        target root (default: target)
#   LLVM_SRC          llvm-project checkout (default: target/llvm-project)
#   RUNTIMES_PREFIX   install prefix (default: target/runtimes)
#   WASI_SYSROOT      wasi-sdk sysroot (default: /opt/wasi-sdk/share/wasi-sysroot)
#   JOBS              build parallelism
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
eval "$(python3 "$ROOT/scripts/lock_env.py")"

TARGET="${BUILD_ROOT:-$ROOT/target}"
SRC="${LLVM_SRC:-$TARGET/llvm-project}"
PREFIX="${RUNTIMES_PREFIX:-$TARGET/runtimes}"
WASI_SDK="${WASI_SDK:-/opt/wasi-sdk}"
export PATH="$WASI_SDK/bin:$PATH"
SYSROOT="${WASI_SYSROOT:-$WASI_SDK/share/wasi-sysroot}"
JOBS="${JOBS:-$(nproc 2>/dev/null || echo 4)}"
FLAGS="-O2 -msimd128 -fwasm-exceptions -fexceptions -mllvm -wasm-use-legacy-eh=false"

if [ -f "$PREFIX/lib/libc++.a" ] && [ -f "$PREFIX/lib/libc++abi.a" ]; then
    echo "build-runtimes: reusing $PREFIX"
else
    if [ ! -d "$SRC/.git" ]; then
        echo "build-runtimes: fetching llvm-project $LLVM_COMMIT"
        rm -rf "$SRC"
        git clone --filter=blob:none --sparse "$LLVM_REPO" "$SRC"
        git -C "$SRC" sparse-checkout set libc libcxx libcxxabi runtimes cmake llvm/cmake llvm/utils third-party
        git -C "$SRC" fetch --depth 1 origin "$LLVM_COMMIT"
        git -C "$SRC" checkout --detach FETCH_HEAD
    elif [ ! -d "$SRC/libc/shared" ] || [ ! -d "$SRC/runtimes/cmake/Modules" ] || [ ! -d "$SRC/llvm/utils" ]; then
        # Extend a cache written before the libc/runtimes paths were in the sparse set.
        git -C "$SRC" sparse-checkout set libc libcxx libcxxabi runtimes cmake llvm/cmake llvm/utils third-party
    fi

    mkdir -p "$PREFIX"

    # The runtimes build configures libcxx and libcxxabi together, which is what
    # makes libcxxabi see libc++'s generated `__config_site` and the wasi-sdk
    # per-target `eh/` include tree. Configuring the subprojects separately does
    # not.
    echo "build-runtimes: libcxx + libcxxabi ($LLVM_VERSION)"
    cmake -G Ninja -S "$SRC/runtimes" -B "$TARGET/build-runtimes" \
        -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_INSTALL_PREFIX="$PREFIX" \
        -DLLVM_ENABLE_RUNTIMES="libcxx;libcxxabi" \
        -DLLVM_ENABLE_PER_TARGET_RUNTIME_DIR=OFF \
        -DCMAKE_C_COMPILER=clang \
        -DCMAKE_CXX_COMPILER=clang++ \
        -DCMAKE_C_COMPILER_TARGET="$WASI_TARGET" \
        -DCMAKE_CXX_COMPILER_TARGET="$WASI_TARGET" \
        -DCMAKE_SYSROOT="$SYSROOT" \
        -DCMAKE_C_FLAGS="$FLAGS" \
        -DCMAKE_CXX_FLAGS="$FLAGS -I$SRC/libc" \
        -DLIBCXX_ENABLE_EXCEPTIONS=ON \
        -DLIBCXX_ENABLE_RTTI=ON \
        -DLIBCXX_ENABLE_SHARED=OFF \
        -DLIBCXX_ENABLE_STATIC=ON \
        -DLIBCXX_ENABLE_THREADS=OFF \
        -DLIBCXX_HAS_PTHREAD_API=OFF \
        -DLIBCXX_ENABLE_LOCALIZATION=OFF \
        -DLIBCXX_ENABLE_TIME_ZONE_DATABASE=OFF \
        -DLIBCXX_ENABLE_FILESYSTEM=OFF \
        -DLIBCXXABI_ENABLE_EXCEPTIONS=ON \
        -DLIBCXXABI_ENABLE_SHARED=OFF \
        -DLIBCXXABI_ENABLE_STATIC=ON \
        -DLIBCXXABI_USE_LLVM_UNWINDER=OFF \
        -DLIBCXXABI_ENABLE_THREADS=OFF \
        -DLIBCXXABI_SYSROOT="$SYSROOT"
    cmake --build "$TARGET/build-runtimes" --target install -j "$JOBS"
fi

if [ ! -f "$PREFIX/lib/libc++.a" ] || [ ! -f "$PREFIX/lib/libc++abi.a" ]; then
    echo "build-runtimes: expected libc++.a and libc++abi.a under $PREFIX/lib" >&2
    exit 1
fi

"$ROOT/scripts/check-eh-probe.sh" "$PREFIX"
