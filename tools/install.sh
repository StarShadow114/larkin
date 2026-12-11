#!/usr/bin/env bash
# Install the Larkin CLI on PATH by symlinking bin/larkin.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
target="${1:-/usr/local/bin/larkin}"
ln -sf "$here/bin/larkin" "$target"
echo "installed: $target -> $here/bin/larkin"
