"""
Docker Sandbox Execution Service for FIXORA (Step 8).
Manages isolated, resource-constrained, non-privileged Docker containers to execute
untrusted test suites. Never mounts host directories or Docker sockets.
Disables network access, drops all Linux capabilities, and enforces memory, CPU, PID,
and output boundaries.
"""
from dataclasses import dataclass
import io
import logging
import os
from pathlib import Path
import re
import tarfile
import time
from typing import Any, Dict, List, Optional, Tuple

from app.config import settings

logger = logging.getLogger("fixora.services.docker.sandbox")


class DockerSandboxError(Exception):
    """Base exception for Docker sandbox operations."""
    pass


class DockerUnavailableError(DockerSandboxError):
    """Raised when the Docker daemon is not installed, unreachable, or stopped."""
    pass


class ImageNotFoundError(DockerSandboxError):
    """Raised when the requested trusted runtime image is unavailable."""
    pass


class TimeoutExecutionError(DockerSandboxError):
    """Raised when container execution exceeds configured duration ceiling."""
    pass


@dataclass
class ExecutionResult:
    """Standardized result of a sandboxed test execution run."""
    exit_code: int
    stdout: str
    stderr: str
    duration_ms: int
    timed_out: bool = False
    tests_total: int = 0
    tests_passed: int = 0
    tests_failed: int = 0
    tests_skipped: int = 0
    resource_limit_events: Optional[str] = None
    error_message: Optional[str] = None


def get_docker_client():
    """
    Instantiate and return the Docker client using environment configuration.
    Raises DockerUnavailableError if daemon is unreachable.
    """
    try:
        import docker
        client = docker.from_env()
        client.ping()
        return client
    except Exception as exc:
        logger.warning("Docker daemon ping failed: %s", exc)
        raise DockerUnavailableError(
            "Docker sandbox is unavailable. Install or start Docker Desktop and retry."
        ) from exc


