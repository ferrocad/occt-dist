#!/usr/bin/env bash
# Build the wasm32 OCCT prefix with modern EH, SIMD, and PCH.
#
# Output: target/artifacts/occt-<ver>-wasm32-unknown-unknown-exnref-abi<N>.tar.gz
#         target/artifacts/sbom-occt-<...>.cdx.json
#         target/artifacts/manifest-wasm-wasm32-unknown-unknown.json
#
# A stamped prefix (target/stamps) is reused as-is unless OCCT_DIST_FORCE_REBUILD=1.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
eval "$(python3 "$ROOT/scripts/lock_env.py")"

SRC="${SRC:-$ROOT/target/occt-src}"
RUNTIMES="${RUNTIMES_PREFIX:-$ROOT/target/runtimes}"
PREFIX="${OCCT_WASM_PREFIX:-$ROOT/target/wasm-prefix}"
BUILD="$ROOT/target/build-wasm"
ARTIFACTS="$ROOT/target/artifacts"
STAMP="$ROOT/target/stamps/wasm-prefix-${WASM_TARGET}.json"
WASI_SDK="${WASI_SDK:-/opt/wasi-sdk}"
[ -x "$WASI_SDK/bin/clang++" ] || {
    echo "build-wasm: $WASI_SDK has no bin/clang++; set WASI_SDK to the SDK root" >&2
    exit 1
}
export PATH="$WASI_SDK/bin:$PATH"
SYSROOT="${WASI_SYSROOT:-$WASI_SDK/share/wasi-sysroot}"
JOBS="${JOBS:-$(nproc 2>/dev/null || echo 4)}"

FLAGS="-O2 -msimd128 -fwasm-exceptions -fexceptions -mllvm -wasm-use-legacy-eh=false"
# Deliberately *not* `-mllvm -wasm-enable-sjlj`: the patch queue disables
# OCC_CONVERT_SIGNALS for wasi, so no OCCT translation unit calls setjmp and the
# SJLJ pass has nothing to lower. It is not merely unused — LLVM 22's lowering
# miscompiles BRepCheck_ParallelAnalyzer into an invalid br_table, which Wasmtime
# and the Binaryen parser both reject. `check-eh-probe.sh` still builds a probe
# with the flag and `-lsetjmp` to prove the toolchain supports setjmp for code
# that really needs it.
FLAGS="$FLAGS -D_WASI_EMULATED_PROCESS_CLOCKS -D_WASI_EMULATED_SIGNAL"
FLAGS="$FLAGS -D_WASI_EMULATED_MMAN -D_WASI_EMULATED_GETPID -D_USE_MATH_DEFINES"

MODULE_ARGS=()
while IFS= read -r flag; do
    MODULE_ARGS+=("$flag")
done < <(python3 - "$ROOT/occt.lock" wasm <<'PY'
import sys, tomllib
with open(sys.argv[1], "rb") as handle:
    lock = tomllib.load(handle)
all_modules = [
    "FoundationClasses",
    "ModelingData",
    "ModelingAlgorithms",
    "DataExchange",
    "Visualization",
    "ApplicationFramework",
    "Draw",
]
selected = set(lock[sys.argv[2]]["modules"])
for module in all_modules:
    print(f"-DBUILD_MODULE_{module}={'ON' if module in selected else 'OFF'}")
PY
)

BASE="occt-${OCCT_VERSION}-${WASM_TARGET}-${WASM_EH}-abi${ABI_VERSION}"
STAMP_ARGS=(
    --kind wasm-prefix
    --target "$WASM_TARGET"
    --prefix "$PREFIX"
    --stamp "$STAMP"
    --input "$RUNTIMES/lib/libc++.a"
    --input "$RUNTIMES/lib/libc++abi.a"
)

if [ "${OCCT_DIST_FORCE_REBUILD:-0}" != "1" ] &&
    python3 "$ROOT/scripts/prefix_stamp.py" check "${STAMP_ARGS[@]}"; then
    echo "build-wasm: reusing the stamped prefix in $PREFIX"
