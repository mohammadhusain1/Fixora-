"""
Python File Discovery Service for Static Code Analysis.
Discovers valid Python source files within the extraction directory while ignoring:
- Virtual environments (.venv, venv, env)
- Caches (__pycache__, .pytest_cache, .mypy_cache, .ruff_cache)
- Version control and package directories (.git, node_modules)
- Build artifacts (build, dist, *.egg-info)
- Non-Python and binary files
Enforces strict directory boundary verification.
"""
import logging
import os
from pathlib import Path
from typing import List, Tuple

logger = logging.getLogger("fixora.services.analysis.discovery")

IGNORE_DIRS = {
    ".venv",
    "venv",
    "env",
    ".env",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".git",
    "node_modules",
    "build",
    "dist",
    ".tox",
    ".eggs",
}


def discover_python_files(extracted_root: Path) -> List[Tuple[str, Path]]:
    """
    Traverse the extracted project root to find all eligible Python source files.
    Returns a list of tuples: (relative_path_posix, absolute_path).
    Never executes or imports any files.
    """
    resolved_root = extracted_root.resolve()
    if not resolved_root.exists() or not resolved_root.is_dir():
        logger.warning("Extracted root does not exist: %s", resolved_root)
        return []

    discovered: List[Tuple[str, Path]] = []

    for root, dirs, files in os.walk(resolved_root):
        # Prune ignored directory trees in-place
        dirs[:] = [d for d in dirs if d not in IGNORE_DIRS and not d.endswith(".egg-info")]

        for filename in files:
            if not filename.endswith(".py"):
                continue

            abs_file_path = (Path(root) / filename).resolve()

            # Security: Ensure file is strictly inside the extracted root directory
            try:
                rel_path = abs_file_path.relative_to(resolved_root).as_posix()
            except ValueError:
                logger.warning("File %s escapes extraction root %s; skipped.", abs_file_path, resolved_root)
                continue

            # Verify it's a regular file and not a symlink
            if abs_file_path.is_symlink() or not abs_file_path.is_file():
                continue

            discovered.append((rel_path, abs_file_path))

    # Sort for deterministic analysis order
    discovered.sort(key=lambda item: item[0])
    logger.info("Discovered %d Python files in %s", len(discovered), resolved_root)
    return discovered
