"""Unit tests for ``larkin.lmm`` (the Larkin Module Manager).

Every test runs offline against temporary directories: registries are local
folders built from archives produced by :func:`larkin.lmm.pack_project` (or by
hand for the malformed cases), and configurations are lightweight fake config
objects so the tests do not depend on the project loader's optional fields.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import io
import json
import os
import tempfile
import types
import unittest
import urllib.error
import zipfile
from pathlib import Path
from unittest import mock

from larkin import lmm
from larkin.diag import DiagnosticBag

_WATCHED_ENV = (
    "LMM_REGISTRY",
    "LMM_VENV",
    "LMM_TIMEOUT",
    "GITHUB_TOKEN",
    "GH_TOKEN",
)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _codes(bag: DiagnosticBag):
    return [diag.code for diag in bag.diagnostics]


def _diag(bag: DiagnosticBag, code: str):
    matches = [diag for diag in bag.diagnostics if diag.code == code]
    return matches[0] if matches else None


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _package_project(
    base: Path,
    name: str,
    version: str,
    *,
    deps=None,
    src=None,
    readme=None,
    license_text=None,
    extra_yml: str = "",
    suffix: str = "",
) -> Path:
    """Create a minimal Larkin package project and return its root."""
    root = Path(base) / f"proj_{name}_{version}{suffix}"
    root.mkdir(parents=True, exist_ok=True)
    lines = [
        f"name: {name}",
        f"version: {json.dumps(version)}",
        f"description: {json.dumps('description of ' + name)}",
        "lang: en",
        "entry: src/mod.lk",
        f"output: build/{name}",
    ]
    if deps:
        lines.append("packages:")
        for dep_name in sorted(deps):
            lines.append(f"  {dep_name}: {json.dumps(deps[dep_name])}")
    text = "\n".join(lines) + "\n" + extra_yml
    _write(root / "project.yml", text)
    files = src if src is not None else {
        "src/mod.lk": f'export fn greet() -> Str {{ "hello from {name}" }}\n'
    }
    for relative, content in files.items():
        _write(root / relative, content)
    if readme is not None:
        _write(root / "README.md", readme)
    if license_text is not None:
        _write(root / "LICENSE", license_text)
    return root


def _pack(root: Path, output=None) -> Path:
    bag = DiagnosticBag()
    result = lmm.pack_project(root, output, bag)
    if result is None:
        raise AssertionError(
            f"pack_project failed for {root}: {[(d.code, d.args) for d in bag.diagnostics]}"
        )
    return result


class Registry:
    """Helper that builds a local lmm registry directory."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.index = {
            "format": "larkin-index",
            "format_version": 1,
            "packages": {},
        }

    def add_bytes(
        self,
        name: str,
        version: str,
        data: bytes,
        *,
        deps=None,
        sha=None,
        file_rel=None,
        description: str = "",
        write_file: bool = True,
    ) -> None:
        relative = file_rel or f"packages/{name}/{name}-{version}.lm"
        if write_file:
            target = self.root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        entry = {
            "file": relative,
            "sha256": sha if sha is not None else _sha256(data),
            "dependencies": dict(deps or {}),
        }
        package = self.index["packages"].setdefault(
            name, {"description": description, "versions": {}}
        )
        package["versions"][version] = entry

    def add_lm(self, lm_path: Path) -> bytes:
        manifest = lmm.read_package_manifest(lm_path)
        data = Path(lm_path).read_bytes()
        self.add_bytes(
            manifest["name"],
            manifest["version"],
            data,
            deps=manifest["dependencies"],
            description=manifest.get("description", ""),
        )
        return data

    def write(self) -> Path:
        path = _write(
            self.root / "index.json",
            json.dumps(self.index, indent=2, sort_keys=True) + "\n",
        )
        return path


def _fake_config(
    root: Path,
    packages=None,
    *,
    registry="https://example.invalid/registry",
    venv=None,
    timeout=5.0,
    config_path=None,
):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    lmm_options = types.SimpleNamespace(
        registry=registry,
        venv=venv or lmm.DEFAULT_VENV,
        timeout=timeout,
    )
    package_map = {}
    for name, requirement in (packages or {}).items():
        package_map[name] = types.SimpleNamespace(
            name=name, version=requirement, registry=None
        )
    return types.SimpleNamespace(
        root=root,
        config_path=config_path,
        entry=root / "src" / "main.lk",
        name="consumer",
        version="0.1.0",
        description="consumer project",
        authors=[],
        packages=package_map,
        dependencies={},
        raw={},
        lmm=lmm_options,
    )


def _run_main(argv):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = lmm.main(argv)
    return code, out.getvalue(), err.getvalue()


def _consumer_project(base: Path, name: str = "consumer", *, registry=None, packages=None) -> Path:
    """Write a real consumer project (for project.yml + CLI tests)."""
    root = Path(base) / name
    root.mkdir(parents=True, exist_ok=True)
    lines = [
        "# consumer project header comment",
        "name: consumer",
        "version: 0.1.0",
        'description: "consumer project"',
        "lang: en",
        "entry: src/main.lk",
        "output: build/consumer",
    ]
    if packages is not None:
        if not packages:
            lines.append("packages: {}")
        else:
            lines.append("packages:")
            for dep_name in sorted(packages):
                spec = packages[dep_name]
                if isinstance(spec, str):
                    requirement, dep_registry = spec, None
                elif isinstance(spec, (tuple, list)):
                    requirement = spec[0] if spec else "*"
                    dep_registry = spec[1] if len(spec) > 1 else None
                elif isinstance(spec, dict):
                    requirement = spec.get("version", "*")
                    dep_registry = spec.get("registry")
                else:
                    requirement, dep_registry = "*", None
                if requirement is None:
                    requirement = "*"
                if dep_registry is None:
                    lines.append(f"  {dep_name}: {json.dumps(requirement)}")
                else:
                    lines.append(f"  {dep_name}:")
                    lines.append(f"    version: {json.dumps(requirement)}")
                    lines.append(f"    registry: {json.dumps(dep_registry)}")
    lines.append("# trailing comment")
    if registry is not None:
        lines.append("lmm:")
        lines.append(f"  registry: {json.dumps(str(registry))}")
    _write(root / "project.yml", "\n".join(lines) + "\n")
    _write(
        root / "src" / "main.lk",
        "fn main() -> Void {\n    println(\"consumer\")\n}\n",
    )
    return root


class _LmmTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._saved_env = {key: os.environ.pop(key, None) for key in _WATCHED_ENV}
        self.addCleanup(self._restore_env)
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)

    def _restore_env(self) -> None:
        for key, value in self._saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


# ---------------------------------------------------------------------------
# Packing and archive validation
# ---------------------------------------------------------------------------


class PackTests(_LmmTestCase):
    def test_pack_is_deterministic_and_manifest_is_complete(self) -> None:
        project = _package_project(
            self.base,
            "util",
            "1.2.3",
            deps={"base": "1.0.0", "extra": "*"},
            src={
                "src/mod.lk": 'export fn greet() -> Str { "hi" }\n',
                "src/helper.lk": 'export fn name() -> Str { "util" }\n',
                "src/sub/deep.lk": "export fn deep() -> Int { 1 }\n",
                "src/notes.txt": "not shipped\n",
            },
            readme="# util\n",
            license_text="MIT\n",
            extra_yml="authors:\n  - Tester\n",
        )
        first = _pack(project, self.base / "first.lm")
        second = _pack(project, self.base / "second.lm")
        self.assertEqual(first.read_bytes(), second.read_bytes())

        manifest = lmm.read_package_manifest(first)
        self.assertEqual(manifest["format"], "larkin-lm")
        self.assertEqual(manifest["format_version"], 1)
        self.assertEqual(manifest["name"], "util")
        self.assertEqual(manifest["version"], "1.2.3")
        self.assertEqual(manifest["description"], "description of util")
        self.assertEqual(manifest["authors"], ["Tester"])
        self.assertTrue(manifest["larkin"].startswith("0.2.4"))
        self.assertEqual(
            manifest["dependencies"], {"base": "1.0.0", "extra": "*"}
        )
        expected_files = sorted(
            [
                "README.md",
                "LICENSE",
                "src/helper.lk",
                "src/mod.lk",
                "src/sub/deep.lk",
            ]
        )
        self.assertEqual(manifest["files"], expected_files)

        with zipfile.ZipFile(first) as archive:
            infos = archive.infolist()
            names = [info.filename for info in infos]
            self.assertEqual(
                names, sorted(names)
            )
            self.assertIn(lmm.MANIFEST_NAME, names)
            self.assertEqual(
                sorted(names), sorted(expected_files + [lmm.MANIFEST_NAME])
            )
            self.assertNotIn("src/notes.txt", names)
            for info in infos:
                self.assertEqual(info.date_time, (1980, 1, 1, 0, 0, 0))
                self.assertEqual(info.compress_type, zipfile.ZIP_DEFLATED)

        # Default output goes to <project>/dist/<name>-<version>.lm
        bag = DiagnosticBag()
        default_path = lmm.pack_project(project, None, bag)
        self.assertEqual(bag.errors, [])
        self.assertEqual(
            default_path, project / "dist" / "util-1.2.3.lm"
        )
        self.assertEqual(default_path.read_bytes(), first.read_bytes())

        # The archive validates and extracts cleanly.
        target = self.base / "extracted"
        manifest2 = lmm.validate_package(first, DiagnosticBag())
        self.assertEqual(manifest2["name"], "util")
        self.assertEqual(lmm.validate_package(self.base / "missing.lm", DiagnosticBag()), None)

    def test_pack_rejects_missing_project_file(self) -> None:
        empty = self.base / "empty"
        empty.mkdir()
        bag = DiagnosticBag()
        self.assertIsNone(lmm.pack_project(empty, None, bag))
        self.assertIn("E0601", _codes(bag))

    def test_pack_rejects_invalid_name_and_version(self) -> None:
        bad_name = _package_project(self.base, "Bad", "1.0.0", suffix="_badname")
        # Rewrite the name to an invalid identifier.
        _write(bad_name / "project.yml", 'name: "Bad-Name"\nversion: "1.0.0"\nentry: src/mod.lk\n')
        bag = DiagnosticBag()
        self.assertIsNone(lmm.pack_project(bad_name, None, bag))
        diag = _diag(bag, "E1203")
        self.assertIsNotNone(diag)
        self.assertIn("invalid package name", diag.args["reason"])

        bad_version = _package_project(self.base, "util", "1.0.0", suffix="_badver")
        _write(bad_version / "project.yml", 'name: "util"\nversion: "v1.0"\nentry: src/mod.lk\n')
        bag = DiagnosticBag()
        self.assertIsNone(lmm.pack_project(bad_version, None, bag))
        diag = _diag(bag, "E1203")
        self.assertIsNotNone(diag)
        self.assertIn("invalid package version", diag.args["reason"])

    def test_pack_rejects_path_or_git_dependencies(self) -> None:
        sibling = self.base / "lib"
        sibling.mkdir()
        project = _package_project(
            self.base,
            "dep_pkg",
            "1.0.0",
            suffix="_dep",
            extra_yml="dependencies:\n  lib:\n    path: ../lib\n",
        )
        bag = DiagnosticBag()
        self.assertIsNone(lmm.pack_project(project, None, bag))
        diag = _diag(bag, "E1203")
        self.assertIsNotNone(diag)
        self.assertIn("path/git dependencies", diag.args["reason"])
        self.assertIn("lib", diag.args["reason"])

    def test_pack_requires_sources(self) -> None:
        project = self.base / "nosrc"
        _write(
            project / "project.yml",
            'name: "nosrc"\nversion: "1.0.0"\nentry: src/mod.lk\n',
        )
        _write(project / "src" / "notes.txt", "nothing\n")
        bag = DiagnosticBag()
        self.assertIsNone(lmm.pack_project(project, None, bag))
        diag = _diag(bag, "E1203")
        self.assertIsNotNone(diag)
        self.assertIn("no .lk source files", diag.args["reason"])

    def test_pack_includes_docs_markdown_and_ignores_other_files(self) -> None:
        project = _package_project(
            self.base, "docpkg", "1.0.0", suffix="_docs", readme="# docpkg\n"
        )
        primer = "# ASM primer\n\nhello\n"
        _write(project / "docs" / "ASM-PRIMER.md", primer)
        _write(project / "docs" / "guide" / "faq.md", "# FAQ\n")
        _write(project / "docs" / "notes.txt", "ignored\n")
        _write(project / "docs" / ".hidden.md", "ignored\n")
        _write(project / "docs" / ".hidden" / "x.md", "ignored\n")
        _write(project / "foo.md", "ignored top level\n")
        archive = _pack(project, self.base / "docs.lm")
        manifest = lmm.read_package_manifest(archive)
        self.assertEqual(
            manifest["files"],
            [
                "README.md",
                "docs/ASM-PRIMER.md",
                "docs/guide/faq.md",
                "src/mod.lk",
            ],
        )
        with zipfile.ZipFile(archive) as zf:
            self.assertEqual(
                sorted(zf.namelist()),
                [
                    "README.md",
                    "docs/ASM-PRIMER.md",
                    "docs/guide/faq.md",
                    "larkin-package.json",
                    "src/mod.lk",
                ],
            )
            self.assertEqual(
                zf.read("docs/ASM-PRIMER.md").decode("utf-8"), primer
            )
        # The docs-carrying archive validates and extracts cleanly.
        validation_bag = DiagnosticBag()
        validated = lmm.validate_package(archive, validation_bag)
        self.assertEqual(validation_bag.diagnostics, [])
        self.assertEqual(validated["name"], "docpkg")


