"""
Bandit Security Analysis Integration.
Executes Bandit CLI in a secure subprocess to detect Python security vulnerabilities:
- Hardcoded passwords and API tokens (B105, B106)
- Unsafe eval() and exec() calls (B307, B102)
- Dangerous subprocess invocation with shell=True (B602)
- Weak cryptographic hashes and ciphers (B303, B304)
- Unsafe YAML loading (B506)
Captures native tool severity and confidence levels.
"""
import json
import logging
from pathlib import Path
import subprocess
import sys
from typing import Any, Dict, List

logger = logging.getLogger("fixora.services.analysis.bandit")


def analyze_with_bandit(extracted_root: Path, timeout: int = 30) -> List[Dict[str, Any]]:
    """
    Execute Bandit on the extracted directory and parse structured security findings.
    Runs via sys.executable in a secure subprocess with no shell expansion.
    """
    resolved_root = extracted_root.resolve()
    issues: List[Dict[str, Any]] = []

    cmd = [
        sys.executable,
        "-m",
        "bandit",
        "-r",
        str(resolved_root),
        "-f",
        "json",
        "-q",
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
        logger.warning("Bandit is not installed or not found on PATH. Skipping Bandit analysis.")
        return []
    except subprocess.TimeoutExpired:
        logger.error("Bandit analysis timed out after %s seconds.", timeout)
        return []
    except Exception as exc:
        logger.error("Failed to execute Bandit: %s", exc, exc_info=True)
        return []

    output = proc.stdout.strip()
    if not output:
        return []

    try:
        data = json.loads(output)
    except json.JSONDecodeError as exc:
        logger.warning("Failed to parse Bandit JSON output: %s", exc)
        return []

    results = data.get("results", [])
    for res in results:
        filename_raw = res.get("filename", "")
        test_id = res.get("test_id", "")
        test_name = res.get("test_name", "")
        issue_text = res.get("issue_text", "")
        issue_severity = (res.get("issue_severity") or "LOW").upper()
        issue_confidence = (res.get("issue_confidence") or "LOW").upper()
        line_num = res.get("line_number")
        code_snippet = (res.get("code") or "").strip() or None

        # Convert to relative path
        try:
            rel_path = Path(filename_raw).resolve().relative_to(resolved_root).as_posix()
        except (ValueError, TypeError):
            rel_path = Path(filename_raw).name

        # Map to standardized severity
        severity = _map_bandit_severity(issue_severity, issue_confidence)

        issues.append({
            "file_path": rel_path,
            "line_number": line_num,
            "column_number": None,
            "issue_type": "security_issue",
            "severity": severity,
            "title": f"Security [{test_id}]: {issue_text}",
            "description": (
                f"{issue_text} (Test: {test_name}, Severity: {issue_severity}, "
                f"Confidence: {issue_confidence})"
            ),
            "tool_name": "bandit",
            "code_snippet": code_snippet,
        })

    logger.info("Bandit security analysis found %d issues in %s", len(issues), resolved_root)
    return issues


def _map_bandit_severity(severity: str, confidence: str) -> str:
    """
    Map Bandit tool severity and confidence into: Critical, High, Medium, Low.
    """
    if severity == "HIGH" and confidence == "HIGH":
        return "Critical"
    if severity == "HIGH":
        return "High"
    if severity == "MEDIUM":
        return "Medium"
    return "Low"
