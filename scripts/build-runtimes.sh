#!/usr/bin/env bash
# Build libunwind, libc++ and libc++abi for wasm32-wasip1 with modern (exnref) EH.
#
# The wasi-sdk 33 sysroot ships `eh/` runtimes built with the legacy encoding,
# which Wasmtime rejects. This rebuilds them from the LLVM revision the SDK was
# built from (`occt.lock`) with `-mllvm -wasm-use-legacy-eh=false`, mirrors the
# SDK's own libc++ configuration otherwise (so the archive has the full member
# set: streams, locale, mutexes, filesystem), then runs kernel/eh_probe.cpp
# through `check-eh-probe.sh`.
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
[ -x "$WASI_SDK/bin/clang" ] || {
    echo "build-runtimes: $WASI_SDK has no bin/clang; set WASI_SDK to the SDK root" >&2
    exit 1
}
export PATH="$WASI_SDK/bin:$PATH"
SYSROOT="${WASI_SYSROOT:-$WASI_SDK/share/wasi-sysroot}"
JOBS="${JOBS:-$(nproc 2>/dev/null || echo 4)}"
FLAGS="-O2 -msimd128 -fwasm-exceptions -fexceptions -mllvm -wasm-use-legacy-eh=false"

if [ -f "$PREFIX/.complete" ]; then
    echo "build-runtimes: reusing $PREFIX"
