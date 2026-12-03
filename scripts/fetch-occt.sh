#!/usr/bin/env bash
# Download and verify the pinned OCCT source tarball.
#
# The extraction directory records the pin it came from, so bumping `occt.lock`
# (or reusing a checkout of a different release) re-downloads instead of
# building the wrong tree.
#
# Environment:
#   SRC  extraction directory (default: target/occt-src)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
eval "$(python3 "$ROOT/scripts/lock_env.py")"
SRC="${SRC:-$ROOT/target/occt-src}"
TARBALL="$ROOT/target/occt-source.tar.gz"
PIN="$OCCT_VERSION $OCCT_COMMIT $OCCT_SHA256"
PIN_FILE="$SRC/.occt-source"

mkdir -p "$ROOT/target"

if [ -f "$PIN_FILE" ] && [ "$(cat "$PIN_FILE")" = "$PIN" ] &&
    [ -f "$SRC/src/FoundationClasses/TKernel/Standard/Standard.hxx" ]; then
    echo "fetch-occt: reusing $SRC ($OCCT_VERSION)"
    exit 0
fi

echo "fetch-occt: downloading $OCCT_TARBALL"
curl -sSL -o "$TARBALL" "$OCCT_TARBALL"

echo "$OCCT_SHA256  $TARBALL" | sha256sum -c -

rm -rf "$SRC"
mkdir -p "$SRC"
tar xzf "$TARBALL" --strip-components=1 -C "$SRC"
printf '%s\n' "$PIN" > "$PIN_FILE"
echo "fetch-occt: extracted OCCT $OCCT_VERSION ($OCCT_COMMIT) to $SRC"
