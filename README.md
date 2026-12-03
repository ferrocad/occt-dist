# occt-dist

First-party [OpenCASCADE Technology][occt] (OCCT) distribution for FerroCAD:
pinned source, reproducible native and WebAssembly builds, machine-readable
manifests, and Sigstore attestations.

> **Status: Phase 1 scaffold.** The pipeline below is defined but has not yet
> produced a green release. The first milestone is the modern exception-handling
> (`exnref`) WebAssembly toolchain, which replaces the legacy-EH cadrum tarball
> the workspace consumes today. The architecture and acceptance gates live in
> [`ferrocad/ferrocad_occt_cxx`][spec] (`docs/occt-wasm-spec-v2.md` and
> `docs/occt-wasm-spikes.md`).

## Artifacts

Released on `v*` tags. Each link is the permanent `latest/download` asset URL;
it resolves once the first release exists.

| Target | Linkage | Contents | Release asset |
| --- | --- | --- | --- |
| WebAssembly (`wasm32-unknown-unknown`, exnref + SIMD) | static | `include/opencascade/`, `lib/libTK*.a`, modern-EH `libc++.a`/`libc++abi.a`, `libunwind.a` | [`occt-8.0.1-wasm32-unknown-unknown-exnref-abi1.tar.gz`](https://github.com/ferrocad/occt-dist/releases/latest/download/occt-8.0.1-wasm32-unknown-unknown-exnref-abi1.tar.gz) |
| Linux x86_64 (`x86_64-unknown-linux-gnu`) | shared | `include/opencascade/`, `lib/libTK*.so` | [`occt-8.0.1-x86_64-unknown-linux-gnu-shared-abi1.tar.gz`](https://github.com/ferrocad/occt-dist/releases/latest/download/occt-8.0.1-x86_64-unknown-linux-gnu-shared-abi1.tar.gz) |
| Windows x86_64 (`x86_64-pc-windows-msvc`) | shared | `inc/`, `win64/*/bin/*.dll`, import `TK*.lib` | [`occt-8.0.1-x86_64-pc-windows-msvc-shared-abi1.tar.gz`](https://github.com/ferrocad/occt-dist/releases/latest/download/occt-8.0.1-x86_64-pc-windows-msvc-shared-abi1.tar.gz) |
| macOS arm64 (`aarch64-apple-darwin`) | shared | `include/opencascade/`, `lib/libTK*.dylib` | [`occt-8.0.1-aarch64-apple-darwin-shared-abi1.tar.gz`](https://github.com/ferrocad/occt-dist/releases/latest/download/occt-8.0.1-aarch64-apple-darwin-shared-abi1.tar.gz) |
| macOS x86_64 (`x86_64-apple-darwin`) | shared | `include/opencascade/`, `lib/libTK*.dylib` | [`occt-8.0.1-x86_64-apple-darwin-shared-abi1.tar.gz`](https://github.com/ferrocad/occt-dist/releases/latest/download/occt-8.0.1-x86_64-apple-darwin-shared-abi1.tar.gz) |

Each release also publishes `manifest-wasm-<target>.json` and
`manifest-native-<triple>.json` (OCCT source pin, toolchain, flags, toolkits,
SHA-256 and size per asset) plus SLSA build provenance from
`actions/attest-build-provenance`.

The **final freestanding kernel** (`.wasm`, `.wasm.br`, zero imports) is linked
by the consuming crates (`ferrocad_occt_wasm` + `ferrocad_wasm`), because the
WASI stubs that keep the module import-free are Rust and live there. This
repository ships the linkable prefix those crates consume.

## Why a separate repository

- OCCT is large and rebuilt rarely; a kernel change must not rebuild the world.
- The WebAssembly toolchain (modern-EH `libc++`/`libc++abi`) is independent of
  the Rust workspace and is the expensive, cacheable half.
- Releases are the provenance origin: GitHub Releases + `actions/attest-build-provenance`
  (SLSA Build L3 target). Browsers/desktops pin the artifact digest; native
  loaders verify the attestation before use.

The roadmap also anticipates a thin `ferrocad/occt` fork for the patch queue.
Until that repository exists, `occt.lock` pins `Open-Cascade-SAS/OCCT` directly;
switching the lock's `source.repository` to the fork is a deliberate, reviewed
change (see `PATCHES.md` in the fork when it lands).

## Pipeline

```text
occt.lock
   │
   ├─ scripts/fetch-tools.sh ────────────► target/tools (wasi-sdk, Binaryen, Wasmtime)
   │
   ├─ scripts/fetch-occt.sh ─────────────► target/occt-src (verified tarball)
   │        └─ scripts/prepare-occt-wasi.py ─► __wasi__ branches for the headless modules
   │
   ├─ scripts/build-runtimes.sh ─────────► target/runtimes  (modern-EH libc++/libc++abi)
   │        └─ kernel/eh_probe.cpp ──────► eh-probe.wasm (Wasmtime + V8 gate)
   │
   ├─ scripts/build-wasm.sh ─────────────► target/artifacts/occt-*-wasm32-*.tar.gz
   │
   └─ scripts/build-native.sh ───────────► target/artifacts/occt-*-<triple>-*.tar.gz
```

`scripts/manifest.py` writes the JSON next to each artifact. CI (`.github/workflows/build.yml`)
runs the three jobs, then attests the artifacts. `.github/workflows/release.yml`
publishes them on a `v*` tag.

### The modern-EH gate

`build-runtimes.sh` rebuilds `libc++abi` and `libc++` from the LLVM revision the
pinned wasi-sdk was built from, with:

```text
-fwasm-exceptions -mllvm -wasm-use-legacy-eh=false -msimd128
```

`kernel/eh_probe.cpp` then links against them and must:

1. return `1` from `eh_probe()` (a thrown and caught `int`) under Wasmtime 51
   with `-W exceptions=y`;
2. return `1` from `simd_probe()` and show `v128` in `wasm-opt --print`;
3. contain no legacy `try` instruction (the failure mode of the cadrum sysroot).

If the probe fails, the artifact is not released: a legacy-EH prefix would
silently keep the workspace on the `--translate-to-exnref` bridge.

### WASI source patch queue

OCCT 8.0.1 has `__EMSCRIPTEN__` branches but no `__wasi__` ones, so a plain
wasi-sdk compile stops at `umask`/`mkdtemp` in TKernel. `scripts/prepare-occt-wasi.py`
applies the small, tagged patch queue that lets the headless modules build under
`wasm32-wasip1`: the signal machinery and file locking are stubbed, `/proc`, host
identity and `syslog` return neutral values, and the Emscripten branches are
extended to wasi where they already do the right thing.

Every edit carries a `// occt-wasi: <tag>` marker, so re-running is a no-op and
an upstream change fails loudly. `tools/test_prepare_wasi.py` covers the
convergence and failure modes; the patched TKernel/STEP sources are
syntax-checked against the pinned wasi-sdk before CI builds the full prefix.
When the thin `ferrocad/occt` fork lands, this table becomes its `PATCHES.md`.

## Toolchain pins

`occt.lock` is the single source of truth: OCCT version/tag/commit/tarball
SHA-256, the wasi-sdk / LLVM / Binaryen / Wasmtime releases (each pinned by
SHA-256), and the module selection. Update it deliberately; CI reads it and
nothing else should hard-code a version.

Everything comes from upstream releases: OCCT from `Open-Cascade-SAS/OCCT`, the
compiler from `WebAssembly/wasi-sdk`, `wasm-opt` from `WebAssembly/binaryen`, and
the probe runtime from `bytecodealliance/wasmtime`. There is no third-party
image or prebuilt kernel in the provenance chain. The wasi-sdk 33.0 release is
the same toolchain the workspace's `ghcr.io/lzpel/...` image wraps
(`VERSION 33.0+m`, LLVM `4434dabb`, wasi-libc `161b3195`), so the consuming crates
see the identical compiler without depending on that image here.

## Local use

On any Linux host with `git`, `curl`, `cmake`, `ninja`, `python3`, `tar` and
`xz` (the wasm build does not need Rust or a container):

```sh
scripts/fetch-tools.sh
. target/tools/env.sh
scripts/fetch-occt.sh
scripts/build-runtimes.sh
scripts/build-wasm.sh
scripts/build-native.sh
```

`target/artifacts/` then holds the tarballs and manifests. The scripts are
idempotent: `target/` is reused, and `fetch-occt.sh` verifies the pinned hash
before extracting.

## Layout

```text
occt.lock                  pins (source, toolchain, modules)
manifest.schema.json       artifact manifest schema
cmake/wasm-toolchain.cmake wasm32-wasip1 toolchain file
kernel/eh_probe.cpp        exnref + SIMD acceptance probe
scripts/                   fetch, build, package, manifest
tools/test_manifest.py     unit tests for the manifest tool
.github/workflows/         build matrix and release
```

## License

The scripts in this repository are LGPL-2.1-or-later. The built artifacts
contain OCCT, which is LGPL-2.1 with the Open CASCADE exception; see
[`NOTICE`](NOTICE). Downstream use must preserve those notices and relinking
rights, as the roadmap requires for every provider.

[occt]: https://dev.opencascade.org/
[spec]: https://github.com/ferrocad/ferrocad_occt_cxx