def _raw_zip(entries, *, symlinks=(), extra_infos=()):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries:
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            archive.writestr(info, data)
        for name, target in symlinks:
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.external_attr = 0o120777 << 16
            archive.writestr(info, target)
        for info, data in extra_infos:
            archive.writestr(info, data)
    return buffer.getvalue()


def _manifest_bytes(name="util", version="1.0.0", files=None, **overrides):
    manifest = {
        "format": "larkin-lm",
        "format_version": 1,
        "name": name,
        "version": version,
        "description": "test",
        "authors": [],
        "larkin": "0.2.4",
        "dependencies": {},
        "files": list(files) if files is not None else ["src/mod.lk"],
    }
    manifest.update(overrides)
    return json.dumps(manifest, sort_keys=True).encode("utf-8")


RAW_GITHUB = "https://raw.githubusercontent.com/StarShadow114/larkin-packages/main"


class _Response:
    """Minimal context-manager response for fake ``urlopen`` calls."""

    def __init__(self, body: bytes, status: int = 200) -> None:
        self._body = body
        self.status = status

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False


class _FakeGitHub:
    """Stateful offline stand-in for ``larkin.lmm._github_request``."""

    def __init__(
        self,
        *,
        login: str = "tester",
        base_sha: str = "base-sha-123",
        index=None,
        owner: str = "StarShadow114",
        repo: str = "larkin-packages",
        branch: str = "main",
        patch_error=None,
        pr_number: int = 9,
    ) -> None:
        self.login = login
        self.base_sha = base_sha
        self.index = index
        self.owner = owner
        self.repo = repo
        self.branch = branch
        self.patch_error = patch_error
        self.pr_number = pr_number
        self.calls = []  # list of (method, url, payload)
        self.put_files = {}
        self.put_branches = {}
        self.created_refs = []
        self.pr_payload = None

    def __call__(self, method, url, token, payload=None, timeout=30.0):
        self.calls.append((method, url, payload))
        api = "https://api.github.com"
        if method == "GET" and url == f"{api}/user":
            return {"login": self.login}
        if method == "POST" and url == f"{api}/repos/{self.owner}/{self.repo}/forks":
            return {"full_name": f"{self.login}/{self.repo}"}
        if (
            method == "GET"
            and url
            == f"{api}/repos/{self.owner}/{self.repo}/git/ref/heads/{self.branch}"
        ):
            return {"object": {"sha": self.base_sha}}
        if (
            method == "PATCH"
            and url
            == f"{api}/repos/{self.login}/{self.repo}/git/refs/heads/{self.branch}"
        ):
            if self.patch_error is not None:
                raise lmm._GitHubError(self.patch_error)
            return {"object": {"sha": self.base_sha}}
        if (
            method == "POST"
            and url == f"{api}/repos/{self.login}/{self.repo}/git/refs"
        ):
            self.created_refs.append(payload)
            return {"ref": payload.get("ref")}
        if (
            method == "GET"
            and url
            == f"{api}/repos/{self.owner}/{self.repo}/contents/index.json"
            f"?ref={self.branch}"
        ):
            if self.index is None:
                raise lmm._GitHubError(
                    f"GitHub API GET {url} failed: HTTP 404 not found"
                )
            encoded = base64.b64encode(
                json.dumps(self.index).encode("utf-8")
            ).decode("ascii")
            return {"content": encoded, "encoding": "base64"}
        prefix = f"{api}/repos/{self.login}/{self.repo}/contents/"
        if method == "PUT" and url.startswith(prefix):
            relative = url[len(prefix):]
            self.put_files[relative] = base64.b64decode(payload["content"])
            self.put_branches[relative] = payload.get("branch")
            return {"content": {"path": relative}}
        if (
            method == "POST"
            and url == f"{api}/repos/{self.owner}/{self.repo}/pulls"
        ):
            self.pr_payload = payload
            return {
                "html_url": (
                    f"https://github.com/{self.owner}/{self.repo}/pull/"
                    f"{self.pr_number}"
                )
            }
        raise AssertionError(f"unexpected GitHub API call: {method} {url}")


