#!/usr/bin/env bash
# Compile and validate kernel/eh_probe.cpp against a runtime prefix.
#
# Fails when:
#   * the module contains legacy EH (`try`), or no modern `try_table`;
#   * the module emits `memory.atomic.*` — that means the runtimes were built
#     for `wasm32-wasip1-threads`/`-matomics`, which would make the browser
#     module require SharedArrayBuffer (COOP/COEP);
#   * the runtime `libc++.a` member list differs from wasi-sdk's own `eh/` build
#     (a reduced runtime has no `ios`/`ostream`/`locale`/`mutex`);
#   * SIMD is missing;
#   * (when WASMTIME is set) any probe does not return 1 under Wasmtime with
#     exceptions enabled.
#
# Usage: check-eh-probe.sh [RUNTIMES_PREFIX] [OUTPUT.wasm]
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
eval "$(python3 "$ROOT/scripts/lock_env.py")"

RUNTIMES="${1:-${RUNTIMES_PREFIX:-$ROOT/target/runtimes}}"
OUT="${2:-$ROOT/target/eh-probe.wasm}"
WASI_SDK="${WASI_SDK:-/opt/wasi-sdk}"
[ -x "$WASI_SDK/bin/clang++" ] || {
    echo "check-eh-probe: $WASI_SDK has no bin/clang++; set WASI_SDK to the SDK root" >&2
    exit 1
}
export PATH="$WASI_SDK/bin:$PATH"
SYSROOT="${WASI_SYSROOT:-$WASI_SDK/share/wasi-sysroot}"
FLAGS="-O2 -msimd128 -fwasm-exceptions -fexceptions -mllvm -wasm-use-legacy-eh=false"
FLAGS="$FLAGS -mllvm -wasm-enable-sjlj"

mkdir -p "$(dirname "$OUT")"

# The runtimes must carry the same translation units as wasi-sdk's own build.
# This catches the reduced archive that shipped in r1/r2 (no streams, locale or
# mutex) before it reaches a consumer, which would fail at link time on
# Standard_Dump's std::stringstream.
check_members() {
    local lib="$1"
    local reference="$SYSROOT/lib/$WASI_TARGET/eh/$lib"
    if [ ! -f "$reference" ]; then
        echo "check-eh-probe: no $reference; skipping the member diff" >&2
        return 0
    fi

    local expected actual report
    report="$(mktemp)"
    if ! diff -u \
        <(llvm-ar t "$reference" | sort) \
        <(llvm-ar t "$RUNTIMES/lib/$lib" | sort) > "$report"; then
        echo "check-eh-probe: $RUNTIMES/lib/$lib members differ from wasi-sdk's:" >&2
        cat "$report" >&2
        rm -f "$report"
        echo "check-eh-probe: the runtimes are incomplete (streams/locale/mutex?)" >&2
        exit 1
    fi
    rm -f "$report"
    echo "check-eh-probe: $lib members match wasi-sdk's eh build"
}

for lib in libc++.a libc++abi.a; do
    check_members "$lib"
done

# Symbols the archive must define; the member diff is the general check, this
# names the failures people actually hit. nm's output goes to a file: piping it
# into `grep -q` lets grep exit early, nm dies with SIGPIPE, and `pipefail`
# turns that into a false failure.
NM_OUT="$(mktemp)"
llvm-nm --defined-only "$RUNTIMES/lib/libc++.a" > "$NM_OUT" 2>/dev/null || true
for symbol in \
    'basic_ostreamIcNS_11char_traitsIcEEElsEd' \
    'ios_base6getlocEv' \
    'mutex4lockEv'; do
    if ! grep -q "$symbol" "$NM_OUT"; then
        echo "check-eh-probe: libc++.a defines no '$symbol'" >&2
        rm -f "$NM_OUT"
        exit 1
    fi
done
rm -f "$NM_OUT"

clang++ --target="$WASI_TARGET" --sysroot="$SYSROOT" $FLAGS \
    -nostdlib++ -L"$RUNTIMES/lib" \
    -lc++ -lc++abi -lunwind -lsetjmp \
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
    if grep -q 'memory\.atomic' "$WAT_FILE"; then
        echo "check-eh-probe: $OUT emits memory.atomic.* instructions" >&2
        echo "check-eh-probe: the runtimes were built for the threads target" >&2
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
    for probe in eh_probe simd_probe streams_probe mutex_probe setjmp_probe; do
        result="$(invoke "$probe" || true)"
        if [ "$result" != "1" ]; then
            echo "check-eh-probe: $probe returned '$result', expected 1" >&2
            exit 1
        fi
    done
fi

echo "check-eh-probe: ok — $OUT uses modern EH, a complete libc++, and SIMD"
