#!/usr/bin/env python3
"""Guard the black-and-white, motion-heavy static site and its delivery.

Checks that the site is a pure greyscale theme, carries a real amount of
animation, references only files it ships, documents the release installer,
and that the Pages / Release workflows are wired to it.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
CSS = SITE / "style.css"
HTML = SITE / "index.html"
JS = SITE / "main.js"

MIN_KEYFRAMES = 15
MIN_ANIMATIONS = 20


def fail(msg: str) -> int:
    print(f"FAIL {msg}", file=sys.stderr)
    return 1


def greyscale_violations(text: str) -> list[str]:
    bad = []
    # 3/6/8-digit hex colours must be pure greyscale (R == G == B).
    for m in re.finditer(r"#([0-9a-fA-F]{3,8})\b", text):
        h = m.group(1)
        if len(h) == 3:
            r, g, b = (int(c * 2, 16) for c in h)
        elif len(h) == 6:
            r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
        elif len(h) == 8:
            r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
        else:
            continue
        if max(r, g, b) - min(r, g, b) > 6:  # near-greyscale is fine
            bad.append(m.group(0))
    # rgb()/rgba() must be greyscale too.
    for m in re.finditer(r"rgba?\(([^)]*)\)", text):
        parts = [p.strip() for p in m.group(1).split(",")]
        if len(parts) >= 3:
            try:
                vals = [int(float(p)) for p in parts[:3]]
            except ValueError:
                continue
            if max(vals) - min(vals) > 6:
                bad.append(m.group(0))
    for word in ("hsl(", "blue", "green", "orange", "purple", "cyan"):
        if word in text.lower():
            bad.append(word)
    if re.search(r"\bred\b", text, re.I):
        bad.append("red")
    return bad


def main() -> int:
    for p in (HTML, CSS, JS, SITE / ".nojekyll"):
        if not p.is_file():
            return fail(f"missing {p.relative_to(ROOT)}")
    html = HTML.read_text(encoding="utf-8")
    css = CSS.read_text(encoding="utf-8")
    js = JS.read_text(encoding="utf-8")

    bad = greyscale_violations(css)
    if bad:
        return fail(f"non-greyscale colour(s) in style.css: {sorted(set(bad))}")

    keyframes = re.findall(r"@keyframes\s+([\w-]+)", css)
    animations = re.findall(r"animation\s*:", css)
    if len(keyframes) < MIN_KEYFRAMES:
        return fail(f"only {len(keyframes)} keyframes (< {MIN_KEYFRAMES})")
    if len(animations) < MIN_ANIMATIONS:
        return fail(f"only {len(animations)} animation declarations "
                    f"(< {MIN_ANIMATIONS})")
    print(f"  animations: {len(keyframes)} keyframes, "
          f"{len(animations)} declarations, greyscale only")

    for ref in re.findall(r'(?:href|src)="([^"]+)"', html):
        if ref.startswith(("http", "#", "mailto:", "data:")):
            continue
        if not (SITE / ref).is_file():
            return fail(f"index.html references missing file {ref}")

    for token in ('name="viewport"', "prefers-reduced-motion",
                  "IntersectionObserver", "osdev", "--asm",
                  "install-release.sh", "83 / 83"):
        if token not in html + css + js:
            return fail(f"site missing contract token {token!r}")

    if "releases" not in html:
        return fail("download section must link to GitHub Releases")
    print("  content: viewport, reduced-motion, osdev, --asm, installer, "
          "releases link, 83/83")

    pages = (ROOT / ".github" / "workflows" / "pages.yml").read_text()
    if "upload-pages-artifact" not in pages or "path: site" not in pages:
        return fail("pages.yml does not deploy site/")
    if "deploy-pages" not in pages or "pages: write" not in pages:
        return fail("pages.yml missing deploy-pages / permissions")
    release = (ROOT / ".github" / "workflows" / "release.yml").read_text()
    for token in ("ubuntu-24.04-arm", "ubuntu-24.04", "sha256sum",
                  "larkin-cpp", "softprops/action-gh-release"):
        if token not in release:
            return fail(f"release.yml missing {token!r}")
    print("  delivery: Pages workflow deploys site/, Release workflow "
          "builds amd64 + arm64 with sha256")

    inst = ROOT / "tools" / "install-release.sh"
    r = subprocess.run(["sh", "-n", str(inst)], capture_output=True, text=True)
    if r.returncode != 0:
        return fail(f"install-release.sh syntax: {r.stderr.strip()}")
    text = inst.read_text()
    for token in ("browser_download_url", "sha256sum -c", "LARKIN_MESSAGES",
                  "--version"):
        if token not in text:
            return fail(f"install-release.sh missing {token!r}")
    print("  installer: sh -n clean, checksum verified, messages installed")

    print("site check passed (black & white, animation-heavy, Pages + Release)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