class ArchiveValidationTests(_LmmTestCase):
    def _check_invalid(self, data: bytes, expected_reason: str) -> None:
        path = _write(self.base / "bad.lm", "")
        path.write_bytes(data)
        bag = DiagnosticBag()
        self.assertIsNone(lmm.validate_package(path, bag))
        diag = _diag(bag, "E1203")
        self.assertIsNotNone(diag, f"expected E1203, got {_codes(bag)}")
        self.assertEqual(diag.args["path"], str(path))
        self.assertIn(expected_reason, diag.args["reason"])

    def test_accepts_minimal_valid_archive(self) -> None:
        data = _raw_zip(
            [
                (
                    lmm.MANIFEST_NAME,
                    _manifest_bytes(
                        files=["README.md", "LICENSE", "src/mod.lk", "src/readme.lki"]
                    ),
                ),
                ("src/mod.lk", b"export fn x() -> Int { 1 }\n"),
                ("src/readme.lki", b"key: value\n"),
                ("README.md", b"# readme\n"),
                ("LICENSE", b"MIT\n"),
            ]
        )
        path = _write(self.base / "ok.lm", "")
        path.write_bytes(data)
        bag = DiagnosticBag()
        manifest = lmm.validate_package(path, bag)
        self.assertEqual(bag.diagnostics, [])
        self.assertEqual(manifest["name"], "util")

    def test_accepts_docs_markdown_entries(self) -> None:
        docs_dir = zipfile.ZipInfo("docs/", date_time=(1980, 1, 1, 0, 0, 0))
        docs_dir.external_attr = 0o040755 << 16
        guide_dir = zipfile.ZipInfo(
            "docs/guide/", date_time=(1980, 1, 1, 0, 0, 0)
        )
        guide_dir.external_attr = 0o040755 << 16
        files = [
            "README.md",
            "docs/ASM-PRIMER.md",
            "docs/guide/faq.md",
            "src/mod.lk",
        ]
        data = _raw_zip(
            [
                (lmm.MANIFEST_NAME, _manifest_bytes(files=files)),
                ("src/mod.lk", b"export fn x() -> Int { 1 }\n"),
                ("README.md", b"# readme\n"),
                ("docs/ASM-PRIMER.md", b"# primer\n"),
                ("docs/guide/faq.md", b"# faq\n"),
            ],
            extra_infos=[(docs_dir, b""), (guide_dir, b"")],
        )
        path = _write(self.base / "docs-ok.lm", "")
        path.write_bytes(data)
        bag = DiagnosticBag()
        manifest = lmm.validate_package(path, bag)
        self.assertEqual(bag.diagnostics, [])
        self.assertEqual(manifest["files"], files)

    def test_rejects_disallowed_docs_entries(self) -> None:
        # Wrong extension under docs/.
        self._check_invalid(
            _raw_zip(
                [
                    (
                        lmm.MANIFEST_NAME,
                        _manifest_bytes(
                            files=["docs/notes.txt", "src/mod.lk"]
                        ),
                    ),
                    ("src/mod.lk", b""),
                    ("docs/notes.txt", b"x"),
                ]
            ),
            "not allowed",
        )
        # Top-level Markdown that is neither README.md nor LICENSE.
        self._check_invalid(
            _raw_zip(
                [
                    (
                        lmm.MANIFEST_NAME,
                        _manifest_bytes(files=["guide.md", "src/mod.lk"]),
                    ),
                    ("src/mod.lk", b""),
                    ("guide.md", b"x"),
                ]
            ),
            "not allowed",
        )
        # Hidden or empty path segments under docs/.
        for hidden in (
            "docs/.hidden.md",
            "docs/.hidden/guide.md",
            "docs/.md",
            "docs/sub/.md",
        ):
            self._check_invalid(
                _raw_zip(
                    [
                        (
                            lmm.MANIFEST_NAME,
                            _manifest_bytes(files=[hidden, "src/mod.lk"]),
                        ),
                        ("src/mod.lk", b""),
                        (hidden, b"x"),
                    ]
                ),
                "not allowed",
            )
        # Traversal disguised as a docs entry is still an unsafe path.
        self._check_invalid(
            _raw_zip(
                [
                    (
                        lmm.MANIFEST_NAME,
                        _manifest_bytes(files=["docs/../evil.md", "src/mod.lk"]),
                    ),
                    ("src/mod.lk", b""),
                    ("docs/../evil.md", b"x"),
                ]
            ),
            "unsafe entry path",
        )
        # A directory entry outside src/ and docs/ is still rejected.
        bad_dir = zipfile.ZipInfo("other/", date_time=(1980, 1, 1, 0, 0, 0))
        bad_dir.external_attr = 0o040755 << 16
        self._check_invalid(
            _raw_zip(
                [
                    (lmm.MANIFEST_NAME, _manifest_bytes(files=["src/mod.lk"])),
                    ("src/mod.lk", b""),
                ],
                extra_infos=[(bad_dir, b"")],
            ),
            "directory entry `other/` is not allowed",
        )

    def test_rejects_traversal_and_absolute_entries(self) -> None:
        data = _raw_zip(
            [
                (lmm.MANIFEST_NAME, _manifest_bytes()),
                ("src/mod.lk", b""),
                ("../evil.txt", b"x"),
            ]
        )
        self._check_invalid(data, "unsafe entry path")
        data = _raw_zip(
            [
                (lmm.MANIFEST_NAME, _manifest_bytes()),
                ("src/mod.lk", b""),
                ("/etc/passwd", b"x"),
            ]
        )
        self._check_invalid(data, "unsafe entry path")

    def test_rejects_unknown_entries(self) -> None:
        data = _raw_zip(
            [
                (lmm.MANIFEST_NAME, _manifest_bytes()),
                ("src/mod.lk", b""),
                ("evil.txt", b"x"),
            ]
        )
        self._check_invalid(data, "not allowed")
        data = _raw_zip(
            [
                (lmm.MANIFEST_NAME, _manifest_bytes()),
                ("src/mod.lk", b""),
                ("src/notes.txt", b"x"),
            ]
        )
        self._check_invalid(data, "not allowed")
        data = _raw_zip(
            [
                (lmm.MANIFEST_NAME, _manifest_bytes()),
                ("src/mod.lk", b""),
                ("other/mod.lk", b""),
            ]
        )
        self._check_invalid(data, "not allowed")

    def test_rejects_symlink_and_device_entries(self) -> None:
        data = _raw_zip(
            [
                (lmm.MANIFEST_NAME, _manifest_bytes()),
                ("src/mod.lk", b""),
            ],
            symlinks=[("src/link.lk", "/etc/passwd")],
        )
        self._check_invalid(data, "symbolic link")
        # A character device entry must be rejected too.
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr(lmm.MANIFEST_NAME, _manifest_bytes())
            archive.writestr("src/mod.lk", "")
            info = zipfile.ZipInfo("src/dev.lk", date_time=(1980, 1, 1, 0, 0, 0))
            info.external_attr = 0o020644 << 16
            archive.writestr(info, "x")
        self._check_invalid(buffer.getvalue(), "not a regular file")

    def test_rejects_duplicate_entries(self) -> None:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr(lmm.MANIFEST_NAME, _manifest_bytes())
            archive.writestr("src/mod.lk", b"a")
            archive.writestr("src/mod.lk", b"b")
        self._check_invalid(buffer.getvalue(), "duplicate archive entry")

    def test_rejects_invalid_manifests(self) -> None:
        self._check_invalid(
            _raw_zip([("src/mod.lk", b"")]), "missing `larkin-package.json`"
        )
        self._check_invalid(
            _raw_zip(
                [
                    (lmm.MANIFEST_NAME, b"not json"),
                    ("src/mod.lk", b""),
                ]
            ),
            "not valid JSON",
        )
        self._check_invalid(
            _raw_zip(
                [
                    (lmm.MANIFEST_NAME, _manifest_bytes(format="other")),
                    ("src/mod.lk", b""),
                ]
            ),
            "manifest format",
        )
        self._check_invalid(
            _raw_zip(
                [
                    (lmm.MANIFEST_NAME, _manifest_bytes(format_version=9)),
                    ("src/mod.lk", b""),
                ]
            ),
            "format_version",
        )
        self._check_invalid(
            _raw_zip(
                [
                    (lmm.MANIFEST_NAME, _manifest_bytes(name="Bad-Name")),
                    ("src/mod.lk", b""),
                ]
            ),
            "invalid package name",
        )
        self._check_invalid(
            _raw_zip(
                [
                    (lmm.MANIFEST_NAME, _manifest_bytes(version="nope")),
                    ("src/mod.lk", b""),
                ]
            ),
            "invalid package version",
        )
        self._check_invalid(
            _raw_zip(
                [
                    (lmm.MANIFEST_NAME, _manifest_bytes(files=[])),
                    ("src/mod.lk", b""),
                ]
            ),
            "does not match",
        )
        self._check_invalid(
            _raw_zip(
                [
                    (lmm.MANIFEST_NAME, _manifest_bytes(dependencies={"Bad": "*"})),
                    ("src/mod.lk", b""),
                ]
            ),
            "invalid dependency name",
        )

    def test_rejects_not_a_zip(self) -> None:
        self._check_invalid(b"this is not a zip file", "not a readable ZIP")

    def test_enforces_entry_and_size_limits(self) -> None:
        data = _raw_zip(
            [
                (lmm.MANIFEST_NAME, _manifest_bytes(files=["src/a.lk", "src/b.lk"])),
                ("src/a.lk", b"a"),
                ("src/b.lk", b"b"),
            ]
        )
        with mock.patch.object(lmm, "MAX_ARCHIVE_ENTRIES", 2):
            self._check_invalid(data, "too many archive entries")
        with mock.patch.object(lmm, "MAX_ARCHIVE_BYTES", 10):
            self._check_invalid(data, "64 MiB")


class RegistryCandidateTests(_LmmTestCase):
    """Offline tests for raw GitHub registry candidate ordering and headers."""

    def test_raw_github_candidates_put_api_first_for_index(self) -> None:
        candidates = lmm._registry_candidates(RAW_GITHUB, self.base, "index.json")
        self.assertEqual(
            candidates,
            [
                "https://api.github.com/repos/StarShadow114/larkin-packages/"
                "contents/index.json?ref=main",
                RAW_GITHUB + "/index.json",
                "https://github.com/StarShadow114/larkin-packages/raw/main/"
                "index.json",
                "https://cdn.jsdelivr.net/gh/StarShadow114/larkin-packages@main/"
                "index.json",
            ],
        )

    def test_raw_github_candidates_put_api_first_for_archives(self) -> None:
        relative = "packages/x/x-1.0.0.lm"
        candidates = lmm._registry_candidates(RAW_GITHUB, self.base, relative)
        self.assertEqual(
            candidates,
            [
                "https://api.github.com/repos/StarShadow114/larkin-packages/"
                "contents/" + relative + "?ref=main",
                RAW_GITHUB + "/" + relative,
                "https://github.com/StarShadow114/larkin-packages/raw/main/"
                + relative,
                "https://cdn.jsdelivr.net/gh/StarShadow114/larkin-packages@main/"
                + relative,
            ],
        )

    def test_raw_github_candidates_use_branch_and_quote_api_path(self) -> None:
        registry = "https://raw.githubusercontent.com/owner/repo/dev"
        candidates = lmm._registry_candidates(registry, self.base, "index.json")
        self.assertEqual(
            candidates[0],
            "https://api.github.com/repos/owner/repo/contents/index.json?ref=dev",
        )
        self.assertEqual(candidates[1], registry + "/index.json")
        self.assertEqual(
            candidates[2], "https://github.com/owner/repo/raw/dev/index.json"
        )
        self.assertEqual(
            candidates[3], "https://cdn.jsdelivr.net/gh/owner/repo@dev/index.json"
        )
        quoted = lmm._registry_candidates(
            registry, self.base, "packages/my pkg/my pkg-1.0.0.lm"
        )
        self.assertEqual(
            quoted,
            [
                "https://api.github.com/repos/owner/repo/contents/"
                "packages/my%20pkg/my%20pkg-1.0.0.lm?ref=dev",
                registry + "/packages/my pkg/my pkg-1.0.0.lm",
                "https://github.com/owner/repo/raw/dev/packages/my pkg/"
                "my pkg-1.0.0.lm",
                "https://cdn.jsdelivr.net/gh/owner/repo@dev/packages/my pkg/"
                "my pkg-1.0.0.lm",
            ],
        )

    def test_non_github_and_local_registries_have_single_candidate(self) -> None:
        other = "https://example.com/registry"
        self.assertEqual(
            lmm._registry_candidates(other, self.base, "index.json"),
            [other + "/index.json"],
        )
        local = str(self.base / "local-reg")
        self.assertEqual(
            lmm._registry_candidates(local, self.base, "index.json"),
            [str(Path(local) / "index.json")],
        )
        file_url = "file://" + local
        self.assertEqual(
            lmm._registry_candidates(file_url, self.base, "index.json"),
            [str(Path(local) / "index.json")],
        )

    def test_read_registry_file_sends_api_accept_header_and_falls_back(self) -> None:
        config = _fake_config(self.base / "consumer", {}, registry=RAW_GITHUB)
        ctx = lmm._Ctx(config, DiagnosticBag())
        seen = []

        def fake_urlopen(request, timeout=None):
            seen.append(
                (request.full_url, request.get_header("Accept"), timeout)
            )
            if request.full_url.startswith("https://api.github.com/"):
                raise urllib.error.HTTPError(
                    request.full_url, 502, "bad gateway", None, None
                )
            return _Response(b'{"format":"larkin-index"}')

        with mock.patch.object(
            lmm.urllib.request, "urlopen", side_effect=fake_urlopen
        ):
            data = ctx.read_registry_file(RAW_GITHUB, "index.json")
        self.assertEqual(data, b'{"format":"larkin-index"}')
        self.assertEqual(
            [entry[0] for entry in seen],
            [
                "https://api.github.com/repos/StarShadow114/larkin-packages/"
                "contents/index.json?ref=main",
                RAW_GITHUB + "/index.json",
            ],
        )
        self.assertEqual(seen[0][1], "application/vnd.github.raw+json")
        self.assertEqual(seen[1][1], "*/*")
        self.assertEqual(seen[0][2], 5.0)

    def test_read_registry_file_archive_uses_api_first_and_falls_back(
        self,
    ) -> None:
        relative = "packages/x/x-1.0.0.lm"
        api_url = (
            "https://api.github.com/repos/StarShadow114/larkin-packages/"
            "contents/" + relative + "?ref=main"
        )
        config = _fake_config(self.base / "consumer", {}, registry=RAW_GITHUB)
        ctx = lmm._Ctx(config, DiagnosticBag())
        seen = []

        def fake_ok(request, timeout=None):
            seen.append(
                (request.full_url, request.get_header("Accept"), timeout)
            )
            return _Response(b"archive-bytes")

        with mock.patch.object(
            lmm.urllib.request, "urlopen", side_effect=fake_ok
        ):
            data = ctx.read_registry_file(RAW_GITHUB, relative)
        self.assertEqual(data, b"archive-bytes")
        # Archives are fetched through the Contents API first, using the raw
        # media type (the same Accept header as for the index).
        self.assertEqual(
            seen, [(api_url, "application/vnd.github.raw+json", 5.0)]
        )

        # When the API fails (rate limit, outage, ...) the raw CDN is the next
        # fallback and receives the plain `*/*` Accept header.
        seen.clear()

        def fake_fallback(request, timeout=None):
            seen.append((request.full_url, request.get_header("Accept")))
            if request.full_url.startswith("https://api.github.com/"):
                raise urllib.error.HTTPError(
                    request.full_url, 503, "service unavailable", None, None
                )
            return _Response(b"fallback-archive")

        with mock.patch.object(
            lmm.urllib.request, "urlopen", side_effect=fake_fallback
        ):
            data = ctx.read_registry_file(RAW_GITHUB, relative)
        self.assertEqual(data, b"fallback-archive")
        self.assertEqual(
            [entry[0] for entry in seen],
            [api_url, RAW_GITHUB + "/" + relative],
        )
        self.assertEqual(
            [entry[1] for entry in seen],
            ["application/vnd.github.raw+json", "*/*"],
        )

    def test_index_fetch_prefers_contents_api(self) -> None:
        config = _fake_config(self.base / "consumer", {}, registry=RAW_GITHUB)
        ctx = lmm._Ctx(config, DiagnosticBag())
        index = {
            "format": "larkin-index",
            "format_version": 1,
            "packages": {
                "mathx": {
                    "description": "math",
                    "versions": {
                        "1.0.0": {
                            "file": "packages/mathx/mathx-1.0.0.lm",
                            "sha256": "a" * 64,
                            "dependencies": {},
                        }
                    },
                }
            },
        }
        body = json.dumps(index).encode("utf-8")
        seen = []

        def fake_urlopen(request, timeout=None):
            seen.append((request.full_url, request.get_header("Accept")))
            return _Response(body)

        with mock.patch.object(
            lmm.urllib.request, "urlopen", side_effect=fake_urlopen
        ):
            fetched = ctx.index(RAW_GITHUB)
        self.assertEqual(fetched, index)
        self.assertEqual(len(seen), 1)
        self.assertEqual(
            seen[0][0],
            "https://api.github.com/repos/StarShadow114/larkin-packages/"
            "contents/index.json?ref=main",
        )
        self.assertEqual(seen[0][1], "application/vnd.github.raw+json")


