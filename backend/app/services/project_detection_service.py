"""
Project Type and Programming Language Detection Service for FIXORA.
Detects project technology stack based on standard manifest files:
- Python: requirements.txt, pyproject.toml, setup.py
- JavaScript: package.json
- Java: pom.xml, build.gradle, build.gradle.kts

Operates purely via static filesystem inspection without executing any user code.
"""
import logging
from pathlib import Path
from typing import Optional, Set

logger = logging.getLogger("fixora.services.detection")

PYTHON_MARKERS: Set[str] = {
    "requirements.txt",
    "pyproject.toml",
    "setup.py",
    "Pipfile",
}

JAVASCRIPT_MARKERS: Set[str] = {
    "package.json",
}

JAVA_MARKERS: Set[str] = {
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
}


class ProjectDetectionService:
    """Service to detect project type and primary programming language."""

    @staticmethod
    def detect_language(project_root: Path) -> Optional[str]:
        """
        Scan extracted project directory for project manifest files to determine
        the primary programming language.
        Inspects project root and immediate subdirectories.
        Does not execute or interpret any file contents.
        """
        if not project_root.exists() or not project_root.is_dir():
            return None

        # Collect file names at root level and 1 level deep (in case archive wrapped in a folder)
        manifest_names = set()
        for item in project_root.iterdir():
            if item.is_file():
                manifest_names.add(item.name.lower())
            elif item.is_dir():
                for sub_item in item.iterdir():
                    if sub_item.is_file():
                        manifest_names.add(sub_item.name.lower())

        # Check Python
        for marker in PYTHON_MARKERS:
            if marker.lower() in manifest_names:
                logger.info("Detected Python project based on manifest: %s", marker)
                return "Python"

        # Check JavaScript / TypeScript
        for marker in JAVASCRIPT_MARKERS:
            if marker.lower() in manifest_names:
                logger.info("Detected JavaScript project based on manifest: %s", marker)
                return "JavaScript"

        # Check Java
        for marker in JAVA_MARKERS:
            if marker.lower() in manifest_names:
                logger.info("Detected Java project based on manifest: %s", marker)
                return "Java"

        logger.info("No recognized project manifest found in %s", project_root)
        return None
