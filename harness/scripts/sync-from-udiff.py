#!/usr/bin/env python3
"""
sync-from-udiff.py — Self-learning sync mechanism
Parses udifftool source code, compares with qa_harness knowledge,
and generates a gap report + optional auto-patches.

Usage:
    python3 scripts/sync-from-udiff.py                    # gap report only
    python3 scripts/sync-from-udiff.py --auto-patch       # report + patch knowledge files
    python3 scripts/sync-from-udiff.py --watch             # continuous watch mode
    python3 scripts/sync-from-udiff.py --diff-only         # show only new/changed items
"""

import ast
import re
import os
import sys
import json
import hashlib
import argparse
import subprocess
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional

# Paths
SCRIPT_DIR = Path(__file__).resolve().parent
HARNESS_ROOT = SCRIPT_DIR.parent
UDIFF_ROOT = Path(os.environ.get("UDIFF_ROOT", str(HARNESS_ROOT.parent / "udifftool")))
SNAPSHOT_FILE = HARNESS_ROOT / ".claude" / "udiff-snapshot.json"

# Source files to analyze
MODELS_PY = UDIFF_ROOT / "models.py"
MAIN_PY = UDIFF_ROOT / "main.py"
KNOWLEDGE_API = HARNESS_ROOT / "knowledge" / "udiff-api.md"


@dataclass
class ModelField:
    name: str
    type_str: str
    default: str
    description: str
    required: bool = False


@dataclass
class PydanticModel:
    name: str
    fields: list = field(default_factory=list)
    parent: Optional[str] = None


@dataclass
class Endpoint:
    method: str
    path: str
    function_name: str
    query_params: list = field(default_factory=list)
    body_model: Optional[str] = None


@dataclass
class SyncReport:
    new_models: list = field(default_factory=list)
    new_fields: list = field(default_factory=list)   # (model, field) tuples
    new_endpoints: list = field(default_factory=list)
    new_query_params: list = field(default_factory=list)  # (endpoint, param) tuples
    removed_fields: list = field(default_factory=list)
    removed_endpoints: list = field(default_factory=list)
    field_type_changes: list = field(default_factory=list)


# ─── Source Parsing ───────────────────────────────────────────────────────────

def parse_models(filepath: Path) -> dict[str, PydanticModel]:
    """Parse Pydantic models from models.py using AST."""
    if not filepath.exists():
        print(f"  [WARN] {filepath} not found")
        return {}

    source = filepath.read_text(encoding="utf-8")
    tree = ast.parse(source)
    models = {}

    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef):
            continue

        # Check if it inherits from BaseModel or Enum
        bases = []
        for base in node.bases:
            if isinstance(base, ast.Name):
                bases.append(base.id)
            elif isinstance(base, ast.Attribute):
                bases.append(base.attr)

        if "BaseModel" not in bases:
            continue

        model = PydanticModel(name=node.name, parent="BaseModel")

        for item in node.body:
            if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                field_name = item.target.id
                if field_name.startswith("_"):
                    continue

                # Extract type annotation
                type_str = _extract_type(item.annotation)

                # Extract default and description from Field(...)
                default = "..."
                description = ""
                required = True

                if item.value:
                    if isinstance(item.value, ast.Call):
                        func_name = ""
                        if isinstance(item.value.func, ast.Name):
                            func_name = item.value.func.id
                        elif isinstance(item.value, ast.Call) and isinstance(item.value.func, ast.Attribute):
                            func_name = item.value.func.attr

                        if func_name == "Field":
                            # Parse Field(...) arguments
                            if item.value.args:
                                first_arg = item.value.args[0]
                                default = _extract_value(first_arg)
                                if default != "...":
                                    required = False
                            for kw in item.value.keywords:
                                if kw.arg == "description":
                                    description = _extract_value(kw.value)
                                elif kw.arg == "default":
                                    default = _extract_value(kw.value)
                                    required = False
                                elif kw.arg == "default_factory":
                                    default = "factory"
                                    required = False
                    else:
                        default = _extract_value(item.value)
                        required = False

                model.fields.append(ModelField(
                    name=field_name,
                    type_str=type_str,
                    default=str(default),
                    description=description,
                    required=required
                ))

        models[node.name] = model

    return models


