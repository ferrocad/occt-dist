#!/usr/bin/env bash
# Compile and validate kernel/eh_probe.cpp against a runtime prefix.
#
# Fails when the probe contains legacy EH, when it has no SIMD, or (if
# WASMTIME is set) when either probe does not return 1 under Wasmtime with
# exceptions enabled.
#
# Usage: check-eh-probe.sh [RUNTIMES_PREFIX] [OUTPUT.wasm]
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
eval "$(python3 "$ROOT/scripts/lock_env.py")"

RUNTIMES="${1:-${RUNTIMES_PREFIX:-$ROOT/target/runtimes}}"
OUT="${2:-$ROOT/target/eh-probe.wasm}"
WASI_SDK="${WASI_SDK:-/opt/wasi-sdk}"
export PATH="$WASI_SDK/bin:$PATH"
SYSROOT="${WASI_SYSROOT:-$WASI_SDK/share/wasi-sysroot}"
FLAGS="-O2 -msimd128 -fwasm-exceptions -fexceptions -mllvm -wasm-use-legacy-eh=false"

mkdir -p "$(dirname "$OUT")"

clang++ --target="$WASI_TARGET" --sysroot="$SYSROOT" $FLAGS \
    -nostdlib++ -L"$RUNTIMES/lib" -L"$SYSROOT/lib/$WASI_TARGET/eh" \
    -lc++ -lc++abi -lunwind \
    "$ROOT/kernel/eh_probe.cpp" \
    -Wl,--no-entry -o "$OUT"

# Binaryen 133 reads exnref; wabt/wasm-objdump in Ubuntu 24.04 does not (it
# rejects the exnref type with "expected valid result type (got -0x17)").
if command -v wasm-opt >/dev/null 2>&1; then
    # Write the text once: piping a large WAT into `grep -q` makes printf die with
    # SIGPIPE, and `set -o pipefail` then turns that into a false failure.
    WAT_FILE="$(mktemp)"
    wasm-opt --all-features --print "$OUT" > "$WAT_FILE"
    if grep -qE '(^|[^_[:alnum:]])try([^_[:alnum:]]|$)' "$WAT_FILE"; then
        echo "check-eh-probe: $OUT still contains legacy EH (try)" >&2
        echo "check-eh-probe: the runtimes were built with the legacy encoding" >&2
        exit 1
    fi
    if ! grep -q 'try_table' "$WAT_FILE"; then
        echo "check-eh-probe: $OUT has no try_table; modern EH was not emitted" >&2
        exit 1
    fi
    if ! grep -q 'v128' "$WAT_FILE"; then
        echo "check-eh-probe: $OUT has no v128 instruction; -msimd128 did not take" >&2
        exit 1
    fi
    rm -f "$WAT_FILE"
fi

if [ -n "${WASMTIME:-}" ]; then
    invoke() {
        "$WASMTIME" run -W exceptions=y --invoke "$1" "$OUT" 2>/dev/null
    }
    if [ "$(invoke eh_probe)" != "1" ]; then
        echo "check-eh-probe: eh_probe returned $(invoke eh_probe), expected 1" >&2
        exit 1
    fi
    if [ "$(invoke simd_probe)" != "1" ]; then
        echo "check-eh-probe: simd_probe returned $(invoke simd_probe), expected 1" >&2
        exit 1
    fi
fi

echo "check-eh-probe: ok — $OUT uses modern EH and SIMD"
