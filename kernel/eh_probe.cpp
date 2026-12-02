// Modern exception-handling and SIMD acceptance probe.
//
// Linked against the libc++/libc++abi that `scripts/build-runtimes.sh` builds
// with `-fwasm-exceptions -mllvm -wasm-use-legacy-eh=false`. A legacy-EH
// runtime fails `wasmtime run -W exceptions=y` before this code even runs, and
// `wasm-objdump -d` reveals the legacy `try` instruction.
//
// Both functions return 1 on success; `scripts/check-eh-probe.sh` asserts it.

#include <wasm_simd128.h>

extern "C" __attribute__((export_name("eh_probe"))) int eh_probe() {
    try {
        throw 7;
    } catch (int value) {
        return value == 7 ? 1 : 2;
    }
    return 0;
}

extern "C" __attribute__((export_name("simd_probe"))) int simd_probe() {
    v128_t a = wasm_i32x4_splat(1);
    v128_t b = wasm_i32x4_splat(2);
    v128_t c = wasm_i32x4_add(a, b);
    return wasm_i32x4_extract_lane(c, 0) == 3 ? 1 : 0;
}