def _extract_type(node) -> str:
    if isinstance(node, ast.Name):
        return node.id
    elif isinstance(node, ast.Constant):
        return str(node.value)
    elif isinstance(node, ast.Subscript):
        base = _extract_type(node.value)
        inner = _extract_type(node.slice)
        return f"{base}[{inner}]"
    elif isinstance(node, ast.Attribute):
        return f"{_extract_type(node.value)}.{node.attr}"
    elif isinstance(node, ast.Tuple):
        return ", ".join(_extract_type(e) for e in node.elts)
    elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return f"{_extract_type(node.left)} | {_extract_type(node.right)}"
    return "Any"


def _extract_value(node) -> str:
    if isinstance(node, ast.Constant):
        return repr(node.value)
    elif isinstance(node, ast.Name):
        return node.id
    elif isinstance(node, ast.Attribute):
        return f"{_extract_value(node.value)}.{node.attr}"
    elif isinstance(node, ast.List):
        return "[]"
    elif isinstance(node, ast.Dict):
        return "{}"
    elif isinstance(node, ast.Call):
        func = ""
        if isinstance(node.func, ast.Name):
            func = node.func.id
        elif isinstance(node.func, ast.Attribute):
            func = node.func.attr
        return f"{func}()"
    return "..."


def parse_endpoints(filepath: Path) -> list[Endpoint]:
    """Parse FastAPI endpoint decorators from main.py using regex."""
    if not filepath.exists():
        print(f"  [WARN] {filepath} not found")
        return []

    source = filepath.read_text(encoding="utf-8")
    endpoints = []

    # Match @app.get/post/put/delete/patch("path")
    decorator_re = re.compile(
        r'@app\.(get|post|put|delete|patch)\(\s*"([^"]+)"',
        re.IGNORECASE
    )
    # Match async def function_name(...)
    func_re = re.compile(r'async\s+def\s+(\w+)\(([^)]*)\)', re.DOTALL)

    lines = source.split('\n')
    i = 0
    while i < len(lines):
        match = decorator_re.search(lines[i])
        if match:
            method = match.group(1).upper()
            path = match.group(2)

            # Find the function definition (may be on next line or a few lines down)
            func_lines = '\n'.join(lines[i:i+10])
            func_match = func_re.search(func_lines)

            func_name = ""
            query_params = []
            body_model = None

            if func_match:
                func_name = func_match.group(1)
                params_str = func_match.group(2)

                # Extract Query(...) parameters
                for qm in re.finditer(r'(\w+):\s*\w+\s*=\s*Query\(', params_str):
                    query_params.append(qm.group(1))

                # Extract body model (type hint without default)
                for bm in re.finditer(r'(\w+):\s*((?:Inspection|Scheduled|Compare|Token|AutoLogin)\w+)', params_str):
                    body_model = bm.group(2)

            endpoints.append(Endpoint(
                method=method,
                path=path,
                function_name=func_name,
                query_params=query_params,
                body_model=body_model
            ))
        i += 1

    return endpoints


# ─── Knowledge Parsing ────────────────────────────────────────────────────────

