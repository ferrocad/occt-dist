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
        git -C "$SRC" sparse-checkout set libcxx libcxxabi runtimes cmake llvm/cmake
        git -C "$SRC" fetch --depth 1 origin "$LLVM_COMMIT"
        git -C "$SRC" checkout --detach FETCH_HEAD
    elif [ ! -d "$SRC/runtimes/cmake/Modules" ]; then
        # `libcxxabi` includes `HandleLibC` from runtimes/cmake/Modules; a cache
        # written before that path was in the sparse set only has libcxx/libcxxabi.
        git -C "$SRC" sparse-checkout set libcxx libcxxabi runtimes cmake llvm/cmake
    fi

    mkdir -p "$PREFIX"

    echo "build-runtimes: libc++abi ($LLVM_VERSION)"
    cmake -G Ninja -S "$SRC/libcxxabi" -B "$TARGET/build-libcxxabi" \
        -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_INSTALL_PREFIX="$PREFIX" \
        -DCMAKE_C_COMPILER=clang \
        -DCMAKE_CXX_COMPILER=clang++ \
        -DCMAKE_C_COMPILER_TARGET="$WASI_TARGET" \
        -DCMAKE_CXX_COMPILER_TARGET="$WASI_TARGET" \
        -DCMAKE_SYSROOT="$SYSROOT" \
        -DCMAKE_C_FLAGS="$FLAGS" \
        -DCMAKE_CXX_FLAGS="$FLAGS -I$SRC/libcxx/include -I$SYSROOT/include/$WASI_TARGET/eh/c++/v1" \
        -DLIBCXXABI_ENABLE_EXCEPTIONS=ON \
        -DLIBCXXABI_ENABLE_SHARED=OFF \
        -DLIBCXXABI_ENABLE_STATIC=ON \
        -DLIBCXXABI_USE_LLVM_UNWINDER=OFF \
        -DLIBCXXABI_ENABLE_THREADS=OFF \
        -DLIBCXXABI_LIBCXX_INCLUDES="$SRC/libcxx/include" \
        -DLIBCXXABI_SYSROOT="$SYSROOT"
    cmake --build "$TARGET/build-libcxxabi" --target install -j "$JOBS"

    echo "build-runtimes: libc++ ($LLVM_VERSION)"
    cmake -G Ninja -S "$SRC/libcxx" -B "$TARGET/build-libcxx" \
        -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_INSTALL_PREFIX="$PREFIX" \
        -DCMAKE_C_COMPILER=clang \
        -DCMAKE_CXX_COMPILER=clang++ \
        -DCMAKE_C_COMPILER_TARGET="$WASI_TARGET" \
        -DCMAKE_CXX_COMPILER_TARGET="$WASI_TARGET" \
        -DCMAKE_SYSROOT="$SYSROOT" \
        -DCMAKE_C_FLAGS="$FLAGS" \
        -DCMAKE_CXX_FLAGS="$FLAGS" \
        -DLIBCXX_ENABLE_EXCEPTIONS=ON \
        -DLIBCXX_ENABLE_RTTI=ON \
        -DLIBCXX_ENABLE_SHARED=OFF \
        -DLIBCXX_ENABLE_STATIC=ON \
        -DLIBCXX_ENABLE_THREADS=OFF \
        -DLIBCXX_HAS_PTHREAD_API=OFF \
        -DLIBCXX_CXX_ABI=libcxxabi \
        -DLIBCXX_CXX_ABI_INCLUDE_PATHS="$SRC/libcxxabi/include" \
        -DLIBCXX_CXX_ABI_LIBRARY_PATH="$PREFIX/lib" \
        -DLIBCXX_SYSROOT="$SYSROOT"
    cmake --build "$TARGET/build-libcxx" --target install -j "$JOBS"
fi

if [ ! -f "$PREFIX/lib/libc++.a" ] || [ ! -f "$PREFIX/lib/libc++abi.a" ]; then
    echo "build-runtimes: expected libc++.a and libc++abi.a under $PREFIX/lib" >&2
    exit 1
fi

"$ROOT/scripts/check-eh-probe.sh" "$PREFIX"