else
    if [ ! -d "$SRC/.git" ]; then
        echo "build-runtimes: fetching llvm-project $LLVM_COMMIT"
        rm -rf "$SRC"
        git clone --filter=blob:none --sparse "$LLVM_REPO" "$SRC"
        git -C "$SRC" sparse-checkout set libc libcxx libcxxabi libunwind runtimes cmake llvm/cmake llvm/utils third-party
        git -C "$SRC" fetch --depth 1 origin "$LLVM_COMMIT"
        git -C "$SRC" checkout --detach FETCH_HEAD
    elif [ ! -d "$SRC/libc/shared" ] || [ ! -d "$SRC/libunwind/src" ] || [ ! -d "$SRC/runtimes/cmake/Modules" ] || [ ! -d "$SRC/llvm/utils" ]; then
        # Extend a cache written before these paths were in the sparse set.
        git -C "$SRC" sparse-checkout set libc libcxx libcxxabi libunwind runtimes cmake llvm/cmake llvm/utils third-party
    fi

    # wasi-sdk 33 builds its sysroot from these four LLVM patches (libunwind wasm
    # support, compiler-rt wasm builtins, the clang driver, and the threaded
    # libc++abi `cxa_thread_atexit`). They are vendored so the build is
    # offline-repeatable, and their digests are checked before anything is
    # applied. Only the parts this build compiles are applied: libunwind and
    # libcxxabi. `llvm-pr-185775` touches clang's driver only, and the
    # compiler-rt hunk of 185770 is a runtime we do not build, so that one is
    # applied with an include filter.
    (cd "$ROOT/patches/wasi-sdk-33" && sha256sum -c SHA256SUMS >/dev/null)

    apply_llvm_patch() {
        local patch="$1"
        shift
        if git -C "$SRC" apply --check "$@" "$patch" 2>/dev/null; then
            git -C "$SRC" apply "$@" "$patch"
        elif git -C "$SRC" apply --check --reverse "$@" "$patch" 2>/dev/null; then
            : # already applied
        else
            echo "build-runtimes: cannot apply $(basename "$patch") to $SRC" >&2
            exit 1
        fi
    }
    apply_llvm_patch "$ROOT/patches/wasi-sdk-33/llvm-pr-168449.patch"
    apply_llvm_patch "$ROOT/patches/wasi-sdk-33/llvm-pr-185770.patch" --include='libunwind/*'
    apply_llvm_patch "$ROOT/patches/wasi-sdk-33/llvm-pr-186054.patch"

    mkdir -p "$PREFIX"

    # The runtimes build configures libcxx and libcxxabi together, which is what
    # makes libcxxabi see libc++'s generated `__config_site` and the wasi-sdk
    # per-target `eh/` include tree. Configuring the subprojects separately does
    # not.
    # Mirror wasi-sdk 33's own `wasm32-wasip1` libc++ configuration
    # (`cmake/wasi-sdk-sysroot.cmake` in the wasi-sdk repository), changing only
    # the exception encoding. The previous reduced build (threads, filesystem and
    # localization off) produced a 33-member `libc++.a` with no
    # `ios`/`ostream`/`locale`/`mutex`, so any consumer that pulls in
    # `Standard_Dump` failed to link.
    #
    # Threads are enabled *without* atomics: the target stays
    # `wasm32-wasip1` (not `wasm32-wasip1-threads`) and `-matomics` is never
    # passed, so the archive contains the mutex/thread sources but emits no
    # `memory.atomic.*`. wasi-libc's pthread entry points are the
    # single-threaded emulation in `libc.a`.
    echo "build-runtimes: libunwind + libcxx + libcxxabi ($LLVM_VERSION)"
    # WASI has no IANA zoneinfo database; the tzdb sources are not part of
    # libc++.a either way, and leaving the option on fails the build.
    cmake -G Ninja -S "$SRC/runtimes" -B "$TARGET/build-runtimes" \
        -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_INSTALL_PREFIX="$PREFIX" \
        -DLLVM_ENABLE_RUNTIMES="libunwind;libcxx;libcxxabi" \
        -DLLVM_ENABLE_PER_TARGET_RUNTIME_DIR=OFF \
        -DLLVM_COMPILER_CHECKED=ON \
        -DCMAKE_SYSTEM_NAME=WASI \
        -DCMAKE_SYSTEM_VERSION=1 \
        -DCMAKE_SYSTEM_PROCESSOR=wasm32 \
        -DCMAKE_C_COMPILER=clang \
        -DCMAKE_CXX_COMPILER=clang++ \
        -DCMAKE_C_COMPILER_TARGET="$WASI_TARGET" \
        -DCMAKE_CXX_COMPILER_TARGET="$WASI_TARGET" \
        -DCMAKE_SYSROOT="$SYSROOT" \
        -DCMAKE_C_FLAGS="$FLAGS" \
        -DCMAKE_CXX_FLAGS="$FLAGS -I$SRC/lib" \
        -DUNIX=ON \
        -DLIBCXX_ENABLE_EXCEPTIONS=ON \
        -DLIBCXX_ENABLE_RTTI=ON \
        -DLIBCXX_ENABLE_SHARED=OFF \
        -DLIBCXX_ENABLE_STATIC=ON \
        -DLIBCXX_ENABLE_THREADS=ON \
        -DLIBCXX_HAS_PTHREAD_API=ON \
        -DLIBCXX_HAS_EXTERNAL_THREAD_API=OFF \
        -DLIBCXX_HAS_WIN32_THREAD_API=OFF \
        -DLIBCXX_ENABLE_FILESYSTEM=ON \
        -DLIBCXX_ENABLE_ABI_LINKER_SCRIPT=OFF \
        -DLIBCXX_CXX_ABI=libcxxabi \
        -DLIBCXX_HAS_MUSL_LIBC=OFF \
        -DLIBCXX_ABI_VERSION=2 \
        -DLIBCXX_INCLUDE_TESTS=OFF \
        -DLIBCXX_INCLUDE_BENCHMARKS=OFF \
        -DLIBCXX_ENABLE_TIME_ZONE_DATABASE=OFF \
        -DLIBCXXABI_ENABLE_EXCEPTIONS=ON \
        -DLIBCXXABI_ENABLE_SHARED=OFF \
        -DLIBCXXABI_ENABLE_STATIC=ON \
        -DLIBCXXABI_SILENT_TERMINATE=ON \
        -DLIBCXXABI_ENABLE_THREADS=ON \
        -DLIBCXXABI_HAS_PTHREAD_API=ON \
        -DLIBCXXABI_HAS_EXTERNAL_THREAD_API=OFF \
        -DLIBCXXABI_HAS_WIN32_THREAD_API=OFF \
        -DLIBCXXABI_USE_LLVM_UNWINDER=ON \
        -DLIBUNWIND_ENABLE_SHARED=OFF \
        -DLIBUNWIND_ENABLE_STATIC=ON \
        -DLIBUNWIND_ENABLE_THREADS=ON \
        -DLIBUNWIND_USE_COMPILER_RT=ON \
        -DLIBUNWIND_INCLUDE_TESTS=OFF
    cmake --build "$TARGET/build-runtimes" --target install -j "$JOBS"
fi

if [ ! -f "$PREFIX/lib/libc++.a" ] || [ ! -f "$PREFIX/lib/libc++abi.a" ]; then
    echo "build-runtimes: expected libc++.a and libc++abi.a under $PREFIX/lib" >&2
    exit 1
fi

# The probe compiles `<sstream>`, `std::mutex`, `setjmp` and a SIMD intrinsic
# against these archives, and (when a sysroot's `eh/` build exists) diffs the
# `libc++` member list against it. Run it before stamping `.complete`.

"$ROOT/scripts/check-eh-probe.sh" "$PREFIX"
touch "$PREFIX/.complete"