# ---------------------------------------------------------------------------
# Registry, resolution and installation
# ---------------------------------------------------------------------------


class InstallTests(_LmmTestCase):
    def _setup_registry(self) -> Path:
        registry_dir = self.base / "registry"
        registry = Registry(registry_dir)
        for version in ("1.0.0", "2.0.0"):
            project = _package_project(self.base, "util", version)
            registry.add_lm(_pack(project))
        registry.write()
        return registry_dir

    def test_install_exact_version_and_venv_layout(self) -> None:
        registry_dir = self._setup_registry()
        consumer = self.base / "consumer"
        config = _fake_config(consumer, {"util": "1.0.0"}, registry=str(registry_dir))
        bag = DiagnosticBag()
        result = lmm.ensure_installed(config, bag)
        self.assertEqual(bag.diagnostics, [])
        self.assertEqual(sorted(result), ["util"])
        package = result["util"]
        self.assertEqual(package.version, "1.0.0")
        self.assertTrue(package.valid)
        self.assertEqual(package.path, consumer / ".larkin-venv" / "packages" / "util")
        self.assertEqual(package.source_root, package.path / "src")
        self.assertTrue((package.source_root / "mod.lk").is_file())
        self.assertTrue((package.path / lmm.MANIFEST_NAME).is_file())
        self.assertEqual(package.source, str(registry_dir))
        self.assertEqual(package.dependencies, {})
        self.assertEqual(lmm.package_roots(config), {"util": package.source_root})

        database_path = consumer / ".larkin-venv" / "packages.json"
        database = json.loads(database_path.read_text(encoding="utf-8"))
        self.assertEqual(database["format"], "larkin-venv")
        self.assertEqual(database["format_version"], 1)
        record = database["packages"]["util"]
        self.assertEqual(record["version"], "1.0.0")
        self.assertRegex(record["sha256"], r"^[0-9a-f]{64}$")
        self.assertEqual(record["source"], str(registry_dir))
        self.assertEqual(record["dependencies"], {})
        self.assertTrue(
            (consumer / ".larkin-venv" / "cache" / "util-1.0.0.lm").is_file()
        )
        self.assertFalse((consumer / ".larkin-venv" / "lock").exists())
        self.assertEqual(lmm.venv_root(config), consumer / ".larkin-venv")

    def test_install_extracts_package_docs(self) -> None:
        project = _package_project(
            self.base, "docpkg", "1.0.0", suffix="_docs", readme="# docpkg\n"
        )
        primer = "# ASM primer\n\n寄存器与内存。\n"
        _write(project / "docs" / "ASM-PRIMER.md", primer)
        _write(project / "docs" / "guide" / "faq.md", "# FAQ\n")
        registry_dir = self.base / "registry"
        registry = Registry(registry_dir)
        registry.add_lm(_pack(project))
        registry.write()
        consumer = self.base / "consumer_docs"
        config = _fake_config(
            consumer, {"docpkg": "1.0.0"}, registry=str(registry_dir)
        )
        bag = DiagnosticBag()
        result = lmm.ensure_installed(config, bag)
        self.assertEqual(bag.diagnostics, [])
        package = result["docpkg"]
        self.assertTrue(package.valid)
        extracted = package.path / "docs" / "ASM-PRIMER.md"
        self.assertTrue(extracted.is_file())
        self.assertEqual(extracted.read_text(encoding="utf-8"), primer)
        self.assertEqual(
            (
                package.path / "docs" / "guide" / "faq.md"
            ).read_text(encoding="utf-8"),
            "# FAQ\n",
        )
        self.assertEqual(
            (package.path / "README.md").read_text(encoding="utf-8"), "# docpkg\n"
        )
        self.assertEqual(
            sorted(lmm.package_roots(config)), ["docpkg"]
        )

    def test_latest_and_star_pick_highest_semver(self) -> None:
        registry_dir = self.base / "registry"
        registry = Registry(registry_dir)
        for version in ("1.0.0", "1.9.0", "1.10.0", "2.0.0-rc.1", "2.0.0"):
            project = _package_project(self.base, "util", version)
            registry.add_lm(_pack(project))
        registry.write()
        for requirement in ("*", "latest"):
            consumer = self.base / f"consumer_{requirement.replace('*', 'star')}"
            config = _fake_config(
                consumer, {"util": requirement}, registry=str(registry_dir)
            )
            bag = DiagnosticBag()
            result = lmm.ensure_installed(config, bag)
            self.assertEqual(bag.diagnostics, [])
            self.assertEqual(result["util"].version, "2.0.0")

    def test_transitive_dependencies_are_installed(self) -> None:
        registry_dir = self.base / "registry"
        registry = Registry(registry_dir)
        registry.add_lm(_pack(_package_project(self.base, "base", "1.0.0")))
        registry.add_lm(
            _pack(
                _package_project(self.base, "middle", "1.0.0", deps={"base": "*"})
            )
        )
        registry.add_lm(
            _pack(
                _package_project(
                    self.base, "app", "1.0.0", deps={"middle": "1.0.0"}
                )
            )
        )
        registry.write()
        consumer = self.base / "consumer"
        config = _fake_config(consumer, {"app": "1.0.0"}, registry=str(registry_dir))
        bag = DiagnosticBag()
        result = lmm.ensure_installed(config, bag)
        self.assertEqual(bag.diagnostics, [])
        self.assertEqual(sorted(result), ["app", "base", "middle"])
        self.assertEqual(result["app"].dependencies, {"middle": "1.0.0"})
        self.assertEqual(result["middle"].dependencies, {"base": "*"})
        self.assertEqual(
            sorted(lmm.package_roots(config)),
            ["app", "base", "middle"],
        )

    def test_installed_packages_are_reused_without_network(self) -> None:
        registry_dir = self._setup_registry()
        consumer = self.base / "consumer"
        config = _fake_config(consumer, {"util": "1.0.0"}, registry=str(registry_dir))
        self.assertEqual(lmm.ensure_installed(config, DiagnosticBag()).keys(), {"util"})
        # Point the registry at a nonexistent directory: any network/registry
        # access would now fail, but the installed copy satisfies the request.
        offline = _fake_config(
            consumer, {"util": "1.0.0"}, registry=str(self.base / "no-such-registry")
        )
        bag = DiagnosticBag()
        result = lmm.ensure_installed(offline, bag)
        self.assertEqual(bag.diagnostics, [])
        self.assertEqual(result["util"].version, "1.0.0")

    def test_star_reuses_installed_version(self) -> None:
        registry_dir = self._setup_registry()
        consumer = self.base / "consumer"
        config = _fake_config(consumer, {"util": "1.0.0"}, registry=str(registry_dir))
        lmm.ensure_installed(config, DiagnosticBag())
        wildcard = _fake_config(
            consumer, {"util": "*"}, registry=str(self.base / "no-such-registry")
        )
        bag = DiagnosticBag()
        result = lmm.ensure_installed(wildcard, bag)
        self.assertEqual(bag.diagnostics, [])
        self.assertEqual(result["util"].version, "1.0.0")

    def test_upgrade_replaces_installed_version(self) -> None:
        registry_dir = self._setup_registry()
        consumer = self.base / "consumer"
        config = _fake_config(consumer, {"util": "1.0.0"}, registry=str(registry_dir))
        lmm.ensure_installed(config, DiagnosticBag())
        marker = consumer / ".larkin-venv" / "packages" / "util" / "stale.txt"
        marker.write_text("old", encoding="utf-8")
        upgraded = _fake_config(consumer, {"util": "2.0.0"}, registry=str(registry_dir))
        bag = DiagnosticBag()
        result = lmm.ensure_installed(upgraded, bag)
        self.assertEqual(bag.diagnostics, [])
        self.assertEqual(result["util"].version, "2.0.0")
        self.assertFalse(marker.exists())
        database = json.loads(
            (consumer / ".larkin-venv" / "packages.json").read_text(encoding="utf-8")
        )
        self.assertEqual(database["packages"]["util"]["version"], "2.0.0")

    def test_sha256_mismatch_is_reported(self) -> None:
        registry_dir = self.base / "registry"
        registry = Registry(registry_dir)
        project = _package_project(self.base, "util", "1.0.0")
        data = _pack(project).read_bytes()
        registry.add_bytes("util", "1.0.0", data, sha="0" * 64)
        registry.write()
        consumer = self.base / "consumer"
        config = _fake_config(consumer, {"util": "1.0.0"}, registry=str(registry_dir))
        bag = DiagnosticBag()
        result = lmm.ensure_installed(config, bag)
        self.assertEqual(result, {})
        diag = _diag(bag, "E1202")
        self.assertIsNotNone(diag)
        self.assertEqual(diag.args["name"], "util")
        self.assertEqual(diag.args["source"], str(registry_dir))
        self.assertIn("sha256 mismatch", diag.args["reason"])

    def test_missing_sha256_in_index_is_reported(self) -> None:
        registry_dir = self.base / "registry"
        registry = Registry(registry_dir)
        registry.add_lm(_pack(_package_project(self.base, "util", "1.0.0")))
        del registry.index["packages"]["util"]["versions"]["1.0.0"]["sha256"]
        registry.write()
        consumer = self.base / "consumer"
        config = _fake_config(consumer, {"util": "1.0.0"}, registry=str(registry_dir))
        bag = DiagnosticBag()
        self.assertEqual(lmm.ensure_installed(config, bag), {})
        diag = _diag(bag, "E1202")
        self.assertIsNotNone(diag)
        self.assertEqual(diag.args["name"], "util")
        self.assertIn("sha256", diag.args["reason"])

    def test_missing_package_and_version(self) -> None:
        registry_dir = self._setup_registry()
        consumer = self.base / "consumer"
        config = _fake_config(consumer, {"nope": "1.0.0"}, registry=str(registry_dir))
        bag = DiagnosticBag()
        self.assertEqual(lmm.ensure_installed(config, bag), {})
        diag = _diag(bag, "E1201")
        self.assertIsNotNone(diag)
        self.assertEqual(diag.args["name"], "nope")
        self.assertEqual(diag.args["requirement"], "1.0.0")
        self.assertEqual(diag.args["registry"], str(registry_dir))

        config = _fake_config(consumer, {"util": "9.9.9"}, registry=str(registry_dir))
        bag = DiagnosticBag()
        self.assertEqual(lmm.ensure_installed(config, bag), {})
        diag = _diag(bag, "E1201")
        self.assertIsNotNone(diag)
        self.assertEqual(diag.args["name"], "util")
        self.assertEqual(diag.args["requirement"], "9.9.9")

    def test_conflicting_requirements(self) -> None:
        registry_dir = self.base / "registry"
        registry = Registry(registry_dir)
        for version in ("1.0.0", "2.0.0"):
            registry.add_lm(_pack(_package_project(self.base, "base", version)))
        registry.add_lm(
            _pack(
                _package_project(self.base, "app1", "1.0.0", deps={"base": "1.0.0"})
            )
        )
        registry.add_lm(
            _pack(
                _package_project(self.base, "app2", "1.0.0", deps={"base": "2.0.0"})
            )
        )
        registry.write()
        consumer = self.base / "consumer"
        config = _fake_config(
            consumer,
            {"app1": "1.0.0", "app2": "1.0.0"},
            registry=str(registry_dir),
        )
        bag = DiagnosticBag()
        result = lmm.ensure_installed(config, bag)
        self.assertEqual(result, {})
        diag = _diag(bag, "E1204")
        self.assertIsNotNone(diag)
        self.assertEqual(diag.args["name"], "base")
        self.assertIn(diag.args["requirement"], ("1.0.0", "2.0.0"))
        self.assertIn(diag.args["selected"], ("1.0.0", "2.0.0"))
        self.assertNotEqual(
            diag.args["requirement"], diag.args["selected"]
        )

    def test_dependency_cycle_is_reported(self) -> None:
        registry_dir = self.base / "registry"
        registry = Registry(registry_dir)
        registry.add_lm(
            _pack(_package_project(self.base, "a", "1.0.0", deps={"b": "1.0.0"}))
        )
        registry.add_lm(
            _pack(_package_project(self.base, "b", "1.0.0", deps={"a": "1.0.0"}))
        )
        registry.write()
        consumer = self.base / "consumer"
        config = _fake_config(consumer, {"a": "1.0.0"}, registry=str(registry_dir))
        bag = DiagnosticBag()
        result = lmm.ensure_installed(config, bag)
        self.assertEqual(result, {})
        diag = _diag(bag, "E1205")
        self.assertIsNotNone(diag)
        self.assertEqual(diag.args["chain"], "a -> b -> a")

    def test_missing_registry_index_is_reported(self) -> None:
        consumer = self.base / "consumer"
        registry = str(self.base / "no-registry")
        config = _fake_config(consumer, {"util": "1.0.0"}, registry=registry)
        bag = DiagnosticBag()
        self.assertEqual(lmm.ensure_installed(config, bag), {})
        diag = _diag(bag, "E1202")
        self.assertIsNotNone(diag)
        self.assertEqual(diag.args["name"], "registry")
        self.assertEqual(diag.args["source"], registry)
        self.assertIn("cannot fetch registry index", diag.args["reason"])

    def test_invalid_registry_index_is_reported(self) -> None:
        registry_dir = self.base / "registry"
        registry_dir.mkdir()
        _write(registry_dir / "index.json", '{"format": "wrong"}\n')
        consumer = self.base / "consumer"
        config = _fake_config(consumer, {"util": "1.0.0"}, registry=str(registry_dir))
        bag = DiagnosticBag()
        self.assertEqual(lmm.ensure_installed(config, bag), {})
        diag = _diag(bag, "E1202")
        self.assertIsNotNone(diag)
        self.assertEqual(diag.args["name"], "registry")
        self.assertIn("invalid registry index", diag.args["reason"])

    def test_invalid_downloaded_archive_is_reported(self) -> None:
        registry_dir = self.base / "registry"
        registry = Registry(registry_dir)
        registry.add_bytes("util", "1.0.0", b"this is not a zip archive")
        registry.write()
        consumer = self.base / "consumer"
        config = _fake_config(consumer, {"util": "1.0.0"}, registry=str(registry_dir))
        bag = DiagnosticBag()
        self.assertEqual(lmm.ensure_installed(config, bag), {})
        diag = _diag(bag, "E1203")
        self.assertIsNotNone(diag)
        self.assertTrue(diag.args["path"].endswith("util-1.0.0.lm"))
        self.assertIn("not a readable ZIP", diag.args["reason"])
        self.assertEqual(lmm.installed_packages(config), {})

    def test_corrupted_packages_json_is_reported(self) -> None:
        registry_dir = self._setup_registry()
        consumer = self.base / "consumer"
        venv = consumer / ".larkin-venv"
        venv.mkdir(parents=True)
        _write(venv / "packages.json", "{not valid json")
        config = _fake_config(consumer, {"util": "1.0.0"}, registry=str(registry_dir))
        bag = DiagnosticBag()
        result = lmm.ensure_installed(config, bag)
        self.assertEqual(result, {})
        diag = _diag(bag, "E1206")
        self.assertIsNotNone(diag)
        self.assertTrue(diag.args["path"].endswith("packages.json"))
        self.assertIn("corrupted packages.json", diag.args["reason"])

    def test_lock_timeout_is_reported(self) -> None:
        registry_dir = self._setup_registry()
        consumer = self.base / "consumer"
        venv = consumer / ".larkin-venv"
        venv.mkdir(parents=True)
        lock_payload = json.dumps({"pid": os.getpid(), "time": "now"})
        _write(venv / "lock", lock_payload)
        config = _fake_config(
            consumer, {"util": "1.0.0"}, registry=str(registry_dir), timeout=1.0
        )
        bag = DiagnosticBag()
        result = lmm.ensure_installed(config, bag)
        self.assertEqual(result, {})
        diag = _diag(bag, "E1206")
        self.assertIsNotNone(diag)
        self.assertEqual(diag.args["path"], str(venv / "lock"))
        self.assertIn("timed out waiting for the environment lock", diag.args["reason"])
        # The lock held by a live process is left alone.
        self.assertEqual((venv / "lock").read_text(encoding="utf-8"), lock_payload)

    def test_stale_lock_is_recovered(self) -> None:
        registry_dir = self._setup_registry()
        consumer = self.base / "consumer"
        venv = consumer / ".larkin-venv"
        venv.mkdir(parents=True)
        _write(venv / "lock", json.dumps({"pid": 999999, "time": "old"}))
        config = _fake_config(consumer, {"util": "1.0.0"}, registry=str(registry_dir))
        bag = DiagnosticBag()
        with mock.patch.object(lmm, "_pid_alive", return_value=False):
            result = lmm.ensure_installed(config, bag)
        self.assertEqual(bag.diagnostics, [])
        self.assertEqual(result["util"].version, "1.0.0")
        self.assertFalse((venv / "lock").exists())

    def test_no_packages_does_not_create_environment(self) -> None:
        consumer = self.base / "consumer"
        config = _fake_config(consumer, {}, registry=str(self.base / "none"))
        bag = DiagnosticBag()
        self.assertEqual(lmm.ensure_installed(config, bag), {})
        self.assertEqual(bag.diagnostics, [])
        self.assertFalse((consumer / ".larkin-venv").exists())

    def test_package_roots_ignores_invalid_installed_directories(self) -> None:
        registry_dir = self._setup_registry()
        consumer = self.base / "consumer"
        config = _fake_config(consumer, {"util": "1.0.0"}, registry=str(registry_dir))
        lmm.ensure_installed(config, DiagnosticBag())
        self.assertIn("util", lmm.package_roots(config))
        import shutil

        shutil.rmtree(consumer / ".larkin-venv" / "packages" / "util" / "src")
        self.assertEqual(lmm.package_roots(config), {})
        installed = lmm.installed_packages(config)
        self.assertFalse(installed["util"].valid)
        # ensure_installed repairs the broken directory even in "offline" mode
        # (the registry is still available here).
        bag = DiagnosticBag()
        fixed = lmm.ensure_installed(config, bag)
        self.assertEqual(bag.diagnostics, [])
        self.assertTrue(fixed["util"].valid)


