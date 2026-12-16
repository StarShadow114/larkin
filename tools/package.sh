#!/usr/bin/env bash
# Package the complete Larkin delivery as a zip archive.
#
# IMPORTANT: the archive intentionally includes the .git directory (requested by
# the project owner), plus the full source, docs, tests and examples.  Only
# build outputs, incremental caches and Python byte-code caches are excluded.
set -euo pipefail
repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
dest="${1:-/sdcard/Download/DSH-Go}"
version="$(cd "$repo_root" && python3 -c 'from larkin import __version__; print(__version__)')"
mkdir -p "$dest"
archive="$dest/larkin-${version}.zip"
rm -f "$archive"
python3 - "$repo_root" "$archive" <<'PY'
import os, sys, zipfile
from pathlib import Path

root = Path(sys.argv[1]).resolve()
archive = Path(sys.argv[2])
skip_dirs = {".larkin-cache", ".larkin-venv", "build", "__pycache__", ".pytest_cache", ".mypy_cache",
             ".eggs", "node_modules"}
skip_suffixes = (".pyc", ".pyo")
count = 0
with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = Path(dirpath).relative_to(root)
        dirnames[:] = sorted(d for d in dirnames if d not in skip_dirs)
        # Include .git even though it is hidden.
        for name in sorted(filenames):
            if name.endswith(skip_suffixes):
                continue
            path = Path(dirpath) / name
            arcname = str(rel_dir / name) if str(rel_dir) != "." else name
            zf.write(path, arcname)
            count += 1
print(f"packaged {count} files")
PY
echo "archive: $archive"
python3 - "$archive" <<'PY'
import sys, zipfile
names = zipfile.ZipFile(sys.argv[1]).namelist()
has_git = any(n == ".git" or n.startswith(".git/") for n in names)
has_head = ".git/HEAD" in names
elfs = [n for n in names if n.startswith("dist/elf/larkin-")]
print(f"contains .git: {has_git} (HEAD: {has_head}); total entries: {len(names)}; ELF launchers: {len(elfs)}")
PY
if [ -d "$repo_root/dist/elf" ]; then
  mkdir -p "$dest/larkin-elf-${version}"
  cp -f "$repo_root/dist/elf"/larkin-* "$dest/larkin-elf-${version}/"
  echo "ELF launchers copied to $dest/larkin-elf-${version}/"
fi
