#!/usr/bin/env python3
"""
SBL Repository Materializer v1.0
Converts a Software Blueprint Language (SBL) JSON document into a physical repository.

Usage:
    python json-to-repo.py blueprint.json
    python json-to-repo.py blueprint.json --output-dir ./my-app
"""

import argparse
import json
import sys
from pathlib import Path

REQUIRED_TOP_LEVEL_KEYS = ["version", "project", "files"]
SUPPORTED_VERSIONS = {"1.0"}

MANIFEST_GENERATORS = {
    "pip": ("requirements.txt", lambda pkgs: "\n".join(pkgs) + "\n"),
    "npm": (
        "package.json",
        lambda pkgs: json.dumps(
            {
                "name": "generated-app",
                "private": True,
                "dependencies": {
                    p.split("@")[0] if "@" in p[1:] else p: (
                        p[1:].split("@", 1)[1] if p.startswith("@") and "@" in p[1:]
                        else p.split("@", 1)[1] if "@" in p[1:]
                        else "latest"
                    )
                    for p in pkgs
                },
            },
            indent=2,
        ) + "\n",
    ),
}


class ValidationError(Exception):
    """Raised when the SBL document fails validation."""


# ---------------------------------------------------------------- validation

def validate_path(path: str) -> None:
    """Reject absolute paths, traversal, and empty segments."""
    if not path or path.startswith(("/", "\\")):
        raise ValidationError(f"Invalid path (absolute or empty): {path!r}")
    parts = Path(path).parts
    if ".." in parts:
        raise ValidationError(f"Path traversal not allowed: {path!r}")
    if ":" in path:
        raise ValidationError(f"Invalid character ':' in path: {path!r}")


def validate(doc: dict) -> list[str]:
    """Run all mandatory checks. Returns a list of warnings."""
    warnings: list[str] = []

    # Rule: schema validity
    for key in REQUIRED_TOP_LEVEL_KEYS:
        if key not in doc:
            raise ValidationError(f"Missing required top-level key: {key!r}")
    if doc["version"] not in SUPPORTED_VERSIONS:
        raise ValidationError(f"Unsupported SBL version: {doc['version']!r}")

    files = doc["files"]
    if not isinstance(files, dict) or not files:
        raise ValidationError("'files' must be a non-empty object")

    # Rule: no duplicate paths (JSON keys are unique, but check normalized forms)
    seen: set[str] = set()
    for path, spec in files.items():
        validate_path(path)
        normalized = str(Path(path))
        if normalized in seen:
            raise ValidationError(f"Duplicate path after normalization: {path!r}")
        seen.add(normalized)

        if not isinstance(spec, dict):
            raise ValidationError(f"File spec for {path!r} must be an object")
        if "content" not in spec:
            raise ValidationError(f"File {path!r} is missing required 'content'")
        if "language" not in spec:
            warnings.append(f"File {path!r} is missing 'language'")

    # Rule: directory consistency
    declared_dirs = set(doc.get("directories", []))
    for d in declared_dirs:
        validate_path(d)
    needed_dirs = {str(p) for f in files for p in Path(f).parents if str(p) != "."}
    for d in needed_dirs - {str(Path(d)) for d in declared_dirs}:
        warnings.append(f"Directory {d!r} is implied by files but not declared")

    # Rule: all APIs must map to an implementation (best-effort textual check)
    for api in doc.get("apis", []):
        route = api.get("route", "")
        base = route.split("{")[0].rstrip("/")
        if base and not any(base in spec.get("content", "") for spec in files.values()):
            warnings.append(f"API route {route!r} not found in any file content")

    # Rule: relationship validity
    known_symbols = set(files.keys())
    for spec in files.values():
        known_symbols.update(spec.get("exports", []))
    for rel in doc.get("relationships", []):
        for end in ("source", "target"):
            if rel.get(end) and rel[end] not in known_symbols:
                warnings.append(
                    f"Relationship {end} {rel[end]!r} does not match any file or export"
                )

    # Rule: database consistency
    db = doc.get("database", {})
    if db.get("engine", "none") != "none" and not db.get("tables"):
        warnings.append("Database engine set but no tables defined")

    return warnings


# ------------------------------------------------------------ materialization

def materialize(doc: dict, output_dir: Path) -> None:
    """Create directories, write files, and generate manifests deterministically."""
    project_name = doc["project"].get("name", "generated-app")
    root = output_dir / project_name

    if root.exists() and any(root.iterdir()):
        raise SystemExit(f"Refusing to overwrite non-empty directory: {root}")
    root.mkdir(parents=True, exist_ok=True)

    # Step: create declared directories (sorted for determinism)
    for d in sorted(doc.get("directories", [])):
        (root / d).mkdir(parents=True, exist_ok=True)

    # Step: write source files (sorted for determinism)
    for path in sorted(doc["files"]):
        spec = doc["files"][path]
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(spec["content"], encoding="utf-8", newline="\n")
        print(f"  wrote {path}")

    # Step: generate dependency manifests (skip if blueprint already provides one)
    for ecosystem, packages in sorted(doc.get("dependencies", {}).items()):
        generator = MANIFEST_GENERATORS.get(ecosystem)
        if generator is None:
            print(f"  skipped manifest for unsupported ecosystem: {ecosystem}")
            continue
        filename, render = generator
        if any(Path(p).name == filename for p in doc["files"]):
            continue  # blueprint already ships its own manifest
        (root / filename).write_text(render(sorted(packages)), encoding="utf-8")
        print(f"  wrote {filename} ({ecosystem})")

    # Step: generate .env.example from environment layer
    env = doc.get("environment", {})
    if env and not any(Path(p).name == ".env.example" for p in doc["files"]):
        lines = [f"{name}={spec.get('example', '')}" for name, spec in sorted(env.items())]
        (root / ".env.example").write_text("\n".join(lines) + "\n", encoding="utf-8")
        print("  wrote .env.example")

    print(f"\nRepository materialized at: {root.resolve()}")


# --------------------------------------------------------------------- main

def main() -> None:
    parser = argparse.ArgumentParser(description="Materialize an SBL JSON document into a repository.")
    parser.add_argument("blueprint", help="Path to the SBL JSON file")
    parser.add_argument(
        "--output-dir",
        default=".",
        help="Directory to create the repository in (default: current folder)",
    )
    args = parser.parse_args()

    blueprint_path = Path(args.blueprint)
    if not blueprint_path.is_file():
        raise SystemExit(f"Blueprint file not found: {blueprint_path}")

    try:
        doc = json.loads(blueprint_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SystemExit(f"Invalid JSON in {blueprint_path}: {exc}")

    print("Validating blueprint...")
    try:
        warnings = validate(doc)
    except ValidationError as exc:
        raise SystemExit(f"VALIDATION FAILED: {exc}")

    for w in warnings:
        print(f"  WARNING: {w}")
    print("Validation passed.\n\nMaterializing...")

    materialize(doc, Path(args.output_dir))


if __name__ == "__main__":
    main()