# ---------------------------------------------------------------------------
# project.yml editing
# ---------------------------------------------------------------------------


class ProjectEditTests(_LmmTestCase):
    def test_add_packages_to_file_without_packages_section(self) -> None:
        path = _write(
            self.base / "project.yml",
            "# header comment\nname: consumer\nversion: 0.1.0\nentry: src/main.lk\n",
        )
        new_text = lmm.edit_project_packages(
            path, {"util": ("1.0.0", None), "extra": ("*", "https://example.com/reg")}
        )
        self.assertIn("# header comment", new_text)
        from larkin.yamlparse import parse_yaml

        data = parse_yaml(new_text)
        self.assertEqual(
            data["packages"],
            {
                "util": "1.0.0",
                "extra": {"version": "*", "registry": "https://example.com/reg"},
            },
        )
        self.assertEqual(data["name"], "consumer")

    def test_replaces_inline_empty_packages_and_preserves_comments(self) -> None:
        path = _write(
            self.base / "project.yml",
            (
                "# top comment\n"
                "name: consumer\n"
                "version: 0.1.0\n"
                "# packages start\n"
                "packages: {}\n"
                "# after packages\n"
                "format:\n"
                "  indent: 4\n"
            ),
        )
        new_text = lmm.edit_project_packages(path, {"util": ("1.0.0", None)})
        self.assertIn("# top comment", new_text)
        self.assertIn("# packages start", new_text)
        self.assertIn("# after packages", new_text)
        self.assertIn("  indent: 4", new_text)
        self.assertLess(new_text.index("packages:"), new_text.index("# after packages"))
        self.assertLess(new_text.index("# after packages"), new_text.index("format:"))
        from larkin.yamlparse import parse_yaml

        data = parse_yaml(new_text)
        self.assertEqual(data["packages"], {"util": "1.0.0"})
        self.assertEqual(data["format"], {"indent": 4})

    def test_replaces_block_mapping_and_keeps_other_entries(self) -> None:
        path = _write(
            self.base / "project.yml",
            (
                "name: consumer\n"
                "version: 0.1.0\n"
                "entry: src/main.lk\n"
                "packages:\n"
                '  old: "0.5.0"\n'
                "\n"
                "format:\n"
                "  indent: 4\n"
            ),
        )
        new_text = lmm.edit_project_packages(
            path, {"old": ("0.5.0", None), "new": ("1.0.0", None)}
        )
        from larkin.yamlparse import parse_yaml

        data = parse_yaml(new_text)
        self.assertEqual(data["packages"], {"old": "0.5.0", "new": "1.0.0"})
        self.assertEqual(data["format"], {"indent": 4})
        self.assertEqual(new_text.count("packages:"), 1)

    def test_replaces_flow_packages(self) -> None:
        path = _write(
            self.base / "project.yml",
            'name: consumer\npackages: {a: "1.0.0", b: "*"}\nformat:\n  indent: 4\n',
        )
        original = path.read_text(encoding="utf-8")
        self.assertEqual(
            lmm._parse_packages_for_edit(original),
            {"a": ("1.0.0", None), "b": ("*", None)},
        )
        new_text = lmm.edit_project_packages(
            path, {"a": ("2.0.0", None), "b": ("*", None)}
        )
        from larkin.yamlparse import parse_yaml

        data = parse_yaml(new_text)
        self.assertEqual(data["packages"], {"a": "2.0.0", "b": "*"})
        self.assertEqual(data["format"], {"indent": 4})

    def test_empty_packages_written_as_empty_mapping(self) -> None:
        path = _write(
            self.base / "project.yml",
            'name: consumer\npackages:\n  a: "1.0.0"\nother: 1\n',
        )
        new_text = lmm.edit_project_packages(path, {})
        from larkin.yamlparse import parse_yaml

        self.assertEqual(parse_yaml(new_text)["packages"], {})
        self.assertEqual(parse_yaml(new_text)["other"], 1)

    def test_invalid_project_file_is_left_untouched(self) -> None:
        path = _write(
            self.base / "project.yml",
            "name: consumer\npackages: [1, 2]\n",
        )
        original = path.read_text(encoding="utf-8")
        reason = lmm.write_project_packages(path, {"util": ("1.0.0", None)})
        self.assertIsNotNone(reason)
        self.assertEqual(path.read_text(encoding="utf-8"), original)

        path2 = _write(self.base / "project2.yml", "name: [unclosed\n")
        original2 = path2.read_text(encoding="utf-8")
        reason2 = lmm.write_project_packages(path2, {"util": ("1.0.0", None)})
        self.assertIsNotNone(reason2)
        self.assertEqual(path2.read_text(encoding="utf-8"), original2)

    def test_write_project_packages_success(self) -> None:
        path = _write(
            self.base / "project.yml",
            'name: consumer\nentry: src/main.lk\npackages: {}\n',
        )
        self.assertIsNone(lmm.write_project_packages(path, {"util": ("1.0.0", None)}))
        self.assertEqual(
            lmm._parse_packages_for_edit(path.read_text(encoding="utf-8")),
            {"util": ("1.0.0", None)},
        )


