# RepoParse

A bidirectional pipeline that converts entire software repositories to and from a single JSON document, using **Software Blueprint Language (SBL) v1.0**.

## Overview

RepoParse lets you serialize any codebase into a portable JSON blueprint — capturing file contents, API routes, database schemas, dependencies, environment variables, and module relationships — then materialize that blueprint back into a runnable project on disk. It's designed as the bridge between AI-generated code and real file systems.

```
┌──────────────┐     Repo-to-JSON.py      ┌──────────────┐
│  Repository  │ ────────────────────────▶ │  SBL JSON    │
│  (on disk)   │ ◀──────────────────────── │  (blueprint) │
└──────────────┘     JSON-to-Repo.py       └──────────────┘
```

## Installation

Requires Python 3.9+. No external dependencies — uses only the standard library.

```bash
git clone https://github.com/<user>/RepoParse.git
cd RepoParse
```

## Usage

### Extract a repository to JSON

```bash
python Repo-to-JSON.py /path/to/my-project
python Repo-to-JSON.py /path/to/my-project --output blueprint.json
```

Scans the directory, analyzes the codebase, and outputs an SBL v1.0 JSON document to stdout (or a file). The extractor automatically detects:

- **Language** per file (Python, JavaScript, TypeScript, HTML, CSS, SQL, etc.)
- **API routes** — FastAPI decorators, Flask/Express route registrations
- **Database schema** — `CREATE TABLE` statements parsed into tables and columns
- **Dependencies** — from `requirements.txt` and `package.json`
- **Environment variables** — from `.env.example` files and `os.environ`/`process.env` references
- **Module relationships** — import statements across the codebase
- **Execution entry points** — `__main__` blocks and common server files
- **Exports** — public classes, functions, and services per file

### Materialize JSON to a repository

```bash
python JSON-to-Repo.py blueprint.json
python JSON-to-Repo.py blueprint.json --output-dir ./my-app
```

Validates the blueprint against all SBL rules, then materializes it — creating directories, writing source files, and generating dependency manifests and `.env.example` as needed. Validation failures are hard errors with descriptive messages.

### Generate JSON from an idea (with an LLM)

Feed `SystemPrompt.md` to an LLM along with your app description. The model will emit SBL-compliant JSON that can be directly materialized with `JSON-to-Repo.py`.

## SBL Blueprint Structure

```json
{
  "version": "1.0",
  "project": { "name": "...", "version": "...", "description": "..." },
  "files": {
    "path/to/file.py": {
      "language": "python",
      "purpose": "What this file does",
      "exports": ["ClassName", "function_name"],
      "content": "# Full source code"
    }
  },
  "directories": ["path", "path/to"],
  "dependencies": { "pip": ["package>=1.0"], "npm": ["package@^2.0"] },
  "apis": [{ "name": "GET /users", "route": "/users", "method": "GET", ... }],
  "database": { "engine": "sqlite", "tables": [...] },
  "relationships": [{ "source": "...", "target": "...", "type": "imports" }],
  "environment": { "PORT": { "required": false, "description": "", "example": "8000" } },
  "execution": { "entryPoints": ["backend/main.py"] },
  "metadata": {
    "build_commands": ["pip install -r requirements.txt"],
    "run_command": "python backend/main.py",
    "test_command": "pytest",
    "docker": { "base_image": "python:3.12-slim", "expose_port": 8000 }
  }
}
```

A complete example blueprint for a full-stack todo app is included in `example.json`.

## Validation Rules

The materializer enforces strict validation:

| Rule | Type |
|---|---|
| No absolute paths, traversal (`..`), or Windows drive letters | Hard error |
| All file paths must have a `content` key | Hard error |
| Every API route must appear verbatim in file contents | Warning |
| Relationship source/target must match a file path or export | Warning |
| Directories must cover every ancestor of every file | Warning |
| Database engine set requires non-empty tables | Warning |

## Files

| File | Purpose |
|---|---|
| `Repo-to-JSON.py` | Repository scanner — extracts SBL JSON from a codebase |
| `JSON-to-Repo.py` | Repository materializer — validates and writes SBL JSON to disk |
| `SystemPrompt.md` | LLM prompt template for generating SBL-compliant JSON |
| `example.json` | Complete SBL blueprint for a todo app (FastAPI + vanilla frontend + SQLite) |

## License

MIT
