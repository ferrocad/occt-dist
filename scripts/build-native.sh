#!/usr/bin/env bash
# Build a native OCCT prefix with PCH.
#
# Output: target/artifacts/occt-<ver>-<triple>-<linkage>-abi<N>.tar.gz
#         target/artifacts/sbom-occt-<...>.cdx.json
#         target/artifacts/manifest-native-<triple>.json
#
# A stamped prefix (target/stamps) is reused as-is unless OCCT_DIST_FORCE_REBUILD=1.
#
# Environment:
#   TRIPLE            target triple (default: derived from uname/OS)
#   LIBRARY_TYPE      Shared (default) or Static
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
eval "$(python3 "$ROOT/scripts/lock_env.py")"

SRC="${SRC:-$ROOT/target/occt-src}"
LIBRARY_TYPE="${LIBRARY_TYPE:-Shared}"
BUILD="$ROOT/target/build-native"
ARTIFACTS="$ROOT/target/artifacts"
JOBS="${JOBS:-$(nproc 2>/dev/null || sysctl -n hw.ncpu 2>/dev/null || echo 4)}"

TRIPLE="${TRIPLE:-$(python3 - <<'PY'
import platform
arch = {"x86_64": "x86_64", "AMD64": "x86_64", "arm64": "aarch64", "aarch64": "aarch64"}
os = {"Linux": "unknown-linux-gnu", "Darwin": "apple-darwin", "Windows": "pc-windows-msvc"}
print(arch.get(platform.machine(), platform.machine()) + "-" + os.get(platform.system(), platform.system().lower()))
PY
)}"
PREFIX="${OCCT_NATIVE_PREFIX:-$ROOT/target/native-prefix-$TRIPLE}"
STAMP="$ROOT/target/stamps/native-prefix-${TRIPLE}.json"

MODULE_ARGS=()
while IFS= read -r flag; do
    MODULE_ARGS+=("$flag")
done < <(python3 - "$ROOT/occt.lock" native <<'PY'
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

LINKAGE="$(printf '%s' "$LIBRARY_TYPE" | tr '[:upper:]' '[:lower:]')"
STAMP_ARGS=(
    --kind native-prefix
    --target "$TRIPLE"
    --prefix "$PREFIX"
    --stamp "$STAMP"
)

if [ "${OCCT_DIST_FORCE_REBUILD:-0}" != "1" ] &&
    python3 "$ROOT/scripts/prefix_stamp.py" check "${STAMP_ARGS[@]}"; then
    echo "build-native: reusing the stamped prefix in $PREFIX"
else
    "$ROOT/scripts/fetch-occt.sh"
    python3 "$ROOT/scripts/prepare-occt-robust.py" "$SRC"

    # Windows has no Ninja+cl environment here, and the third-party msvc-dev-cmd
    # action only runs on Node 20. The Visual Studio generator finds MSVC on its
    # own, so it needs neither vcvars nor an extra action.
    case "$TRIPLE" in
        *windows*) GENERATOR=(-G "Visual Studio 17 2022" -A x64) ;;
        *)         GENERATOR=(-G Ninja) ;;
    esac

    cmake "${GENERATOR[@]}" -S "$SRC" -B "$BUILD" \
        -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_INSTALL_PREFIX="$PREFIX" \
        -DCMAKE_CXX_STANDARD=17 \
        -DBUILD_LIBRARY_TYPE="$LIBRARY_TYPE" \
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

    cmake --build "$BUILD" --config Release --target install --parallel "$JOBS"

    python3 "$ROOT/scripts/prefix_stamp.py" write "${STAMP_ARGS[@]}"
fi

mkdir -p "$ARTIFACTS"
BASE="occt-${OCCT_VERSION}-${TRIPLE}-${LINKAGE}-abi${ABI_VERSION}"
NAME="$BASE.tar.gz"
tar czf "$ARTIFACTS/$NAME" -C "$PREFIX" .

SBOM="$ARTIFACTS/sbom-$BASE.cdx.json"
python3 "$ROOT/scripts/sbom.py" \
    --kind native-prefix \
    --target "$TRIPLE" \
    --prefix "$PREFIX" \
    --artifact "$ARTIFACTS/$NAME" \
    --out "$SBOM"

python3 "$ROOT/scripts/manifest.py" \
    --kind native-prefix \
    --target "$TRIPLE" \
    --prefix "$PREFIX" \
    --artifact "$ARTIFACTS/$NAME" \
    --sbom "$SBOM" \
    --out "$ARTIFACTS/manifest-native-${TRIPLE}.json"

echo "build-native: wrote $ARTIFACTS/$NAME and $SBOM"