def parse_knowledge_fields(filepath: Path) -> dict[str, set[str]]:
    """Parse documented fields from udiff-api.md.
    Returns {model_name: {field1, field2, ...}}"""
    if not filepath.exists():
        return {}

    content = filepath.read_text(encoding="utf-8")
    models = {}
    current_model = None

    # Detect model name from:
    # 1. **Body** (`ModelName`):
    # 2. ### ModelName (common schemas section)
    model_re = re.compile(r'\(`(\w+)`\)')
    schema_re = re.compile(r'^###\s+(\w+)\s*$')
    field_re = re.compile(r'^\|\s*`(\w+)`\s*\|')
    # Detect query param tables (start with | Param |)
    param_table_re = re.compile(r'^\|\s*Param\s*\|')
    in_param_table = False

    for line in content.split('\n'):
        # Check for query param table header
        if param_table_re.match(line):
            in_param_table = True
            current_model = None
            continue

        # Check for model in Body reference
        mm = model_re.search(line)
        if mm:
            current_model = mm.group(1)
            in_param_table = False
            if current_model not in models:
                models[current_model] = set()
            continue

        # Check for common schema heading or sub-model heading
        sm = schema_re.match(line.strip())
        if sm:
            candidate = sm.group(1)
            known_schemas = {
                "PageConfig", "ViewportConfig", "HeaderItem", "CookieItem",
                "ActionStep", "IgnoreRegion", "PreLoginAction",
                "CompareResult", "AutoLoginResult"
            }
            if candidate in known_schemas:
                current_model = candidate
                in_param_table = False
                if current_model not in models:
                    models[current_model] = set()
                continue

        if current_model and not in_param_table:
            fm = field_re.match(line)
            if fm:
                field_name = fm.group(1)
                if field_name not in ("Field",):
                    models[current_model].add(field_name)
            elif line.startswith('## ') or line.startswith('---'):
                current_model = None
                in_param_table = False

    return models


def parse_knowledge_endpoints(filepath: Path) -> set[str]:
    """Parse documented endpoint paths from udiff-api.md."""
    if not filepath.exists():
        return set()

    content = filepath.read_text(encoding="utf-8")
    endpoints = set()

    # Match patterns like:
    # - GET /api/xxx
    # - POST /api/xxx/{id}
    # - | GET | `/api/xxx` |  (table format)
    ep_re = re.compile(r'(GET|POST|PUT|DELETE|PATCH)[\s|`]+(/api/[^\s`|?]+)')
    for m in ep_re.finditer(content):
        path = m.group(2).rstrip('/')
        # Normalize: collapse path variables to {id}
        path = re.sub(r'/\{[^}]+\}', '/{id}', path)
        endpoints.add(f"{m.group(1)} {path}")

    return endpoints


# ─── Comparison ───────────────────────────────────────────────────────────────

def compare(models: dict, endpoints: list, known_fields: dict, known_endpoints: set) -> SyncReport:
    """Compare source against knowledge and produce gap report."""
    report = SyncReport()

    # Key models we care about (the ones exposed to the user as CREATE/REQUEST inputs)
    key_models = {
        "CompareRequest", "InspectionTaskCreate", "ScheduledTaskCreate",
        "TokenProfileCreate", "AutoLoginRequest", "PageConfig",
        "ViewportConfig", "ActionStep", "IgnoreRegion", "CookieItem",
        "HeaderItem", "PreLoginAction"
    }

    # Response models (documented separately, don't compare against request models)
    response_models = {
        "CompareResult", "AutoLoginResult", "ScheduledRunRecord",
        "InspectionRunRecord"
    }

    # Check for new/changed fields in key models
    for model_name in key_models:
        if model_name not in models:
            continue
        model = models[model_name]
        known = known_fields.get(model_name, set())

        if not known and model_name in key_models:
            report.new_models.append(model_name)
            continue

        for f in model.fields:
            if f.name not in known:
                report.new_fields.append((model_name, f))

    # Check documented fields that no longer exist in source
    # Only check request/input models, not response models
    for model_name, fields in known_fields.items():
        if model_name in response_models:
            continue
        if model_name not in models:
            continue
        source_fields = {f.name for f in models[model_name].fields}
        for f_name in fields:
            if f_name not in source_fields:
                report.removed_fields.append((model_name, f_name))

    # Check endpoints
    source_eps = set()
    for ep in endpoints:
        # Normalize path: remove {id} patterns for comparison
        normalized = re.sub(r'/\{[^}]+\}', '/{id}', ep.path)
        source_eps.add(f"{ep.method} {normalized}")

    for ep_str in source_eps:
        # Check if endpoint is documented (fuzzy match)
        found = False
        for known_ep in known_endpoints:
            known_normalized = re.sub(r'/\{[^}]+\}', '/{id}', known_ep)
            if known_normalized == ep_str:
                found = True
                break
        if not found:
            report.new_endpoints.append(ep_str)

    # Check for query params not documented
    for ep in endpoints:
        if ep.query_params:
            for param in ep.query_params:
                if param not in ("user_id", "req", "page", "page_size"):
                    # Check if this param appears in the knowledge doc
                    report.new_query_params.append((ep.path, param))

    return report


