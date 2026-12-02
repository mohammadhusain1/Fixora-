"""
Baseline vs Patched Test Result Comparison Service for FIXORA (Step 8).
Compares baseline test execution metrics against patched working-copy test execution metrics
to determine whether an applied AI fix improved, regressed, or broke the codebase.
"""
from dataclasses import dataclass
from typing import Any, Dict

from app.database.models import TestExecution


@dataclass
class ComparisonOutcome:
    """Structured result of baseline vs patched test comparison."""
    result: str  # PASS, FAIL, IMPROVED, REGRESSED, UNCHANGED, INCONCLUSIVE, BLOCKED
    summary: str
    metrics: Dict[str, Any]


class ComparisonService:
    """Evaluates comparative delta between baseline and patched sandbox runs."""

    @staticmethod
    def compare(
        baseline: TestExecution,
        patched: TestExecution,
    ) -> ComparisonOutcome:
        """
        Compare baseline and patched test execution records:
        - IMPROVED: Previously failing tests now pass, or failures decreased without new failures.
        - REGRESSED: Failures increased, or previously passing tests now fail.
        - UNCHANGED: Both have identical test pass/fail counts.
        - PASS: All tests passed cleanly in patched version (and baseline had 0 failures).
        - FAIL: Patched version failed tests with no baseline improvement.
        - INCONCLUSIVE: Either run encountered timeout, crashes, or 0 tests were discovered.
        - BLOCKED: Execution was blocked by missing dependencies or environment errors.
        """
        metrics = {
            "baseline_total": baseline.tests_total,
            "baseline_passed": baseline.tests_passed,
            "baseline_failed": baseline.tests_failed,
            "patched_total": patched.tests_total,
            "patched_passed": patched.tests_passed,
            "patched_failed": patched.tests_failed,
            "passed_delta": patched.tests_passed - baseline.tests_passed,
            "failed_delta": patched.tests_failed - baseline.tests_failed,
        }

        # 1. Check for blocked or abnormal execution states
        if baseline.execution_status == "blocked" or patched.execution_status == "blocked":
            return ComparisonOutcome(
                result="BLOCKED",
                summary="Execution was blocked by missing dependencies or runtime constraints.",
                metrics=metrics,
            )

        if baseline.timed_out or patched.timed_out:
            if patched.timed_out and not baseline.timed_out:
                return ComparisonOutcome(
                    result="REGRESSED",
                    summary="Patched code introduced an execution timeout or infinite loop.",
                    metrics=metrics,
                )
            return ComparisonOutcome(
                result="INCONCLUSIVE",
                summary="Execution timed out, preventing deterministic comparison.",
                metrics=metrics,
            )

        if baseline.execution_status != "completed" or patched.execution_status != "completed":
            return ComparisonOutcome(
                result="INCONCLUSIVE",
                summary="One or more runs failed to complete normally.",
                metrics=metrics,
            )

        if baseline.tests_total == 0 and patched.tests_total == 0:
            return ComparisonOutcome(
                result="INCONCLUSIVE",
                summary="No test cases were discovered in either baseline or patched workspace.",
                metrics=metrics,
            )

        # 2. Check for Regression
        # If patched failures increased, or passed tests decreased
        if patched.tests_failed > baseline.tests_failed or patched.tests_passed < baseline.tests_passed:
            return ComparisonOutcome(
                result="REGRESSED",
                summary=(
                    f"Test failures increased from {baseline.tests_failed} to {patched.tests_failed} "
                    f"(passed: {baseline.tests_passed} -> {patched.tests_passed})."
                ),
                metrics=metrics,
            )

        # 3. Check for Improvement
        # Fewer failures and/or more passing tests
        if patched.tests_failed < baseline.tests_failed or patched.tests_passed > baseline.tests_passed:
            resolved_count = baseline.tests_failed - patched.tests_failed
            if patched.tests_failed == 0:
                summary = (
                    f"All {baseline.tests_failed} previously failing test(s) now pass. "
                    f"All {patched.tests_passed} tests passed successfully without regressions."
                )
            else:
                summary = (
                    f"Improved: {resolved_count} failing test(s) resolved. "
                    f"Remaining failures: {patched.tests_failed} (previously {baseline.tests_failed})."
                )
            return ComparisonOutcome(
                result="IMPROVED",
                summary=summary,
                metrics=metrics,
            )

        # 4. Check for Identical Results (Unchanged)
        if (
            patched.tests_passed == baseline.tests_passed
            and patched.tests_failed == baseline.tests_failed
        ):
            if patched.tests_failed == 0 and patched.tests_passed > 0:
                return ComparisonOutcome(
                    result="PASS",
                    summary=f"All {patched.tests_passed} tests passed in both baseline and patched workspaces.",
                    metrics=metrics,
                )
            elif patched.tests_failed > 0:
                return ComparisonOutcome(
                    result="UNCHANGED",
                    summary=f"Test results unchanged: {patched.tests_failed} failing test(s) remain unresolved.",
                    metrics=metrics,
                )
            else:
                return ComparisonOutcome(
                    result="UNCHANGED",
                    summary="Test counts remained unchanged.",
                    metrics=metrics,
                )

        # 5. Fallback
        if patched.tests_failed == 0:
            return ComparisonOutcome(
                result="PASS",
                summary="All tests in patched workspace passed.",
                metrics=metrics,
            )
        else:
            return ComparisonOutcome(
                result="FAIL",
                summary=f"Patched tests failed with {patched.tests_failed} failure(s).",
                metrics=metrics,
            )
