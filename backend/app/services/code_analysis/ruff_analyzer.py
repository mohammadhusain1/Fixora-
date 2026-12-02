"""
Ruff Static Analysis Integration.
Executes Ruff CLI in a secure subprocess with JSON output formatting:
- Detects undefined names (F821)
- Detects unused imports (F401)
- Detects unused variables (F841)
- Detects style violations and common bug patterns
- Maps rule codes to structured severity and issue types
"""
import json
import logging
from pathlib import Path
import subprocess
import sys
from typing import Any, Dict, List

logger = logging.getLogger("fixora.services.analysis.ruff")


def analyze_with_ruff(extracted_root: Path, timeout: int = 30) -> List[Dict[str, Any]]:
    """
    Execute Ruff on the extracted directory and parse structured JSON diagnostics.
    Runs via sys.executable in a secure subprocess with no shell expansion.
    """
    resolved_root = extracted_root.resolve()
    issues: List[Dict[str, Any]] = []

    cmd = [
        sys.executable,
        "-m",
        "ruff",
        "check",
        str(resolved_root),
        "--output-format",
        "json",
        "--no-fix",
        "--exit-zero",
    ]

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError:
        logger.warning("Ruff is not installed or not found on PATH. Skipping Ruff analysis.")
        return []
    except subprocess.TimeoutExpired:
        logger.error("Ruff analysis timed out after %s seconds.", timeout)
        return []
    except Exception as exc:
        logger.error("Failed to execute Ruff: %s", exc, exc_info=True)
        return []

    output = proc.stdout.strip()
    if not output:
        return []

    try:
        raw_diagnostics = json.loads(output)
    except json.JSONDecodeError as exc:
        logger.warning("Failed to parse Ruff JSON output: %s", exc)
        return []

    for diag in raw_diagnostics:
        filename_raw = diag.get("filename", "")
        code = diag.get("code", "")
        message = diag.get("message", "")
        location = diag.get("location", {})
        line_num = location.get("row")
        col_num = location.get("column")

        # Convert to relative path
        try:
            rel_path = Path(filename_raw).resolve().relative_to(resolved_root).as_posix()
        except (ValueError, TypeError):
            rel_path = Path(filename_raw).name

        # Severity and issue type mapping
        severity, issue_type = _classify_ruff_issue(code)

        # Code snippet extraction if available
        snippet = None
        target_file = resolved_root / rel_path
        if line_num and target_file.is_file():
            try:
                lines = target_file.read_text(encoding="utf-8", errors="replace").splitlines()
                if 0 < line_num <= len(lines):
                    snippet = lines[line_num - 1].strip()
            except Exception:
                pass

        issues.append({
            "file_path": rel_path,
            "line_number": line_num,
            "column_number": col_num,
            "issue_type": issue_type,
            "severity": severity,
            "title": f"Ruff [{code}]: {message}",
            "description": message,
            "tool_name": "ruff",
            "code_snippet": snippet,
        })

    logger.info("Ruff analysis found %d issues in %s", len(issues), resolved_root)
    return issues


def _classify_ruff_issue(code: str) -> tuple[str, str]:
    """
    Map Ruff rule codes to standardized severity and issue_type.
    """
    if code == "F821":
        return "High", "undefined_name"
    if code == "F401":
        return "Low", "unused_import"
    if code == "F841":
        return "Low", "unused_variable"
    if code.startswith("F"):
        return "High", "pyflakes_error"
    if code.startswith("E") or code.startswith("W"):
        return "Low", "style_violation"
    if code.startswith("B"):
        return "Medium", "bugbear_issue"
    if code.startswith("S"):
        return "High", "security_issue"
    return "Medium", "code_quality"
