"""Hygiene, neutrality, anti-duplication, and strict import verification tests."""

from __future__ import annotations

import ast
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

FORBIDDEN_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("em_dash", re.compile(r"\u2014")),
    ("en_dash", re.compile(r"\u2013")),
    ("short_l2", re.compile(r"(?i)\bL2\b")),
    ("calibrat_stem", re.compile(r"(?i)calibrat")),
    ("dotenv_autoload", re.compile(r"(?i)\b(?:load_dotenv|python-dotenv)\b")),
    (
        "competitor_or_model_name",
        re.compile(
            r"(?i)\b(?:harvey|cocounsel|lexisnexis|westlaw|claude|chatgpt|gpt-4|gpt-5|gemini|llama|mistral|deepseek|openai|anthropic)\b"
        ),
    ),
    ("live_paas_try_endpoint", re.compile(r"/api/v1/paas/try")),
)

NO_DUPLICATE_CORE_CLASSES = frozenset(
    {
        "FilingIntegrityGate",
        "PrivilegeWallGate",
        "BindingLegalActionGate",
        "SqliteLegalLedger",
        "BrainHarness",
        "SqliteBlockStore",
        "DecisionJournal",
        "JsonlDecisionJournal",
    }
)


def _tracked_source_files() -> list[Path]:
    files: list[Path] = []
    for rel in ("api", "web/src", "tests", "scripts"):
        base = REPO_ROOT / rel
        if base.is_dir():
            for path in sorted(base.rglob("*")):
                if path.is_file() and path.suffix in {".py", ".ts", ".tsx", ".css", ".html", ".mjs"}:
                    files.append(path)
    for top in (
        "README.md",
        "SECURITY.md",
        "pyproject.toml",
        "Dockerfile",
        "fly.toml",
        ".github/workflows/ci.yml",
        ".github/workflows/close-external-prs.yml",
        "web/index.html",
        "word-addin/manifest.xml",
        "word-addin/manifest.prod.xml",
        "outlook-addin/manifest.xml",
        "outlook-addin/manifest.prod.xml",
        "outlook-addin/launchevent.html",
        "outlook-addin/launchevent.js",
    ):
        p = REPO_ROOT / top
        if p.is_file():
            files.append(p)
    return files


def test_repo_hygiene_and_neutrality() -> None:
    violations: list[str] = []
    for path in _tracked_source_files():
        if path.name == "test_hygiene.py":
            continue
        content = path.read_text(encoding="utf-8")
        rel = path.relative_to(REPO_ROOT)
        for label, pattern in FORBIDDEN_PATTERNS:
            match = pattern.search(content)
            if match is not None:
                violations.append(f"{rel}: matched {label} ({match.group(0)!r})")
    assert violations == [], "Hygiene violations:\n" + "\n".join(violations)


def test_zero_duplicated_ramen_foundry_classes() -> None:
    for py_file in sorted((REPO_ROOT / "api").rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and node.name in NO_DUPLICATE_CORE_CLASSES:
                raise AssertionError(f"Duplicated core class {node.name} found in {py_file}")
            if isinstance(node, ast.FunctionDef) and node.name in {
                "scan_privilege_markers",
                "render_shadow_report",
            }:
                raise AssertionError(f"Duplicated core function {node.name} found in {py_file}")


def test_required_ramen_foundry_symbols_imported() -> None:
    engine_src = (REPO_ROOT / "api" / "engine.py").read_text(encoding="utf-8")
    for symbol in (
        "FilingIntegrityGate",
        "PrivilegeWallGate",
        "BindingLegalActionGate",
        "SqliteLegalLedger",
        "scan_privilege_markers",
        "BrainHarness",
        "SqliteBlockStore",
        "render_shadow_report",
        "JsonlDecisionJournal",
    ):
        assert symbol in engine_src, f"Expected imported symbol {symbol} in api/engine.py"
