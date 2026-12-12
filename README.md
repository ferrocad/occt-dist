# occt-dist

OpenCASCADE Technology (OCCT) builds for FerroCAD — pinned from upstream
source, reproducible across native and WebAssembly targets, and signed with
Sigstore attestations.

> **Status:** Releases: [`v8.0.2-r3`](https://github.com/ferrocad/occt-dist/releases/tag/v8.0.2-r3)
> (current, OCCT 8.0.2 with kernel exceptions enabled and the `TopoDS_Shape` /
> offset null guards), [`v8.0.2-r1`](https://github.com/ferrocad/occt-dist/releases/tag/v8.0.2-r1)
> and [`v8.0.1-r1`](https://github.com/ferrocad/occt-dist/releases/tag/v8.0.1-r1)
> (first release). The modern `exnref`/SIMD toolchain has replaced the
> legacy-EH `cadrum` tarball; build recipes are pinned in `occt.lock`, and every
> release carries manifests, CycloneDX SBOMs and SLSA provenance. See
> `ferrocad_occt_cxx/docs/occt-wasm-spec-v2.md` and
> `docs/occt-wasm-spike-results.md` there for the architecture and measurements.
>
> **Known issue (wasm prefix):** the C++ runtimes in the wasm asset are built
> with the std-streams/threads/localization groups disabled, so `libc++.a` has no
> `ios`/`ostream`/`mutex`, and OCCT's objects reference `setjmp` without
> `-mllvm -wasm-enable-sjlj`. A consumer that pulls in `Standard_Dump` therefore
> cannot link yet; the native assets are unaffected. A fixed wasm release is
> pending — see the spec's §8.2.

## Artifacts

Published on `v*` tags. Every release provides:

* **Modern-EH WASI and native builds:** static WebAssembly (`exnref` + SIMD)
  libraries with rebuilt `libc++`/`libc++abi`, and native shared libraries for
  Linux, Windows and macOS.
* **Upstream OCCT source:** built directly from `Open-Cascade-SAS/OCCT`
  releases pinned by SHA-256 — no third-party prebuilts or container images in
  the chain.
* **Clean provenance:** machine-readable manifests (`manifest-wasm-<target>.json`,
  `manifest-native-<triple>.json`) with pins, flags, toolkits and hashes, a
  CycloneDX 1.6 SBOM per artifact (`sbom-<asset>.cdx.json`), paired with SLSA
  build provenance via `actions/attest-build-provenance`.

| Target | Linkage | Contents | Release asset |
| :--- | :--- | :--- | :--- |
| **WebAssembly** (`wasm32-unknown-unknown`, `exnref` + SIMD) | Static | `include/opencascade/`, `lib/libTK*.a`, modern-EH `libc++.a`/`libc++abi.a`, `libunwind.a` | [`occt-8.0.2-wasm32-unknown-unknown-exnref-abi1.tar.gz`](https://github.com/ferrocad/occt-dist/releases/latest/download/occt-8.0.2-wasm32-unknown-unknown-exnref-abi1.tar.gz) |
| **Linux x86_64** (`x86_64-unknown-linux-gnu`) | Shared | `include/opencascade/`, `lib/libTK*.so` | [`occt-8.0.2-x86_64-unknown-linux-gnu-shared-abi1.tar.gz`](https://github.com/ferrocad/occt-dist/releases/latest/download/occt-8.0.2-x86_64-unknown-linux-gnu-shared-abi1.tar.gz) |
| **Windows x86_64** (`x86_64-pc-windows-msvc`) | Shared | `inc/`, `win64/*/bin/*.dll`, import `TK*.lib` | [`occt-8.0.2-x86_64-pc-windows-msvc-shared-abi1.tar.gz`](https://github.com/ferrocad/occt-dist/releases/latest/download/occt-8.0.2-x86_64-pc-windows-msvc-shared-abi1.tar.gz) |
| **macOS arm64** (`aarch64-apple-darwin`) | Shared | `include/opencascade/`, `lib/libTK*.dylib` | [`occt-8.0.2-aarch64-apple-darwin-shared-abi1.tar.gz`](https://github.com/ferrocad/occt-dist/releases/latest/download/occt-8.0.2-aarch64-apple-darwin-shared-abi1.tar.gz) |
| **macOS x86_64** (`x86_64-apple-darwin`) | Shared | `include/opencascade/`, `lib/libTK*.dylib` | [`occt-8.0.2-x86_64-apple-darwin-shared-abi1.tar.gz`](https://github.com/ferrocad/occt-dist/releases/latest/download/occt-8.0.2-x86_64-apple-darwin-shared-abi1.tar.gz) |

*This repo ships the linkable C++ prefix. The final freestanding `.wasm` kernel
is linked downstream by `ferrocad_occt_wasm` and `ferrocad_wasm`, where the Rust
WASI stubs live.*

## How it works

`occt.lock` pins upstream OCCT, `wasi-sdk`, LLVM, Binaryen and Wasmtime by
SHA-256.

1. **Fetch and patch:** pull the pinned source and toolchains, then apply a
   small tagged patch queue that stubs unsupported POSIX/host calls for WASI and
   hardens the kernel boundary (`prepare-occt-robust.py`: live
   `Standard_NullObject` guards on `TopoDS_Shape`'s accessors, a null result
   from a collapsed offset is reported as not-done, and an angle-based internal
   face is corroborated with the solid classifier). Release builds pass
   `-DBUILD_RELEASE_DISABLE_EXCEPTIONS=OFF`, so OCCT's library-internal
   `Standard_*_Raise_if` checks stay active.

   The same three fixes are committed on the `ferrocad/OCCT` fork's
   `ferrocad/8.0.2` branch, based on upstream `V8_0_2`. The tagged queue remains
   the build-time mirror while `occt.lock` still points at the upstream
   tarball; switching the lock to a fork release is a separate release step.
2. **Build and verify runtimes:** rebuild `libc++`/`libc++abi` with modern
   `exnref` exceptions and SIMD, then verify them with `kernel/eh_probe.cpp`
   under Wasmtime 51 — the release is blocked if any legacy `try` remains.
3. **Package and attest:** compile the OCCT toolkits, write the JSON manifest
   and SBOM, and publish attested tarballs via GitHub Actions.

## CI

Branch builds restore the installed OCCT prefixes from the Actions cache when
`scripts/prefix_stamp.py` shows every input (lock, patch queue, toolchain file,
build scripts, modern-EH runtimes) is unchanged. Release builds pass
`cache: false`, so the tarballs they attest are compiled from source in that
run; only the C++ runtimes may come from the cache, and `kernel/eh_probe.cpp`
re-verifies them under Wasmtime before the OCCT build starts.

## Building locally

On any Linux machine with `git`, `curl`, `cmake`, `ninja`, `python3`, `tar` and
`xz` (no Rust or Docker needed for the Wasm build):

```sh
scripts/fetch-tools.sh
. target/tools/env.sh
scripts/fetch-occt.sh
scripts/build-runtimes.sh
scripts/build-wasm.sh
scripts/build-native.sh
```

## License

Scripts are LGPL-2.1-or-later. Artifacts contain OCCT under LGPL-2.1 with the
Open CASCADE exception; see [`LICENSE`](LICENSE) and [`NOTICE`](NOTICE).
