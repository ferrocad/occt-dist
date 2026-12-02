#!/usr/bin/env bash
# Download and verify the pinned OCCT source tarball.
#
# Environment:
#   SRC  extraction directory (default: target/occt-src)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
eval "$(python3 "$ROOT/scripts/lock_env.py")"
SRC="${SRC:-$ROOT/target/occt-src}"
TARBALL="$ROOT/target/occt-source.tar.gz"

mkdir -p "$ROOT/target"

if [ -f "$SRC/src/FoundationClasses/TKernel/Standard/Standard.hxx" ]; then
    echo "fetch-occt: reusing $SRC"
    exit 0
fi

echo "fetch-occt: downloading $OCCT_TARBALL"
curl -sSL -o "$TARBALL" "$OCCT_TARBALL"

echo "$OCCT_SHA256  $TARBALL" | sha256sum -c -

rm -rf "$SRC"
mkdir -p "$SRC"
tar xzf "$TARBALL" --strip-components=1 -C "$SRC"
echo "fetch-occt: extracted OCCT $OCCT_VERSION ($OCCT_COMMIT) to $SRC"
