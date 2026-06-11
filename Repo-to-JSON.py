#!/usr/bin/env python3
"""
SBL Repository Extractor v1.0
Scans an existing repository and emits a Software Blueprint Language (SBL)
v1.0 JSON document, the inverse of the Materializer.

Usage:
    python json-to-repo.py ./my-app
    python json-to-repo.py ./my-app --output blueprint.json
"""

import argparse
import json
import re
import sys
from pathlib import Path

IGNORED_DIRS = {
    ".git", ".hg", ".svn", "node_modules", ".venv", "venv", "__pycache__",
    ".idea", ".vscode", "dist", "build", ".pytest_cache", ".mypy_cache",
    "coverage", ".tox", "eggs", ".eggs",
}
IGNORED_FILES = {".DS_Store", "todos.db"}
IGNORED_SUFFIXES = {".pyc", ".pyo", ".db", ".sqlite", ".sqlite3", ".log"}

LANGUAGE_MAP = {
    ".py": "python", ".js": "javascript", ".ts": "typescript",
    ".jsx": "javascript", ".tsx": "typescript", ".html": "html",
    ".css": "css", ".scss": "css", ".json": "json", ".md": "markdown",
    ".yml": "yaml", ".yaml": "yaml", ".sh": "shell", ".sql": "sql",
    ".rb": "ruby", ".go": "go", ".rs": "rust", ".java": "java",
    ".toml": "toml", ".env": "other", ".txt": "other",
}

# Route decorators / registrations: FastAPI, Flask, Express
API_PATTERNS = [
    re.compile(r'@(?:\w+)\.(get|post|put|patch|delete)\(\s*["\']([^"\']+)["\']'),
    re.compile(r'\b(?:app|router)\.(get|post|put|patch|delete)\(\s*["\']([^"\']+)["\']'),
]

