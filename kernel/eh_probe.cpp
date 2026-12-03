// Modern exception-handling, runtime-completeness and SIMD acceptance probe.
//
// Linked against the libunwind/libc++/libc++abi that `scripts/build-runtimes.sh`
// builds with `-fwasm-exceptions -fexceptions -mllvm -wasm-use-legacy-eh=false`
// and `-mllvm -wasm-enable-sjlj`. The checks in `scripts/check-eh-probe.sh`
// assert, for the linked module:
//
//   * modern EH (`try_table`, no legacy `try`) — a legacy-EH runtime fails
//     `wasmtime run -W exceptions=y` before this code even runs;
//   * no `memory.atomic.*` (the runtimes stay on the non-threads target);
//   * a complete C++ runtime: `<sstream>` (which drags in the locale/ostream
//     members), `std::mutex`, and `setjmp`/`longjmp`;
//   * SIMD.
//
// Every probe returns 1 on success and 0 (or another non-1 code) on failure.

#include <setjmp.h>
#include <mutex>
#include <sstream>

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

// Exercises the stream/locale/ostream members. A reduced libc++ links this file
// but fails here at link time on `basic_ostream<char>::operator<<`.
extern "C" __attribute__((export_name("streams_probe"))) int streams_probe() {
    std::ostringstream text;
    text << std::fixed << 1.5 << '/' << 42;
    return text.str() == "1.500000/42" ? 1 : 0;
}

// Exercises `mutex.cpp` / `mutex_destructor.cpp`. No atomics may be emitted:
// the target is `wasm32-wasip1`, never `wasm32-wasip1-threads`.
extern "C" __attribute__((export_name("mutex_probe"))) int mutex_probe() {
    static std::mutex guard;
    std::lock_guard<std::mutex> lock(guard);
    return 1;
}

// Exercises LLVM's `-mllvm -wasm-enable-sjlj` lowering plus wasi-libc's
// `libsetjmp.a`: OCCT's `OCC_CATCH_SIGNALS` expands to `setjmp()` on Unix, so a
// kernel built without the flag links a call to a symbol nothing defines.
static jmp_buf g_jump_target;
static volatile int g_jump_stage;

extern "C" __attribute__((export_name("setjmp_probe"))) int setjmp_probe() {
    g_jump_stage = 0;
    int value = setjmp(g_jump_target);
    if (value == 0) {
        g_jump_stage = 1;
        longjmp(g_jump_target, 42);
        return 0; // not reached
    }
    return (value == 42 && g_jump_stage == 1) ? 1 : 0;
}