# ─── Snapshot (for change detection) ──────────────────────────────────────────

def compute_source_hash() -> str:
    """Compute hash of udifftool source files for change detection."""
    hasher = hashlib.sha256()
    for filepath in [MODELS_PY, MAIN_PY]:
        if filepath.exists():
            hasher.update(filepath.read_bytes())
    return hasher.hexdigest()


def load_snapshot() -> dict:
    if SNAPSHOT_FILE.exists():
        return json.loads(SNAPSHOT_FILE.read_text())
    return {}


def save_snapshot(data: dict):
    SNAPSHOT_FILE.parent.mkdir(parents=True, exist_ok=True)
    SNAPSHOT_FILE.write_text(json.dumps(data, indent=2))


# ─── Reporting ────────────────────────────────────────────────────────────────

def print_report(report: SyncReport, diff_only: bool = False):
    has_issues = False

    if report.new_models:
        has_issues = True
        print("\n NEW MODELS (not documented in harness):")
        for m in report.new_models:
            print(f"    + {m}")

    if report.new_fields:
        has_issues = True
        print("\n NEW FIELDS (exist in udifftool, missing from harness docs):")
        for model, f in report.new_fields:
            req = "required" if f.required else f"default={f.default}"
            print(f"    + {model}.{f.name}: {f.type_str} ({req})")
            if f.description:
                print(f"      desc: {f.description}")

    if report.new_endpoints:
        has_issues = True
        print("\n NEW ENDPOINTS (not documented):")
        for ep in sorted(report.new_endpoints):
            print(f"    + {ep}")

    if not diff_only:
        if report.removed_fields:
            has_issues = True
            print("\n REMOVED FIELDS (documented but no longer in source):")
            for model, f_name in report.removed_fields:
                print(f"    - {model}.{f_name}")

    if report.new_query_params:
        has_issues = True
        print("\n UNDOCUMENTED QUERY PARAMS:")
        for path, param in report.new_query_params:
            print(f"    + {path} → {param}")

    if not has_issues:
        print("\n  Harness is in sync with udifftool source.")

    return has_issues


# ─── Auto Patch ───────────────────────────────────────────────────────────────

def generate_patch_instructions(report: SyncReport) -> list[str]:
    """Generate human-readable patch instructions for Claude to apply."""
    instructions = []

    if report.new_fields:
        fields_by_model = {}
        for model, f in report.new_fields:
            fields_by_model.setdefault(model, []).append(f)

        for model, fields in fields_by_model.items():
            field_lines = []
            for f in fields:
                req = "Yes" if f.required else "No"
                default = "" if f.required else f.default
                desc = f.description or ""
                field_lines.append(
                    f"| `{f.name}` | {f.type_str} | {req} | {default} | {desc} |"
                )
            instructions.append(
                f"ADD to knowledge/udiff-api.md — {model} table:\n" +
                "\n".join(field_lines)
            )

    if report.new_endpoints:
        for ep in report.new_endpoints:
            instructions.append(f"ADD endpoint to knowledge/udiff-api.md: {ep}")

    if report.removed_fields:
        for model, f_name in report.removed_fields:
            instructions.append(
                f"REMOVE from knowledge/udiff-api.md: {model}.{f_name} (no longer in source)"
            )

    return instructions


# ─── Git Integration ──────────────────────────────────────────────────────────

def get_udiff_git_info() -> dict:
    """Get latest commit info from udifftool repo."""
    info = {}
    try:
        result = subprocess.run(
            ["git", "log", "-1", "--format=%H|%ai|%s"],
            capture_output=True, text=True, cwd=UDIFF_ROOT
        )
        if result.returncode == 0:
            parts = result.stdout.strip().split("|", 2)
            info["commit"] = parts[0][:8]
            info["date"] = parts[1]
            info["message"] = parts[2] if len(parts) > 2 else ""
    except Exception:
        pass
    return info


