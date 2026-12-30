#!/usr/bin/env sh
# Install a prebuilt larkin-cpp from GitHub Releases — no compiler needed.
#
#   curl -fsSL https://raw.githubusercontent.com/StarShadow114/larkin/develop/tools/install-release.sh | sh
#
# Options (env vars):
#   LARKIN_VERSION   release tag, default: latest
#   LARKIN_BIN_DIR   install directory, default: ~/.local/bin
#   LARKIN_REPO      owner/repo, default: StarShadow114/larkin
set -eu

REPO="${LARKIN_REPO:-StarShadow114/larkin}"
BIN_DIR="${LARKIN_BIN_DIR:-$HOME/.local/bin}"
VERSION="${LARKIN_VERSION:-latest}"

case "$(uname -m)" in
  x86_64|amd64) ARCH=amd64 ;;
  aarch64|arm64) ARCH=arm64 ;;
  *) echo "error: no prebuilt larkin-cpp for $(uname -m) (amd64 / arm64 only)" >&2
     echo "       build from source with ./cpp/build.sh" >&2
     exit 1 ;;
esac

if [ "$VERSION" = "latest" ]; then
  API="https://api.github.com/repos/$REPO/releases/latest"
else
  API="https://api.github.com/repos/$REPO/releases/tags/$VERSION"
fi

echo "larkin-cpp installer: $REPO ($ARCH, $VERSION)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

# Resolve the matching tarball and its checksum from the release assets.
if command -v curl >/dev/null 2>&1; then
  curl -fsSL "$API" -o "$tmp/release.json"
elif command -v wget >/dev/null 2>&1; then
  wget -qO "$tmp/release.json" "$API"
else
  echo "error: curl or wget is required" >&2; exit 1
fi

python3 - "$tmp/release.json" "$ARCH" > "$tmp/assets" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
arch = sys.argv[2]
assets = d.get("assets", [])
tarball = next((a["browser_download_url"] for a in assets
                if a["name"].endswith(f"-linux-{arch}.tar.gz")), None)
if not tarball:
    print("error: no linux-%s asset in release %s" %
          (arch, d.get("tag_name", "?")), file=sys.stderr)
    sys.exit(1)
sums = next((a["browser_download_url"] for a in assets
             if a["name"] == tarball.rsplit("/", 1)[-1] + ".sha256"), None)
print(tarball)
print(sums or "")
PY
tarball="$(sed -n '1p' "$tmp/assets")"
sums="$(sed -n '2p' "$tmp/assets")"
name="$(basename "$tarball")"

fetch() {
  if command -v curl >/dev/null 2>&1; then curl -fsSL "$1" -o "$2"
  else wget -qO "$2" "$1"; fi
}
fetch "$tarball" "$tmp/$name"
if [ -n "$sums" ]; then
  fetch "$sums" "$tmp/$name.sha256"
  (cd "$tmp" && sha256sum -c "$name.sha256") || {
    echo "error: sha256 mismatch" >&2; exit 1; }
  echo "sha256: ok"
else
  echo "warning: release has no .sha256 asset, skipping verification" >&2
fi

tar -xzf "$tmp/$name" -C "$tmp"
mkdir -p "$BIN_DIR"
cp "$tmp/${name%.tar.gz}/larkin-cpp" "$BIN_DIR/larkin-cpp"
chmod 755 "$BIN_DIR/larkin-cpp"
# The renderer walks up from the executable looking for messages/en.yml,
# so install the tables one level above the bin directory.
share="$(dirname "$BIN_DIR")/messages"
if mkdir -p "$share" 2>/dev/null && cp -r "$tmp/${name%.tar.gz}/messages/." "$share/" 2>/dev/null; then
  echo "messages: $share"
else
  echo "warning: could not install message tables; " \
       "set LARKIN_MESSAGES to a messages/ directory" >&2
fi
echo "installed: $BIN_DIR/larkin-cpp"
"$BIN_DIR/larkin-cpp" --version
echo "next: larkin-cpp new hello"