else
    "$ROOT/scripts/fetch-occt.sh"
    python3 "$ROOT/scripts/prepare-occt-robust.py" "$SRC"
    python3 "$ROOT/scripts/prepare-occt-wasi.py" "$SRC"
    [ -f "$RUNTIMES/lib/libc++.a" ] || "$ROOT/scripts/build-runtimes.sh"

    WASI_SYSROOT="$SYSROOT" RUNTIMES_PREFIX="$RUNTIMES" \
    cmake -G Ninja -S "$SRC" -B "$BUILD" \
        -DCMAKE_TOOLCHAIN_FILE="$ROOT/cmake/wasm-toolchain.cmake" \
        -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_INSTALL_PREFIX="$PREFIX" \
        -DCMAKE_C_FLAGS="$FLAGS" \
        -DCMAKE_CXX_FLAGS="$FLAGS" \
        -DCMAKE_CXX_STANDARD=17 \
        -DBUILD_LIBRARY_TYPE=Static \
        -DBUILD_USE_PCH=ON \
        -DBUILD_RELEASE_DISABLE_EXCEPTIONS=OFF \
        "${MODULE_ARGS[@]}" \
        -DBUILD_DOC_Overview=OFF \
        -DUSE_FREETYPE=OFF \
        -DUSE_TK=OFF \
        -DUSE_TCL=OFF \
        -DUSE_VTK=OFF \
        -DUSE_OPENGL=OFF \
        -DUSE_GLES2=OFF \
        -DUSE_XLIB=OFF \
        -DUSE_D3D=OFF \
        -DUSE_FFMPEG=OFF \
        -DUSE_TBB=OFF

    cmake --build "$BUILD" --target install -j "$JOBS"

    # Ship the modern-EH runtimes with the prefix: the consumer links `-lc++`
    # from here rather than the sysroot's legacy archives. All three come from
    # the runtimes build; libunwind falls back to the sysroot copy only for an
    # older prefix.
    mkdir -p "$PREFIX/lib"
    cp "$RUNTIMES/lib/libc++.a" "$RUNTIMES/lib/libc++abi.a" "$PREFIX/lib/"
    if [ -f "$RUNTIMES/lib/libunwind.a" ]; then
        cp "$RUNTIMES/lib/libunwind.a" "$PREFIX/lib/"
    elif [ -f "$SYSROOT/lib/$WASI_TARGET/eh/libunwind.a" ]; then
        cp "$SYSROOT/lib/$WASI_TARGET/eh/libunwind.a" "$PREFIX/lib/"
    else
        echo "build-wasm: no libunwind.a in the runtimes or the sysroot" >&2
        exit 1
    fi
    if [ -d "$RUNTIMES/include/c++" ]; then
        mkdir -p "$PREFIX/include"
        cp -a "$RUNTIMES/include/c++" "$PREFIX/include/"
    fi

    python3 "$ROOT/scripts/prefix_stamp.py" write "${STAMP_ARGS[@]}"
fi

mkdir -p "$ARTIFACTS"
NAME="$BASE.tar.gz"
tar czf "$ARTIFACTS/$NAME" -C "$PREFIX" .

SBOM="$ARTIFACTS/sbom-$BASE.cdx.json"
python3 "$ROOT/scripts/sbom.py" \
    --kind wasm-prefix \
    --target "$WASM_TARGET" \
    --prefix "$PREFIX" \
    --artifact "$ARTIFACTS/$NAME" \
    --out "$SBOM"

python3 "$ROOT/scripts/manifest.py" \
    --kind wasm-prefix \
    --target "$WASM_TARGET" \
    --prefix "$PREFIX" \
    --artifact "$ARTIFACTS/$NAME" \
    --sbom "$SBOM" \
    --out "$ARTIFACTS/manifest-wasm-${WASM_TARGET}.json"

echo "build-wasm: wrote $ARTIFACTS/$NAME and $SBOM"
