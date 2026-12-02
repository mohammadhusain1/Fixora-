"""
Test Detection Service for FIXORA Docker Sandbox (Step 8).
Inspects project source directories to identify programming languages, test frameworks,
and test files. Returns strictly predefined, safe command arguments.
Never executes uploaded code, shell scripts, package scripts, or Dockerfiles.
"""
from dataclasses import dataclass, field
import json
import logging
import os
from pathlib import Path
import re
from typing import List, Optional

logger = logging.getLogger("fixora.services.docker.test_detection")

# Allowed predefined test commands (strict allowlist)
PREDEFINED_COMMANDS = {
    "pytest": ["python", "-m", "pytest", "-v", "--no-header", "-rA"],
    "unittest": ["python", "-m", "unittest", "discover", "-v"],
    "npm-test": ["npm", "test"],
    "junit": ["javac", "-cp", ".:*", "Test*.java"],
}


@dataclass
class TestPlan:
    """Structured test detection plan."""
    __test__ = False
    detected_language: str
    detected_framework: str
    test_files: List[str] = field(default_factory=list)
    command_identifier: str = "none"
    predefined_command: List[str] = field(default_factory=list)
    dependency_status: str = "unknown"
    status: str = "ready"  # ready, no_tests_detected, unsupported_language, missing_dependencies
    message: str = ""


