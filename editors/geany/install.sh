#!/bin/sh
# Install the Larkin filetypes, LSP client config and snippets into Geany.
# Idempotent: existing user files are backed up once before being replaced.
set -eu

REPO_ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
SRC="$REPO_ROOT/editors/geany"
DEST="${GEANY_CONFIG_DIR:-$HOME/.config/geany}"

[ -f "$SRC/filedefs/filetypes.Larkin.conf" ] || {
    echo "geany: missing $SRC/filedefs/filetypes.Larkin.conf" >&2
    exit 1
}

mkdir -p "$DEST/filedefs" "$DEST/plugins/lsp"

install_file() {
    src=$1
    dst=$2
    if [ -f "$dst" ] && ! cmp -s "$src" "$dst"; then
        [ -f "$dst.larkin-backup" ] || cp "$dst" "$dst.larkin-backup"
    fi
    cp "$src" "$dst"
}

install_file "$SRC/filetype_extensions.conf" "$DEST/filetype_extensions.conf"
install_file "$SRC/filedefs/filetypes.Larkin.conf" "$DEST/filedefs/filetypes.Larkin.conf"
install_file "$SRC/filedefs/filetypes.LarkinHeader.conf" "$DEST/filedefs/filetypes.LarkinHeader.conf"
install_file "$SRC/snippets.conf" "$DEST/snippets.conf"

# Resolve the absolute checkout path in the LSP server command.
sed "s|@LARKIN_REPO@|$REPO_ROOT|g" \
    "$SRC/plugins/lsp/lsp.conf" > "$DEST/plugins/lsp/lsp.conf.tmp"
install_file "$DEST/plugins/lsp/lsp.conf.tmp" "$DEST/plugins/lsp/lsp.conf"
rm -f "$DEST/plugins/lsp/lsp.conf.tmp"

echo "geany: Larkin filetypes, LSP config and snippets installed in $DEST"
echo "geany: enable Tools -> Plugin Manager -> LSP Client, then restart Geany"