class GitHubPublishTests(_LmmTestCase):
    """Offline tests for `lmm publish` against a GitHub raw registry."""

    def _lm(self, name="util", version="1.2.3", suffix="_gh"):
        project = _package_project(self.base, name, version, suffix=suffix)
        return _pack(project)

    def _config(self):
        return _fake_config(self.base / "consumer", {}, registry=RAW_GITHUB)

    @staticmethod
    def _existing_index():
        return {
            "format": "larkin-index",
            "format_version": 1,
            "packages": {
                "mathx": {
                    "description": "math helpers",
                    "versions": {
                        "1.0.0": {
                            "file": "packages/mathx/mathx-1.0.0.lm",
                            "sha256": "1" * 64,
                            "dependencies": {},
                        }
                    },
                },
                "util": {
                    "description": "old description",
                    "versions": {
                        "1.0.0": {
                            "file": "packages/util/util-1.0.0.lm",
                            "sha256": "2" * 64,
                            "dependencies": {},
                        }
                    },
                },
            },
        }

    def test_publish_github_sequence_preserves_index_and_pr_payload(self) -> None:
        lm_path = self._lm()
        fake = _FakeGitHub(index=self._existing_index())
        bag = DiagnosticBag()
        with mock.patch.object(lmm, "_github_request", side_effect=fake), \
                mock.patch.object(lmm.time, "time", return_value=1700000000), \
                mock.patch.object(
                    lmm.uuid,
                    "uuid4",
                    return_value=types.SimpleNamespace(hex="abcdef" + "0" * 26),
                ):
            result = lmm.publish_package(
                lm_path,
                registry=RAW_GITHUB,
                token="tok",
                bag=bag,
                config=self._config(),
            )
        self.assertEqual(bag.diagnostics, [])
        self.assertIsNotNone(result)
        branch = "lmm/util-1.2.3-1700000000-abcdef"
        self.assertEqual(result.branch, branch)
        self.assertEqual(result.kind, "github")
        self.assertFalse(result.dry_run)
        self.assertEqual(
            result.pr_url,
            "https://github.com/StarShadow114/larkin-packages/pull/9",
        )
        self.assertEqual(
            [(method, url) for method, url, _payload in fake.calls],
            [
                ("GET", "https://api.github.com/user"),
                (
                    "POST",
                    "https://api.github.com/repos/StarShadow114/larkin-packages/forks",
                ),
                (
                    "GET",
                    "https://api.github.com/repos/StarShadow114/larkin-packages/"
                    "git/ref/heads/main",
                ),
                (
                    "PATCH",
                    "https://api.github.com/repos/tester/larkin-packages/"
                    "git/refs/heads/main",
                ),
                (
                    "POST",
                    "https://api.github.com/repos/tester/larkin-packages/git/refs",
                ),
                (
                    "GET",
                    "https://api.github.com/repos/StarShadow114/larkin-packages/"
                    "contents/index.json?ref=main",
                ),
                (
                    "PUT",
                    "https://api.github.com/repos/tester/larkin-packages/contents/"
                    "packages/util/util-1.2.3.lm",
                ),
                (
                    "PUT",
                    "https://api.github.com/repos/tester/larkin-packages/contents/"
                    "index.json",
                ),
                (
                    "POST",
                    "https://api.github.com/repos/StarShadow114/larkin-packages/pulls",
                ),
            ],
        )
        # The fork's base branch is fast-forwarded to the upstream SHA before
        # the publish branch is created from it.
        self.assertEqual(
            fake.calls[3][2], {"sha": "base-sha-123", "force": False}
        )
        self.assertEqual(
            fake.created_refs,
            [{"ref": f"refs/heads/{branch}", "sha": "base-sha-123"}],
        )
        self.assertEqual(
            sorted(fake.put_files), ["index.json", "packages/util/util-1.2.3.lm"]
        )
        self.assertEqual(
            fake.put_files["packages/util/util-1.2.3.lm"], lm_path.read_bytes()
        )
        self.assertEqual(fake.put_branches["index.json"], branch)
        self.assertEqual(
            fake.put_branches["packages/util/util-1.2.3.lm"], branch
        )
        # The upstream index read through the Contents API is merged, not
        # replaced: unrelated packages and older versions survive.
        updated = json.loads(fake.put_files["index.json"].decode("utf-8"))
        self.assertEqual(sorted(updated["packages"]), ["mathx", "util"])
        self.assertEqual(
            sorted(updated["packages"]["mathx"]["versions"]), ["1.0.0"]
        )
        self.assertEqual(
            updated["packages"]["mathx"]["versions"]["1.0.0"]["sha256"],
            "1" * 64,
        )
        self.assertEqual(
            sorted(updated["packages"]["util"]["versions"]), ["1.0.0", "1.2.3"]
        )
        self.assertEqual(
            updated["packages"]["util"]["versions"]["1.0.0"]["sha256"],
            "2" * 64,
        )
        new_entry = updated["packages"]["util"]["versions"]["1.2.3"]
        self.assertEqual(new_entry["file"], "packages/util/util-1.2.3.lm")
        self.assertEqual(
            new_entry["sha256"],
            hashlib.sha256(lm_path.read_bytes()).hexdigest(),
        )
        self.assertEqual(new_entry["dependencies"], {})
        self.assertEqual(fake.pr_payload["head"], f"tester:{branch}")
        self.assertEqual(fake.pr_payload["base"], "main")
        self.assertEqual(fake.pr_payload["title"], "Add package util 1.2.3")
        self.assertIn("Publish `util` version `1.2.3`", fake.pr_payload["body"])

    def test_publish_github_branch_is_unique_per_attempt(self) -> None:
        lm_path = self._lm(suffix="_gh2")
        config = self._config()
        hexes = ["aaaaaa" + "0" * 26, "bbbbbb" + "0" * 26]
        branches = []
        for attempt in range(2):
            fake = _FakeGitHub()  # no index yet -> 404 -> fresh index
            bag = DiagnosticBag()
            with mock.patch.object(lmm, "_github_request", side_effect=fake), \
                    mock.patch.object(lmm.time, "time", return_value=1700000000), \
                    mock.patch.object(
                        lmm.uuid,
                        "uuid4",
                        return_value=types.SimpleNamespace(hex=hexes[attempt]),
                    ):
                result = lmm.publish_package(
                    lm_path,
                    registry=RAW_GITHUB,
                    token="tok",
                    bag=bag,
                    config=config,
                )
            self.assertEqual(bag.diagnostics, [])
            self.assertIsNotNone(result)
            branches.append(result.branch)
            self.assertRegex(
                result.branch, r"^lmm/util-1\.2\.3-1700000000-[0-9a-f]{6}$"
            )
            self.assertEqual(fake.put_branches["index.json"], result.branch)
            self.assertEqual(fake.pr_payload["head"], f"tester:{result.branch}")
            self.assertEqual(
                fake.created_refs,
                [{"ref": f"refs/heads/{result.branch}", "sha": "base-sha-123"}],
            )
        self.assertEqual(
            branches,
            [
                "lmm/util-1.2.3-1700000000-aaaaaa",
                "lmm/util-1.2.3-1700000000-bbbbbb",
            ],
        )
        self.assertNotEqual(branches[0], branches[1])

    def test_publish_github_non_owner_fork_sync_failure_is_reported(self) -> None:
        lm_path = self._lm(suffix="_gh3")
        fake = _FakeGitHub(
            patch_error="GitHub API PATCH failed: HTTP 422 protected branch"
        )
        bag = DiagnosticBag()
        with mock.patch.object(lmm, "_github_request", side_effect=fake):
            result = lmm.publish_package(
                lm_path,
                registry=RAW_GITHUB,
                token="tok",
                bag=bag,
                config=self._config(),
            )
        self.assertIsNone(result)
        diag = _diag(bag, "E1202")
        self.assertIsNotNone(diag)
        self.assertIn("cannot synchronize your fork", diag.args["reason"])
        self.assertIn("upstream", diag.args["reason"])
        self.assertEqual(
            [method for method, _url, _payload in fake.calls],
            ["GET", "POST", "GET", "PATCH"],
        )
        self.assertEqual(fake.put_files, {})
        self.assertIsNone(fake.pr_payload)

    def test_publish_github_owner_patch_failure_is_tolerated(self) -> None:
        lm_path = self._lm(suffix="_gh4")
        fake = _FakeGitHub(
            login="StarShadow114",
            patch_error="GitHub API PATCH failed: HTTP 422 protected branch",
        )
        bag = DiagnosticBag()
        with mock.patch.object(lmm, "_github_request", side_effect=fake):
            result = lmm.publish_package(
                lm_path,
                registry=RAW_GITHUB,
                token="tok",
                bag=bag,
                config=self._config(),
            )
        self.assertEqual(bag.diagnostics, [])
        self.assertIsNotNone(result)
        self.assertRegex(result.branch, r"^lmm/util-1\.2\.3-\d+-[0-9a-f]{6}$")
        self.assertEqual(
            [method for method, _url, _payload in fake.calls],
            ["GET", "POST", "GET", "PATCH", "POST", "GET", "PUT", "PUT", "POST"],
        )
        self.assertEqual(fake.put_branches["index.json"], result.branch)
        self.assertEqual(
            fake.pr_payload["head"], f"StarShadow114:{result.branch}"
        )

    def test_publish_github_existing_version_requires_force(self) -> None:
        lm_path = self._lm(suffix="_gh5")
        existing = self._existing_index()
        existing["packages"]["util"]["versions"]["1.2.3"] = {
            "file": "packages/util/util-1.2.3.lm",
            "sha256": "3" * 64,
            "dependencies": {},
        }
        fake = _FakeGitHub(index=existing)
        bag = DiagnosticBag()
        with mock.patch.object(lmm, "_github_request", side_effect=fake):
            result = lmm.publish_package(
                lm_path,
                registry=RAW_GITHUB,
                token="tok",
                bag=bag,
                config=self._config(),
            )
        self.assertIsNone(result)
        diag = _diag(bag, "E1202")
        self.assertIsNotNone(diag)
        self.assertIn("already exists", diag.args["reason"])
        self.assertEqual(fake.put_files, {})
        self.assertIsNone(fake.pr_payload)

        forced = _FakeGitHub(index=existing)
        forced_bag = DiagnosticBag()
        with mock.patch.object(lmm, "_github_request", side_effect=forced):
            result = lmm.publish_package(
                lm_path,
                registry=RAW_GITHUB,
                token="tok",
                force=True,
                bag=forced_bag,
                config=self._config(),
            )
        self.assertEqual(forced_bag.diagnostics, [])
        self.assertIsNotNone(result)
        updated = json.loads(forced.put_files["index.json"].decode("utf-8"))
        self.assertEqual(
            updated["packages"]["util"]["versions"]["1.2.3"]["sha256"],
            hashlib.sha256(lm_path.read_bytes()).hexdigest(),
        )
        self.assertEqual(
            sorted(updated["packages"]["util"]["versions"]), ["1.0.0", "1.2.3"]
        )
        self.assertEqual(
            sorted(updated["packages"]["mathx"]["versions"]), ["1.0.0"]
        )