class TestDetectionService:
    """Analyzes project directories to detect test frameworks safely without executing untrusted files."""

    @staticmethod
    def detect_tests(source_dir: Path) -> TestPlan:
        """
        Inspect the given source directory and determine language and test command.
        Operates in read-only mode using AST and pattern inspection.
        """
        if not source_dir.exists() or not source_dir.is_dir():
            return TestPlan(
                detected_language="unknown",
                detected_framework="none",
                status="no_tests_detected",
                message=f"Source directory does not exist: {source_dir}",
            )

        # 1. Check for Python projects
        python_plan = TestDetectionService._detect_python_tests(source_dir)
        if python_plan:
            return python_plan

        # 2. Check for Node.js / JavaScript projects
        node_plan = TestDetectionService._detect_node_tests(source_dir)
        if node_plan:
            return node_plan

        # 3. Check for Java projects
        java_plan = TestDetectionService._detect_java_tests(source_dir)
        if java_plan:
            return java_plan

        # 4. Unknown / Unsupported
        return TestPlan(
            detected_language="unknown",
            detected_framework="none",
            status="unsupported_language",
            message="No supported language or recognized test suite detected in project.",
        )

    @staticmethod
    def _detect_python_tests(source_dir: Path) -> Optional[TestPlan]:
        """Detect Python test runners (pytest or unittest)."""
        python_files = []
        test_files = []
        has_pytest_config = False

        # Check for pytest configuration files
        for config_name in ("pytest.ini", "setup.cfg", "pyproject.toml", "tox.ini"):
            cfg = source_dir / config_name
            if cfg.is_file():
                try:
                    content = cfg.read_text(encoding="utf-8", errors="ignore")
                    if "[tool.pytest" in content or "[pytest]" in content:
                        has_pytest_config = True
                        break
                except Exception:
                    pass

        # Discover test files
        for root, dirs, files in os.walk(source_dir):
            # Prune cache and virtualenv directories
            dirs[:] = [d for d in dirs if d not in {".git", ".venv", "venv", "__pycache__", ".pytest_cache", "node_modules"}]
            for f in files:
                if f.endswith(".py"):
                    rel_p = Path(root, f).relative_to(source_dir).as_posix()
                    python_files.append(rel_p)
                    # Standard pytest/unittest naming convention
                    if f.startswith("test_") or f.endswith("_test.py") or "/tests/" in f"/{rel_p}/" or "/test/" in f"/{rel_p}/":
                        test_files.append(rel_p)

        if not python_files:
            return None

        if not test_files and not has_pytest_config:
            return TestPlan(
                detected_language="python",
                detected_framework="none",
                status="no_tests_detected",
                message="Python source files found, but no test files (test_*.py or *_test.py) were detected.",
            )

        # Inspect test files for unittest vs pytest patterns
        has_unittest = False
        for tf in test_files[:5]:
            try:
                content = (source_dir / tf).read_text(encoding="utf-8", errors="ignore")
                if "import unittest" in content or "unittest.TestCase" in content:
                    has_unittest = True
                    break
            except Exception:
                pass

        # Select framework (pytest can execute both pytest and unittest suites)
        framework = "pytest"
        cmd_id = "pytest"
        cmd = list(PREDEFINED_COMMANDS["pytest"])

        return TestPlan(
            detected_language="python",
            detected_framework=framework,
            test_files=sorted(test_files),
            command_identifier=cmd_id,
            predefined_command=cmd,
            dependency_status="available",
            status="ready",
            message=f"Detected Python project with {len(test_files)} test file(s) using {framework}.",
        )

    @staticmethod
    def _detect_node_tests(source_dir: Path) -> Optional[TestPlan]:
        """Detect Node.js projects with a safe 'npm test' script."""
        pkg_json_path = source_dir / "package.json"
        if not pkg_json_path.is_file():
            # Check if there are JS/TS files
            js_files = list(source_dir.glob("**/*.js")) + list(source_dir.glob("**/*.ts"))
            if js_files:
                return TestPlan(
                    detected_language="javascript",
                    detected_framework="none",
                    status="no_tests_detected",
                    message="JavaScript/TypeScript files found, but no package.json test script detected.",
                )
            return None

        try:
            data = json.loads(pkg_json_path.read_text(encoding="utf-8"))
        except Exception as exc:
            return TestPlan(
                detected_language="javascript",
                detected_framework="none",
                status="no_tests_detected",
                message=f"Failed to parse package.json: {exc}",
            )

        scripts = data.get("scripts", {})
        test_script = scripts.get("test", "")

        # Reject default npm init placeholder: 'echo "Error: no test specified" && exit 1'
        if not test_script or 'no test specified' in test_script.lower():
            return TestPlan(
                detected_language="javascript",
                detected_framework="none",
                status="no_tests_detected",
                message="package.json found, but no test script is configured under 'scripts.test'.",
            )

        # Discover test files
        test_files = []
        for root, dirs, files in os.walk(source_dir):
            dirs[:] = [d for d in dirs if d not in {".git", "node_modules", "dist", "build"}]
            for f in files:
                if re.search(r"\.(test|spec)\.(js|ts|jsx|tsx)$", f):
                    test_files.append(Path(root, f).relative_to(source_dir).as_posix())

        return TestPlan(
            detected_language="javascript",
            detected_framework="npm-test",
            test_files=sorted(test_files),
            command_identifier="npm-test",
            predefined_command=list(PREDEFINED_COMMANDS["npm-test"]),
            dependency_status="available" if (source_dir / "node_modules").is_dir() else "missing",
            status="ready",
            message=f"Detected Node.js project with test script '{test_script[:40]}'.",
        )

    @staticmethod
    def _detect_java_tests(source_dir: Path) -> Optional[TestPlan]:
        """Detect Java projects with test source files."""
        java_files = list(source_dir.glob("**/*.java"))
        if not java_files:
            return None

        test_files = [
            f.relative_to(source_dir).as_posix()
            for f in java_files
            if f.name.endswith("Test.java") or f.name.startswith("Test")
        ]

        if not test_files:
            return TestPlan(
                detected_language="java",
                detected_framework="none",
                status="no_tests_detected",
                message="Java source files found, but no test classes (Test*.java or *Test.java) detected.",
            )

        return TestPlan(
            detected_language="java",
            detected_framework="junit",
            test_files=sorted(test_files),
            command_identifier="junit",
            predefined_command=list(PREDEFINED_COMMANDS["junit"]),
            dependency_status="unknown",
            status="ready",
            message=f"Detected Java project with {len(test_files)} test class(es).",
        )