CREATE_TABLE_RE = re.compile(
    r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?[\"'`]?(\w+)[\"'`]?\s*\((.*?)\)",
    re.IGNORECASE | re.DOTALL,
)
COLUMN_RE = re.compile(r"^[\"'`]?(\w+)[\"'`]?\s+(\w+)(.*)$", re.IGNORECASE)
ENV_REF_RE = re.compile(
    r'os\.environ(?:\.get)?\(\s*["\'](\w+)["\']'
    r'|process\.env\.(\w+)'
    r'|os\.getenv\(\s*["\'](\w+)["\']'
)
PY_EXPORT_RE = re.compile(r"^(?:class|def)\s+([A-Za-z_]\w*)", re.MULTILINE)
PY_ASSIGN_RE = re.compile(r"^([a-z_]\w*)\s*=\s*(?:FastAPI|Flask|APIRouter)\(", re.MULTILINE)
JS_EXPORT_RE = re.compile(
    r"export\s+(?:default\s+)?(?:async\s+)?(?:function|class|const|let|var)\s+([A-Za-z_$][\w$]*)"
    r"|module\.exports\s*=\s*\{?\s*([A-Za-z_$][\w$]*)"
)
HTML_REF_RE = re.compile(r'(?:src|href)\s*=\s*["\']([^"\':]+\.(?:js|css))["\']')


def is_text_file(path: Path) -> bool:
    try:
        chunk = path.open("rb").read(8192)
    except OSError:
        return False
    return b"\x00" not in chunk


def detect_language(path: Path) -> str:
    return LANGUAGE_MAP.get(path.suffix.lower(), "other")


def extract_exports(rel_path: str, content: str) -> list[str]:
    lang = detect_language(Path(rel_path))
    exports: list[str] = []
    if lang == "python":
        exports += [m for m in PY_EXPORT_RE.findall(content) if not m.startswith("_")]
        exports += PY_ASSIGN_RE.findall(content)
    elif lang in ("javascript", "typescript"):
        exports += [a or b for a, b in JS_EXPORT_RE.findall(content)]
    return sorted(set(filter(None, exports)))


def extract_apis(files: dict) -> list[dict]:
    apis, seen = [], set()
    for spec in files.values():
        for pattern in API_PATTERNS:
            for method, route in pattern.findall(spec["content"]):
                key = (method.upper(), route)
                if key in seen:
                    continue
                seen.add(key)
                apis.append({
                    "name": f"{method.upper()} {route}",
                    "route": route,
                    "method": method.upper(),
                    "auth": False,
                    "description": "",
                    "request_body": {},
                    "response": {},
                })
    return sorted(apis, key=lambda a: (a["route"], a["method"]))


def extract_database(files: dict) -> dict:
    engine = "none"
    blob = "\n".join(spec["content"] for spec in files.values())
    if "sqlite3" in blob or "sqlite:///" in blob:
        engine = "sqlite"
    elif "psycopg" in blob or "postgresql://" in blob:
        engine = "postgresql"
    elif "pymysql" in blob or "mysql://" in blob:
        engine = "mysql"

    tables = []
    for name, body in CREATE_TABLE_RE.findall(blob):
        columns = []
        # split on commas not inside parentheses
        for raw in re.split(r",(?![^(]*\))", body):
            raw = " ".join(raw.split()).strip().strip('"')
            m = COLUMN_RE.match(raw)
            if not m or m.group(1).upper() in ("PRIMARY", "FOREIGN", "UNIQUE", "CHECK", "CONSTRAINT"):
                continue
            col, ctype, rest = m.group(1), m.group(2).lower(), m.group(3).upper()
            default = None
            dm = re.search(r"DEFAULT\s+(\S+)", rest)
            if dm:
                default = dm.group(1).strip("'\"")
            columns.append({
                "name": col,
                "type": ctype,
                "nullable": "NOT NULL" not in rest,
                "primary_key": "PRIMARY KEY" in rest,
                "unique": "UNIQUE" in rest or "PRIMARY KEY" in rest,
                "default": default,
            })
        if columns:
            tables.append({"name": name, "columns": columns})

    if engine == "none" and tables:
        engine = "sqlite"
    return {"engine": engine, "tables": tables}


def extract_environment(files: dict) -> dict:
    env: dict = {}
    # 1) declared examples in .env.example / .env.sample
    for path, spec in files.items():
        if Path(path).name in (".env.example", ".env.sample"):
            for line in spec["content"].splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    name, _, example = line.partition("=")
                    env[name.strip()] = {
                        "required": False,
                        "description": "",
                        "example": example.strip(),
                    }
    # 2) references in code
    for spec in files.values():
        for groups in ENV_REF_RE.findall(spec["content"]):
            name = next(g for g in groups if g)
            env.setdefault(name, {"required": False, "description": "", "example": ""})
    return dict(sorted(env.items()))


def extract_dependencies(files: dict) -> dict:
    deps: dict = {}
    for path, spec in files.items():
        name = Path(path).name
        if name == "requirements.txt":
            pkgs = [
                l.strip() for l in spec["content"].splitlines()
                if l.strip() and not l.strip().startswith(("#", "-"))
            ]
            if pkgs:
                deps["pip"] = sorted(pkgs)
        elif name == "package.json":
            try:
                pkg = json.loads(spec["content"])
            except json.JSONDecodeError:
                continue
            npm = [f"{k}@{v}" for k, v in pkg.get("dependencies", {}).items()]
            if npm:
                deps["npm"] = sorted(npm)
    return deps


def extract_relationships(files: dict) -> list[dict]:
    rels, seen = [], set()
    by_name = {}
    for path in files:
        by_name.setdefault(Path(path).name, path)

    for path, spec in files.items():
        lang = detect_language(Path(path))
        content = spec["content"]
        if lang == "html":
            for ref in HTML_REF_RE.findall(content):
                target = by_name.get(Path(ref).name)
                if target and (path, target) not in seen:
                    seen.add((path, target))
                    rels.append({"source": path, "target": target, "type": "imports"})
        elif lang == "python":
            for m in re.findall(r"^\s*(?:from|import)\s+([\w.]+)", content, re.MULTILINE):
                candidate = m.replace(".", "/") + ".py"
                target = files.get(candidate) and candidate or by_name.get(Path(candidate).name)
                if target and target != path and (path, target) not in seen:
                    seen.add((path, target))
                    rels.append({"source": path, "target": target, "type": "imports"})
        elif lang in ("javascript", "typescript"):
            for m in re.findall(r"""(?:require\(|from\s+)["']\.{1,2}/([^"']+)["']""", content):
                stem = Path(m).name
                target = next(
                    (p for n, p in by_name.items() if Path(n).stem == Path(stem).stem), None
                )
                if target and target != path and (path, target) not in seen:
                    seen.add((path, target))
                    rels.append({"source": path, "target": target, "type": "imports"})
    return sorted(rels, key=lambda r: (r["source"], r["target"]))


def extract_execution(files: dict) -> dict:
    entry_points = []
    for path, spec in files.items():
        name = Path(path).name
        if '__name__ == "__main__"' in spec["content"] or "__name__ == '__main__'" in spec["content"]:
            entry_points.append(path)
        elif name in ("index.js", "server.js", "main.js") and "listen(" in spec["content"]:
            entry_points.append(path)
    return {"entryPoints": sorted(set(entry_points))}


def extract_metadata(files: dict, execution: dict, deps: dict) -> dict:
    build, run, test = [], "", ""
    if "pip" in deps:
        build.append("pip install -r requirements.txt")
    if "npm" in deps:
        build.append("npm install")
    if execution["entryPoints"]:
        ep = execution["entryPoints"][0]
        run = f"python {ep}" if ep.endswith(".py") else f"node {ep}"
    if any("pytest" in p for p in deps.get("pip", [])) or any(
        Path(p).name.startswith("test_") for p in files
    ):
        test = "pytest"
    docker = {"base_image": "", "expose_port": 0}
    if "pip" in deps:
        docker["base_image"] = "python:3.12-slim"
    elif "npm" in deps:
        docker["base_image"] = "node:20-slim"
    return {"build_commands": build, "run_command": run, "test_command": test, "docker": docker}


# --------------------------------------------------------------------- scan

def scan_repository(root: Path) -> dict:
    files: dict = {}
    skipped: list[str] = []
    for path in sorted(root.rglob("*")):
        if path.is_dir():
            continue
        rel = path.relative_to(root)
        if any(part in IGNORED_DIRS for part in rel.parts):
            continue
        if rel.name in IGNORED_FILES or path.suffix.lower() in IGNORED_SUFFIXES:
            continue
        if not is_text_file(path):
            skipped.append(str(rel))
            continue
        rel_str = rel.as_posix()
        content = path.read_text(encoding="utf-8", errors="replace")
        files[rel_str] = {
            "language": detect_language(path),
            "purpose": "",
            "exports": extract_exports(rel_str, content),
            "content": content,
        }

    for s in skipped:
        print(f"  WARNING: skipped binary file: {s}", file=sys.stderr)
    if not files:
        raise SystemExit(f"No readable text files found under: {root}")

    directories = sorted(
        {p.as_posix() for f in files for p in Path(f).parents if p.as_posix() != "."}
    )
    deps = extract_dependencies(files)
    execution = extract_execution(files)

    return {
        "version": "1.0",
        "project": {
            "name": root.resolve().name,
            "version": "1.0.0",
            "description": "",
        },
        "files": files,
        "directories": directories,
        "dependencies": deps,
        "apis": extract_apis(files),
        "database": extract_database(files),
        "relationships": extract_relationships(files),
        "environment": extract_environment(files),
        "execution": execution,
        "metadata": extract_metadata(files, execution, deps),
    }


# --------------------------------------------------------------------- main

def main() -> None:
    parser = argparse.ArgumentParser(description="Extract an SBL JSON blueprint from a repository.")
    parser.add_argument("repository", help="Path to the repository root")
    parser.add_argument("--output", help="Write JSON to this file (default: stdout)")
    args = parser.parse_args()

    root = Path(args.repository)
    if not root.is_dir():
        raise SystemExit(f"Repository directory not found: {root}")

    print(f"Scanning {root.resolve()}...", file=sys.stderr)
    doc = scan_repository(root)
    print(f"  {len(doc['files'])} files, {len(doc['directories'])} directories", file=sys.stderr)

    output = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        Path(args.output).write_text(output, encoding="utf-8")
        print(f"Blueprint written to: {args.output}", file=sys.stderr)
    else:
        sys.stdout.write(output)


if __name__ == "__main__":
    main()