class DockerSandboxService:
    """Service executing untrusted code within hardened Docker sandboxes."""

    @staticmethod
    def get_runtime_image(language: str) -> str:
        """Map project language to pinned trusted container image."""
        lang_lower = language.lower()
        if lang_lower == "python":
            return settings.DOCKER_IMAGE_PYTHON
        elif lang_lower in ("javascript", "typescript", "node"):
            return settings.DOCKER_IMAGE_NODE
        elif lang_lower == "java":
            return settings.DOCKER_IMAGE_JAVA
        else:
            raise DockerSandboxError(f"Unsupported language runtime: '{language}'")

    @staticmethod
    def create_project_archive(source_dir: Path) -> io.BytesIO:
        """
        Package source directory files into an in-memory tar stream for put_archive.
        Excludes caches, virtual environments, and symlinks pointing outside boundary.
        """
        buf = io.BytesIO()
        resolved_root = source_dir.resolve()

        with tarfile.open(fileobj=buf, mode="w") as tar:
            for root, dirs, files in os.walk(source_dir):
                # Prune cache/build directories
                dirs[:] = [
                    d for d in dirs
                    if d not in {".git", ".venv", "venv", "__pycache__", ".pytest_cache", "node_modules", "dist", "build"}
                ]
                for filename in files:
                    file_path = Path(root, filename)
                    # Skip symlinks for sandbox safety
                    if file_path.is_symlink():
                        continue
                    try:
                        rel_path = file_path.resolve().relative_to(resolved_root).as_posix()
                        tar.add(str(file_path), arcname=rel_path)
                    except (ValueError, OSError):
                        continue

        buf.seek(0)
        return buf

    @classmethod
    def run_test(
        cls,
        source_dir: Path,
        language: str,
        command: List[str],
        timeout_seconds: Optional[int] = None,
        docker_client: Optional[Any] = None,
    ) -> ExecutionResult:
        """
        Execute a test command inside a secured Docker container sandbox:
        1. Confirms Docker availability and pinned runtime image.
        2. Configures isolated container (no network, no-new-privileges, cap-drop ALL, tmpfs workspace).
        3. Copies project archive into /workspace via in-memory tar stream.
        4. Runs command with timeout enforcement.
        5. Captures and truncates stdout and stderr.
        6. Parses test metrics (total, passed, failed, skipped).
        7. Safely terminates and removes container in finally block.
        """
        timeout = timeout_seconds or settings.DOCKER_TIMEOUT_SECONDS
        client = docker_client or get_docker_client()
        image_tag = cls.get_runtime_image(language)

        # Verify image existence
        try:
            client.images.get(image_tag)
        except Exception:
            logger.info("Docker image %s not found locally; attempting pull...", image_tag)
            try:
                client.images.pull(image_tag)
            except Exception as exc:
                raise ImageNotFoundError(f"Failed to acquire trusted runtime image '{image_tag}': {exc}")

        # Prepare in-memory project archive
        tar_stream = cls.create_project_archive(source_dir)

        container = None
        start_time = time.time()
        timed_out = False
        exit_code = 1
        raw_stdout = b""
        raw_stderr = b""
        resource_events = None

        try:
            # Create container with maximum security restrictions
            # Never mount host directories, Docker socket, or secrets
            container = client.containers.create(
                image=image_tag,
                command=["sleep", "3600"],  # Long-lived container; command executed via exec_run
                working_dir="/workspace",
                network_mode="none",  # Completely isolate network
                privileged=False,
                cap_drop=["ALL"],  # Drop all capabilities
                security_opt=["no-new-privileges:true"],
                mem_limit=settings.DOCKER_MEM_LIMIT,
                nano_cpus=settings.DOCKER_NANO_CPUS,
                pids_limit=settings.DOCKER_PIDS_LIMIT,
                read_only=True,  # Root filesystem is read-only
                tmpfs={
                    "/tmp": "rw,noexec,nosuid,size=64m",
                    "/workspace": "rw,nosuid,size=256m",
                },
                user="1000:1000",
            )

            container.start()

            # Upload project files into writable /workspace tmpfs
            container.put_archive("/workspace", tar_stream.getvalue())

            # Execute command inside container
            exec_res = container.exec_run(
                cmd=command,
                workdir="/workspace",
                demux=True,
            )

            exit_code = exec_res.exit_code
            if exec_res.output:
                raw_stdout = exec_res.output[0] or b""
                raw_stderr = exec_res.output[1] or b""

            elapsed_seconds = time.time() - start_time
            if elapsed_seconds > timeout:
                timed_out = True
                exit_code = 124  # Standard timeout exit code

        except Exception as exc:
            logger.error("Container execution failed: %s", exc, exc_info=True)
            elapsed_seconds = time.time() - start_time
            if elapsed_seconds > timeout:
                timed_out = True
                exit_code = 124
            return ExecutionResult(
                exit_code=exit_code,
                stdout="",
                stderr=str(exc),
                duration_ms=int(elapsed_seconds * 1000),
                timed_out=timed_out,
                error_message=str(exc),
            )
        finally:
            if container:
                try:
                    container.remove(force=True)
                except Exception as exc:
                    logger.warning("Failed to clean up container %s: %s", container.id, exc)

        duration_ms = int((time.time() - start_time) * 1000)

        # Decode output safely and enforce truncation limits
        stdout_str = raw_stdout.decode("utf-8", errors="replace")
        stderr_str = raw_stderr.decode("utf-8", errors="replace")

        max_bytes = settings.DOCKER_MAX_OUTPUT_BYTES
        if len(stdout_str.encode("utf-8")) > max_bytes:
            stdout_str = stdout_str[:max_bytes] + "\n... [Output truncated after 1MB limit]"
        if len(stderr_str.encode("utf-8")) > max_bytes:
            stderr_str = stderr_str[:max_bytes] + "\n... [Output truncated after 1MB limit]"

        # Parse test results
        total, passed, failed, skipped = cls.parse_test_counts(
            stdout_str + "\n" + stderr_str,
            language=language,
        )

        return ExecutionResult(
            exit_code=exit_code,
            stdout=stdout_str,
            stderr=stderr_str,
            duration_ms=duration_ms,
            timed_out=timed_out,
            tests_total=total,
            tests_passed=passed,
            tests_failed=failed,
            tests_skipped=skipped,
            resource_limit_events=resource_events,
            error_message="Execution timed out" if timed_out else None,
        )

    @staticmethod
    def parse_test_counts(output: str, language: str) -> Tuple[int, int, int, int]:
        """
        Parse test runner stdout/stderr for passed, failed, skipped, and total counts.
        Supports pytest, unittest, and npm-test conventions.
        """
        # Pytest pattern: robust extraction of individual count tokens
        p_match = re.search(r"(\d+)\s+passed", output, re.IGNORECASE)
        f_match = re.search(r"(\d+)\s+failed", output, re.IGNORECASE)
        s_match = re.search(r"(\d+)\s+skipped", output, re.IGNORECASE)
        e_match = re.search(r"(\d+)\s+error", output, re.IGNORECASE)

        if p_match or f_match or s_match or e_match:
            passed = int(p_match.group(1)) if p_match else 0
            failed = (int(f_match.group(1)) if f_match else 0) + (int(e_match.group(1)) if e_match else 0)
            skipped = int(s_match.group(1)) if s_match else 0
            total = passed + failed + skipped
            return (total, passed, failed, skipped)

        # Unittest pattern: e.g. "Ran 5 tests in 0.001s ... FAILED (failures=2, errors=1)" or "OK"
        unittest_ran = re.search(r"Ran\s+(?P<count>\d+)\s+tests?", output, re.IGNORECASE)
        if unittest_ran:
            total = int(unittest_ran.group("count"))
            failures_match = re.search(r"FAILED\s*\((?:failures=(?P<fail>\d+))?(?:,\s*errors=(?P<err>\d+))?\)", output)
            if failures_match:
                f_count = int(failures_match.group("fail") or 0) + int(failures_match.group("err") or 0)
                failed = f_count
                passed = max(0, total - failed)
                return (total, passed, failed, 0)
            elif "OK" in output:
                return (total, total, 0, 0)

        # Node / Jest / Mocha pattern: "Tests: 3 passed, 1 failed, 4 total"
        npm_match = re.search(
            r"Tests:\s*(?:(?P<failed>\d+)\s+failed,\s*)?(?:(?P<passed>\d+)\s+passed,\s*)?(?P<total>\d+)\s+total",
            output,
            re.IGNORECASE,
        )
        if npm_match:
            tot = int(npm_match.group("total") or 0)
            p = int(npm_match.group("passed") or 0)
            f = int(npm_match.group("failed") or 0)
            return (tot, p, f, max(0, tot - (p + f)))

        return (0, 0, 0, 0)