# ---------------------------------------------------------------------------
# Command line (in-process; all registries are local)
# ---------------------------------------------------------------------------


class CliTests(_LmmTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.registry_dir = self.base / "registry"
        self.registry = Registry(self.registry_dir)
        for version in ("1.0.0", "2.0.0"):
            self.registry.add_lm(_pack(_package_project(self.base, "util", version)))
        self.registry.write()

    def test_version_and_help(self) -> None:
        code, out, _err = _run_main(["--version"])
        self.assertEqual(code, 0)
        self.assertTrue(out.strip().startswith("lmm 0.2.4"))
        code, out, _err = _run_main(["-h"])
        self.assertEqual(code, 0)
        self.assertIn("usage", out.lower())
        code, out, _err = _run_main([])
        self.assertEqual(code, 0)
        self.assertIn("usage", out.lower())
        code, _out, err = _run_main(["definitely-not-a-command"])
        self.assertEqual(code, 2)
        self.assertIn("invalid choice", err)

    def test_install_list_and_json(self) -> None:
        consumer = _consumer_project(
            self.base, "consumer", registry=self.registry_dir, packages={"util": "1.0.0"}
        )
        code, out, err = _run_main(["install", "-C", str(consumer)])
        self.assertEqual(code, 0, err)
        self.assertIn("installed util 1.0.0", out)
        code, out, err = _run_main(["install", "-C", str(consumer)])
        self.assertEqual(code, 0, err)
        self.assertIn("all packages are up to date", out)

        code, out, err = _run_main(["list", "-C", str(consumer)])
        self.assertEqual(code, 0, err)
        self.assertIn("util 1.0.0", out)

        code, out, err = _run_main(["list", "--json", "-C", str(consumer)])
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(payload["packages"]["util"]["version"], "1.0.0")
        self.assertEqual(
            payload["packages"]["util"]["path"],
            str(consumer / ".larkin-venv" / "packages" / "util"),
        )

    def test_install_without_project_reports_e0601(self) -> None:
        empty = self.base / "empty"
        empty.mkdir()
        code, _out, err = _run_main(["install", "-C", str(empty)])
        self.assertEqual(code, 1)
        self.assertIn("E0601", err)

    def test_add_with_explicit_registry_and_remove(self) -> None:
        consumer = _consumer_project(self.base, "consumer", registry=None, packages=None)
        code, out, err = _run_main(
            ["add", "util@1.0.0", "--registry", str(self.registry_dir), "-C", str(consumer)]
        )
        self.assertEqual(code, 0, err)
        self.assertIn("added util 1.0.0", out)
        self.assertIn("installed util 1.0.0", out)
        from larkin.yamlparse import parse_yaml

        text = (consumer / "project.yml").read_text(encoding="utf-8")
        data = parse_yaml(text)
        self.assertEqual(
            data["packages"],
            {"util": {"version": "1.0.0", "registry": str(self.registry_dir)}},
        )
        self.assertIn("# consumer project header comment", text)
        self.assertIn("# trailing comment", text)
        self.assertIn("util", lmm.installed_packages(
            _fake_config(
                consumer,
                {"util": "1.0.0"},
                registry=str(self.registry_dir),
            )
        ))

        code, out, err = _run_main(["list", "-C", str(consumer)])
        self.assertEqual(code, 0, err)
        self.assertIn("util 1.0.0", out)

        code, out, err = _run_main(["remove", "util", "-C", str(consumer)])
        self.assertEqual(code, 0, err)
        self.assertIn("removed util", out)
        data_after = parse_yaml((consumer / "project.yml").read_text(encoding="utf-8"))
        self.assertEqual(data_after["packages"], {})
        self.assertFalse(
            (consumer / ".larkin-venv" / "packages" / "util").exists()
        )
        code, out, err = _run_main(["list", "-C", str(consumer)])
        self.assertEqual(code, 0, err)
        self.assertIn("no packages installed", out)

        code, _out, err = _run_main(["remove", "util", "-C", str(consumer)])
        self.assertEqual(code, 1)
        self.assertIn("not declared", err)

    def test_add_using_project_registry(self) -> None:
        consumer = _consumer_project(
            self.base, "consumer", registry=self.registry_dir, packages={}
        )
        code, out, err = _run_main(["add", "util@2.0.0", "-C", str(consumer)])
        self.assertEqual(code, 0, err)
        self.assertIn("added util 2.0.0", out)
        from larkin.yamlparse import parse_yaml

        data = parse_yaml((consumer / "project.yml").read_text(encoding="utf-8"))
        # Requirement equals the project registry, so a plain string is stored.
        self.assertEqual(data["packages"], {"util": "2.0.0"})
        self.assertEqual(
            lmm.installed_packages(
                _fake_config(
                    consumer,
                    {"util": "2.0.0"},
                    registry=str(self.registry_dir),
                )
            )["util"].version,
            "2.0.0",
        )

    def test_add_uses_environment_registry(self) -> None:
        consumer = _consumer_project(self.base, "consumer", registry=None, packages={})
        with mock.patch.dict(os.environ, {"LMM_REGISTRY": str(self.registry_dir)}):
            code, out, err = _run_main(["add", "util@1.0.0", "-C", str(consumer)])
        self.assertEqual(code, 0, err)
        from larkin.yamlparse import parse_yaml

        data = parse_yaml((consumer / "project.yml").read_text(encoding="utf-8"))
        self.assertEqual(data["packages"], {"util": "1.0.0"})

    def test_add_rejects_bad_name_and_requirement(self) -> None:
        consumer = _consumer_project(self.base, "consumer", registry=self.registry_dir, packages={})
        code, _out, err = _run_main(["add", "Bad-Name@1.0.0", "-C", str(consumer)])
        self.assertEqual(code, 2)
        self.assertIn("invalid package name", err)
        code, _out, err = _run_main(["add", "util@not-a-version", "-C", str(consumer)])
        self.assertEqual(code, 2)
        self.assertIn("invalid version requirement", err)
        self.assertFalse((consumer / ".larkin-venv").exists())

    def test_remove_single_package_prunes_environment(self) -> None:
        # Regression: removing the only declared package must delete its
        # directory and record (raw fallback must not resurrect the entry).
        consumer = _consumer_project(
            self.base,
            "consumer",
            registry=self.registry_dir,
            packages={"util": "1.0.0"},
        )
        code, out, err = _run_main(["install", "-C", str(consumer)])
        self.assertEqual(code, 0, err)
        package_dir = consumer / ".larkin-venv" / "packages" / "util"
        self.assertTrue(package_dir.is_dir())
        code, out, err = _run_main(["remove", "util", "-C", str(consumer)])
        self.assertEqual(code, 0, err)
        self.assertIn("removed util", out)
        self.assertFalse(package_dir.exists())
        from larkin.yamlparse import parse_yaml

        self.assertEqual(
            parse_yaml((consumer / "project.yml").read_text(encoding="utf-8"))[
                "packages"
            ],
            {},
        )
        database = json.loads(
            (consumer / ".larkin-venv" / "packages.json").read_text(encoding="utf-8")
        )
        self.assertEqual(database["packages"], {})
        code, out, err = _run_main(["list", "--json", "-C", str(consumer)])
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["packages"], {})

    def test_add_and_remove_json_output_is_pure_json(self) -> None:
        consumer = _consumer_project(
            self.base, "consumer", registry=self.registry_dir, packages={}
        )
        code, out, err = _run_main(
            ["add", "util@1.0.0", "--json", "-C", str(consumer)]
        )
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(
            payload["added"], {"name": "util", "requirement": "1.0.0"}
        )
        self.assertEqual(
            payload["installed"], [{"name": "util", "version": "1.0.0"}]
        )
        self.assertEqual(payload["packages"]["util"]["version"], "1.0.0")
        self.assertTrue(
            (consumer / ".larkin-venv" / "packages" / "util").is_dir()
        )
        code, out, err = _run_main(
            ["remove", "util", "--json", "-C", str(consumer)]
        )
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(payload["removed"], "util")
        self.assertEqual(payload["packages"], {})
        self.assertFalse(
            (consumer / ".larkin-venv" / "packages" / "util").exists()
        )

    def test_remove_keeps_still_required_dependency(self) -> None:
        self.registry.add_lm(
            _pack(_package_project(self.base, "base", "1.0.0"))
        )
        self.registry.add_lm(
            _pack(
                _package_project(
                    self.base, "kit", "1.0.0", deps={"base": "1.0.0"}
                )
            )
        )
        self.registry.write()
        consumer = _consumer_project(
            self.base,
            "consumer",
            registry=self.registry_dir,
            packages={"kit": "1.0.0", "base": "1.0.0"},
        )
        code, _out, err = _run_main(["install", "-C", str(consumer)])
        self.assertEqual(code, 0, err)
        venv_packages = consumer / ".larkin-venv" / "packages"
        self.assertTrue((venv_packages / "kit").is_dir())
        self.assertTrue((venv_packages / "base").is_dir())
        code, out, err = _run_main(["remove", "kit", "-C", str(consumer)])
        self.assertEqual(code, 0, err)
        self.assertIn("removed kit", out)
        self.assertFalse((venv_packages / "kit").exists())
        # `base` is still declared (and was a dependency of kit), so it stays.
        self.assertTrue((venv_packages / "base").is_dir())
        code, out, err = _run_main(["list", "-C", str(consumer)])
        self.assertIn("base 1.0.0", out)
        self.assertNotIn("kit", out)

    def test_install_prunes_stale_packages(self) -> None:
        self.registry.add_lm(_pack(_package_project(self.base, "extra", "1.0.0")))
        self.registry.write()
        consumer = _consumer_project(
            self.base,
            "consumer",
            registry=self.registry_dir,
            packages={"util": "1.0.0", "extra": "1.0.0"},
        )
        code, _out, err = _run_main(["install", "-C", str(consumer)])
        self.assertEqual(code, 0, err)
        venv_packages = consumer / ".larkin-venv" / "packages"
        self.assertTrue((venv_packages / "util").is_dir())
        self.assertTrue((venv_packages / "extra").is_dir())

        # Drop `extra` from project.yml without touching the environment; the
        # next `lmm install` must prune it and keep the declared closure.
        self.assertIsNone(
            lmm.write_project_packages(
                consumer / "project.yml", {"util": ("1.0.0", None)}
            )
        )
        code, out, err = _run_main(["install", "--json", "-C", str(consumer)])
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(
            payload["pruned"], [{"name": "extra", "version": "1.0.0"}]
        )
        self.assertEqual(payload["installed"], [])
        self.assertEqual(sorted(payload["packages"]), ["util"])
        self.assertFalse((venv_packages / "extra").exists())
        self.assertTrue((venv_packages / "util").is_dir())
        database = json.loads(
            (consumer / ".larkin-venv" / "packages.json").read_text(encoding="utf-8")
        )
        self.assertEqual(sorted(database["packages"]), ["util"])

        code, out, err = _run_main(["install", "-C", str(consumer)])
        self.assertEqual(code, 0, err)
        self.assertIn("all packages are up to date", out)

    def test_install_failure_does_not_prune_existing_packages(self) -> None:
        self.registry.add_lm(_pack(_package_project(self.base, "extra", "1.0.0")))
        self.registry.write()
        consumer = _consumer_project(
            self.base,
            "consumer",
            registry=self.registry_dir,
            packages={"util": "1.0.0", "extra": "1.0.0"},
        )
        code, _out, err = _run_main(["install", "-C", str(consumer)])
        self.assertEqual(code, 0, err)
        venv_packages = consumer / ".larkin-venv" / "packages"
        self.assertTrue((venv_packages / "util").is_dir())
        self.assertTrue((venv_packages / "extra").is_dir())

        # Declare a missing package; `extra` is now stale, but a failed install
        # must not prune anything (no destructive partial prune).
        self.assertIsNone(
            lmm.write_project_packages(
                consumer / "project.yml",
                {"util": ("1.0.0", None), "nope": ("1.0.0", None)},
            )
        )
        code, _out, err = _run_main(["install", "-C", str(consumer)])
        self.assertEqual(code, 1)
        self.assertIn("E1201", err)
        self.assertTrue((venv_packages / "util").is_dir())
        self.assertTrue((venv_packages / "extra").is_dir())
        database = json.loads(
            (consumer / ".larkin-venv" / "packages.json").read_text(encoding="utf-8")
        )
        self.assertEqual(sorted(database["packages"]), ["extra", "util"])

        # Once the project is valid again, the stale package is pruned.
        self.assertIsNone(
            lmm.write_project_packages(
                consumer / "project.yml", {"util": ("1.0.0", None)}
            )
        )
        code, out, err = _run_main(["install", "-C", str(consumer)])
        self.assertEqual(code, 0, err)
        self.assertIn("pruned extra 1.0.0", out)
        self.assertFalse((venv_packages / "extra").exists())
        self.assertTrue((venv_packages / "util").is_dir())

    def test_search_and_info(self) -> None:
        consumer = _consumer_project(
            self.base, "consumer", registry=self.registry_dir, packages={}
        )
        code, out, err = _run_main(["search", "ut", "-C", str(consumer)])
        self.assertEqual(code, 0, err)
        self.assertIn("util 2.0.0", out)
        self.assertIn("description of util", out)

        code, out, err = _run_main(["search", "zzz", "-C", str(consumer)])
        self.assertEqual(code, 0, err)
        self.assertIn("no matching packages", out)

        code, out, err = _run_main(["search", "--json", "-C", str(consumer)])
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual([row["name"] for row in payload["packages"]], ["util"])
        self.assertEqual(payload["packages"][0]["latest"], "2.0.0")
        self.assertEqual(payload["packages"][0]["versions"], ["1.0.0", "2.0.0"])

        code, out, err = _run_main(["info", "util", "-C", str(consumer)])
        self.assertEqual(code, 0, err)
        self.assertIn("name: util", out)
        self.assertIn("latest: 2.0.0", out)
        self.assertIn("selected: 2.0.0", out)
        self.assertIn("versions: 1.0.0, 2.0.0", out)
        self.assertIn("dependencies: (none)", out)

        code, out, err = _run_main(["info", "util@1.0.0", "-C", str(consumer)])
        self.assertEqual(code, 0, err)
        self.assertIn("selected: 1.0.0", out)

        code, out, err = _run_main(["info", "util@1.0.0", "--json", "-C", str(consumer)])
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(payload["selected"], "1.0.0")
        self.assertEqual(payload["versions"], ["1.0.0", "2.0.0"])

        code, _out, err = _run_main(["info", "missing", "-C", str(consumer)])
        self.assertEqual(code, 1)
        self.assertIn("E1201", err)
        code, _out, err = _run_main(["info", "util@9.9.9", "-C", str(consumer)])
        self.assertEqual(code, 1)
        self.assertIn("E1201", err)

    def test_search_registry_failure(self) -> None:
        consumer = _consumer_project(
            self.base, "consumer", registry=self.base / "no-registry", packages={}
        )
        code, _out, err = _run_main(["search", "-C", str(consumer)])
        self.assertEqual(code, 1)
        self.assertIn("E1202", err)

    def test_pack_and_local_publish(self) -> None:
        project = _package_project(self.base, "widget", "1.0.0", suffix="_cli")
        out_lm = self.base / "widget.lm"
        code, out, err = _run_main(["pack", str(project), "-o", str(out_lm)])
        self.assertEqual(code, 0, err)
        self.assertIn("packed", out)
        self.assertTrue(out_lm.is_file())
        manifest = lmm.read_package_manifest(out_lm)
        self.assertEqual(manifest["name"], "widget")

        publish_registry = self.base / "publish-registry"
        code, out, err = _run_main(
            [
                "publish",
                str(project),
                "--registry",
                str(publish_registry),
                "--dry-run",
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertIn("dry-run: would publish widget@1.0.0", out)
        self.assertFalse((publish_registry / "index.json").exists())

        code, out, err = _run_main(
            ["publish", str(project), "--registry", str(publish_registry), "-m", "add widget"]
        )
        self.assertEqual(code, 0, err)
        self.assertIn("published widget@1.0.0", out)
        index_path = publish_registry / "index.json"
        self.assertTrue(index_path.is_file())
        index = json.loads(index_path.read_text(encoding="utf-8"))
        self.assertEqual(index["format"], "larkin-index")
        self.assertEqual(index["format_version"], 1)
        entry = index["packages"]["widget"]["versions"]["1.0.0"]
        self.assertEqual(
            entry["file"], "packages/widget/widget-1.0.0.lm"
        )
        self.assertEqual(
            entry["sha256"], _sha256(out_lm.read_bytes())
        )
        self.assertEqual(entry["dependencies"], {})
        self.assertTrue(
            (publish_registry / "packages" / "widget" / "widget-1.0.0.lm").is_file()
        )
        # The published registry is installable.
        local_registry = Registry(self.base / "install-registry")
        local_registry.add_lm(out_lm)
        local_registry.write()
        consumer = _consumer_project(
            self.base,
            "consumer_widget",
            registry=self.base / "install-registry",
            packages={"widget": "1.0.0"},
        )
        code, _out, err = _run_main(["install", "-C", str(consumer)])
        self.assertEqual(code, 0, err)

        # Refuses to overwrite without --force.
        code, _out, err = _run_main(
            ["publish", str(project), "--registry", str(publish_registry)]
        )
        self.assertEqual(code, 1)
        self.assertIn("E1203", err)
        code, out, err = _run_main(
            ["publish", str(project), "--registry", str(publish_registry), "--force"]
        )
        self.assertEqual(code, 0, err)
        self.assertIn("published widget@1.0.0", out)

        # --file publishes an existing archive without packing.
        second_registry = self.base / "second-registry"
        code, out, err = _run_main(
            ["publish", "--file", str(out_lm), "--registry", str(second_registry)]
        )
        self.assertEqual(code, 0, err)
        self.assertTrue((second_registry / "index.json").is_file())
        code, _out, err = _run_main(
            ["publish", "--file", str(self.base / "missing.lm"), "--registry", str(second_registry)]
        )
        self.assertEqual(code, 1)
        self.assertIn("E1203", err)

    def test_remote_publish_dry_run_and_missing_token(self) -> None:
        project = _package_project(self.base, "remote_pkg", "1.0.0", suffix="_remote")
        lm_path = _pack(project)
        registry_url = (
            "https://raw.githubusercontent.com/StarShadow114/larkin-packages/main"
        )
        code, out, err = _run_main(
            [
                "publish",
                "--file",
                str(lm_path),
                "--registry",
                registry_url,
                "--dry-run",
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertIn("dry-run: would publish remote_pkg@1.0.0", out)
        self.assertIn("StarShadow114/larkin-packages@main", out)

        # Without a token the real remote publish fails before any request.
        code, _out, err = _run_main(
            ["publish", "--file", str(lm_path), "--registry", registry_url]
        )
        self.assertEqual(code, 1)
        self.assertIn("E1202", err)

    def test_unsupported_remote_registry_publish(self) -> None:
        project = _package_project(self.base, "remote_pkg2", "1.0.0", suffix="_remote2")
        lm_path = _pack(project)
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "fake-token"}):
            code, _out, err = _run_main(
                [
                    "publish",
                    "--file",
                    str(lm_path),
                    "--registry",
                    "https://example.invalid/registry",
                ]
            )
        self.assertEqual(code, 1)
        self.assertIn("E1202", err)

    def test_global_options_before_and_after_subcommand(self) -> None:
        consumer = _consumer_project(
            self.base,
            "consumer_opts",
            registry=self.registry_dir,
            packages={"util": "1.0.0"},
        )
        code, out, err = _run_main(["-C", str(consumer), "install"])
        self.assertEqual(code, 0, err)
        self.assertIn("installed util 1.0.0", out)
        code, out, err = _run_main(
            ["install", "-C", str(consumer), "--json"]
        )
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(payload["packages"]["util"]["version"], "1.0.0")

    def test_cli_main_alias_and_lmm_prefix(self) -> None:
        consumer = _consumer_project(
            self.base,
            "consumer_alias",
            registry=self.registry_dir,
            packages={"util": "1.0.0"},
        )
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = lmm.cli_main(["-C", str(consumer), "install"])
        self.assertEqual(code, 0, err.getvalue())
        # A leading `lmm` token is tolerated (for direct `larkin lmm` dispatch).
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = lmm.main(["lmm", "-C", str(consumer), "list"])
        self.assertEqual(code, 0)
        self.assertIn("util 1.0.0", out.getvalue())


if __name__ == "__main__":  # pragma: no cover - convenience
    unittest.main()