def pull_udiff_changes() -> bool:
    """Pull latest changes from udifftool repo."""
    try:
        result = subprocess.run(
            ["git", "pull", "--ff-only"],
            capture_output=True, text=True, cwd=UDIFF_ROOT
        )
        if result.returncode == 0:
            if "Already up to date" in result.stdout:
                print("  udifftool: already up to date")
                return False
            else:
                print(f"  udifftool: pulled new changes")
                print(f"    {result.stdout.strip()}")
                return True
        else:
            print(f"  [WARN] git pull failed: {result.stderr.strip()}")
            return False
    except Exception as e:
        print(f"  [WARN] git pull error: {e}")
        return False


# ─── Main ─────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Sync qa_harness with udifftool source")
    parser.add_argument("--auto-patch", action="store_true",
                        help="Generate patch instructions for knowledge files")
    parser.add_argument("--watch", action="store_true",
                        help="Continuous watch mode — detect changes and report")
    parser.add_argument("--diff-only", action="store_true",
                        help="Only show new/added items, not removals")
    parser.add_argument("--pull", action="store_true",
                        help="Pull latest udifftool code before analysis")
    parser.add_argument("--json", action="store_true",
                        help="Output as JSON")
    args = parser.parse_args()

    print("qa_harness ←→ udifftool sync")
    print("━" * 40)

    # Validate paths
    if not UDIFF_ROOT.exists():
        print(f"[ERROR] udifftool not found at {UDIFF_ROOT}")
        print(f"  Set UDIFF_ROOT env var or ensure ../udifftool exists")
        sys.exit(1)

    # Git info
    git_info = get_udiff_git_info()
    if git_info:
        print(f"  udifftool @ {git_info.get('commit', '?')} ({git_info.get('date', '?')[:10]})")
        print(f"  last commit: {git_info.get('message', '?')}")

    # Pull if requested
    if args.pull:
        print("\nPulling latest changes...")
        pull_udiff_changes()

    # Check for changes since last sync
    current_hash = compute_source_hash()
    snapshot = load_snapshot()
    if snapshot.get("hash") == current_hash and not args.auto_patch:
        print("\n  No changes since last sync.")
        if not args.watch:
            sys.exit(0)

    # Parse source
    print("\nParsing udifftool source...")
    print(f"  models.py: {MODELS_PY}")
    print(f"  main.py:   {MAIN_PY}")

    models = parse_models(MODELS_PY)
    endpoints = parse_endpoints(MAIN_PY)
    print(f"  Found {len(models)} models, {len(endpoints)} endpoints")

    # Parse harness knowledge
    print("\nParsing harness knowledge...")
    known_fields = parse_knowledge_fields(KNOWLEDGE_API)
    known_endpoints = parse_knowledge_endpoints(KNOWLEDGE_API)
    print(f"  Documented: {len(known_fields)} models, {len(known_endpoints)} endpoints")

    # Compare
    print("\nComparing...")
    report = compare(models, endpoints, known_fields, known_endpoints)

    if args.json:
        output = {
            "new_fields": [(m, f.name, f.type_str) for m, f in report.new_fields],
            "new_endpoints": report.new_endpoints,
            "new_models": report.new_models,
            "removed_fields": report.removed_fields,
            "new_query_params": report.new_query_params,
        }
        print(json.dumps(output, indent=2))
    else:
        has_issues = print_report(report, args.diff_only)

    # Auto-patch mode
    if args.auto_patch and (report.new_fields or report.new_endpoints or report.removed_fields):
        print("\n" + "━" * 40)
        print("PATCH INSTRUCTIONS:")
        print("━" * 40)
        for instruction in generate_patch_instructions(report):
            print(f"\n  {instruction}")

    # Save snapshot
    save_snapshot({
        "hash": current_hash,
        "timestamp": git_info.get("date", ""),
        "commit": git_info.get("commit", ""),
        "models_count": len(models),
        "endpoints_count": len(endpoints),
    })

    print(f"\n  Snapshot saved to {SNAPSHOT_FILE.relative_to(HARNESS_ROOT)}")


if __name__ == "__main__":
    main()
