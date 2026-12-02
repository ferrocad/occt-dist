# Toolchain for building OCCT for `wasm32-wasip1` with modern wasm EH.
#
# `WASI_SYSROOT` and `RUNTIMES_PREFIX` are set by `scripts/build-wasm.sh`; the
# compiler is the pinned cross image's clang. `RUNTIMES_PREFIX` holds the
# modern-EH libc++/libc++abi built by `scripts/build-runtimes.sh`, which the
# build script puts ahead of the sysroot on the link line.

set(CMAKE_SYSTEM_NAME WASI)
set(CMAKE_SYSTEM_VERSION 1)
set(CMAKE_SYSTEM_PROCESSOR wasm32)

set(CMAKE_C_COMPILER clang)
set(CMAKE_CXX_COMPILER clang++)
set(CMAKE_C_COMPILER_TARGET wasm32-wasip1)
set(CMAKE_CXX_COMPILER_TARGET wasm32-wasip1)
set(CMAKE_AR ar)
set(CMAKE_RANLIB ranlib)

if(NOT DEFINED ENV{WASI_SYSROOT})
  message(FATAL_ERROR "WASI_SYSROOT must point at wasi-sdk/share/wasi-sysroot")
endif()
set(CMAKE_SYSROOT "$ENV{WASI_SYSROOT}")

set(CMAKE_FIND_ROOT_PATH "$ENV{WASI_SYSROOT}" "$ENV{RUNTIMES_PREFIX}")
set(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)
set(CMAKE_FIND_ROOT_PATH_MODE_LIBRARY ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_INCLUDE ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_PACKAGE ONLY)

# OCCT's try_compile probes cannot link a wasm executable during configuration.
set(CMAKE_TRY_COMPILE_TARGET_TYPE STATIC_LIBRARY)

set(CMAKE_CROSSCOMPILING_EMULATOR "")
