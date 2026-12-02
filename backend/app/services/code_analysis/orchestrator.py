"""
Analysis Orchestrator Service.
Coordinates:
- Python file discovery
- AST syntax & structure analysis
- Ruff code quality analysis
- Bandit security analysis
- Severity metrics calculation
- Database persistence of Analysis and Bug records
"""
from datetime import datetime, timezone
import logging
from pathlib import Path
from typing import List, Optional

from sqlalchemy.orm import Session

from app.database.models import Analysis, Bug
from app.services.code_analysis.ast_analyzer import analyze_with_ast
from app.services.code_analysis.bandit_analyzer import analyze_with_bandit
from app.services.code_analysis.file_discovery import discover_python_files
from app.services.code_analysis.ruff_analyzer import analyze_with_ruff

logger = logging.getLogger("fixora.services.analysis.orchestrator")


class AnalysisService:
    """Service to orchestrate and execute multi-tool static analysis."""

    @staticmethod
    def run_analysis(
        db: Session,
        project_id: int,
        upload_id: int,
        extracted_root: Path,
    ) -> Analysis:
        """
        Execute static analysis across AST, Ruff, and Bandit:
        - Creates Analysis record in SQLite
        - Discovers Python files inside extraction boundary
        - Executes analyzers without executing code
        - Aggregates and records bugs
        - Calculates severity metrics and completes run
        """
        now = datetime.now(timezone.utc)
        analysis = Analysis(
            project_id=project_id,
            upload_id=upload_id,
            status="in_progress",
            total_files=0,
            total_issues=0,
            critical_count=0,
            high_count=0,
            medium_count=0,
            low_count=0,
            started_at=now,
            completed_at=None,
        )
        db.add(analysis)
        db.commit()
        db.refresh(analysis)

        try:
            # 1. Discover Python source files
            discovered_files = discover_python_files(extracted_root)
            total_files = len(discovered_files)

            if total_files == 0:
                logger.info("No Python source files discovered in %s", extracted_root)
                analysis.status = "completed"
                analysis.total_files = 0
                analysis.total_issues = 0
                analysis.completed_at = datetime.now(timezone.utc)
                db.commit()
                db.refresh(analysis)
                return analysis

            # 2. Run AST Analysis
            ast_issues = analyze_with_ast(discovered_files)

            # 3. Run Ruff Analysis
            ruff_issues = analyze_with_ruff(extracted_root)

            # 4. Run Bandit Security Analysis
            bandit_issues = analyze_with_bandit(extracted_root)

            # 5. Aggregate all issues
            all_raw_issues = ast_issues + ruff_issues + bandit_issues

            bugs: List[Bug] = []
            for item in all_raw_issues:
                bug = Bug(
                    analysis_id=analysis.id,
                    file_path=item["file_path"],
                    line_number=item.get("line_number"),
                    column_number=item.get("column_number"),
                    issue_type=item["issue_type"],
                    severity=item["severity"],
                    title=item["title"],
                    description=item["description"],
                    tool_name=item["tool_name"],
                    code_snippet=item.get("code_snippet"),
                    created_at=datetime.now(timezone.utc),
                )
                bugs.append(bug)

            # 6. Calculate severity metrics
            critical_count = sum(1 for b in bugs if b.severity == "Critical")
            high_count = sum(1 for b in bugs if b.severity == "High")
            medium_count = sum(1 for b in bugs if b.severity == "Medium")
            low_count = sum(1 for b in bugs if b.severity == "Low")

            # 7. Update Analysis summary
            analysis.total_files = total_files
            analysis.total_issues = len(bugs)
            analysis.critical_count = critical_count
            analysis.high_count = high_count
            analysis.medium_count = medium_count
            analysis.low_count = low_count
            analysis.status = "completed"
            analysis.completed_at = datetime.now(timezone.utc)

            # Bulk save bugs
            db.add_all(bugs)
            db.commit()
            db.refresh(analysis)
            logger.info(
                "Analysis id=%s completed: %d files, %d issues (Critical: %d, High: %d, Med: %d, Low: %d)",
                analysis.id,
                total_files,
                len(bugs),
                critical_count,
                high_count,
                medium_count,
                low_count,
            )
            return analysis

        except Exception as exc:
            db.rollback()
            logger.error("Analysis id=%s failed: %s", analysis.id, exc, exc_info=True)
            analysis.status = "failed"
            analysis.completed_at = datetime.now(timezone.utc)
            db.commit()
            db.refresh(analysis)
            raise

    @staticmethod
    def get_analysis_by_id(db: Session, analysis_id: int) -> Optional[Analysis]:
        """Fetch an analysis record by ID."""
        return db.query(Analysis).filter(Analysis.id == analysis_id).first()

    @staticmethod
    def get_bugs(
        db: Session,
        analysis_id: int,
        severity: Optional[str] = None,
        tool_name: Optional[str] = None,
    ) -> List[Bug]:
        """
        Retrieve bugs for an analysis run with optional filtering by severity and tool.
        """
        query = db.query(Bug).filter(Bug.analysis_id == analysis_id)
        if severity:
            cleaned_sev = severity.strip().capitalize()
            query = query.filter(Bug.severity == cleaned_sev)
        if tool_name:
            cleaned_tool = tool_name.strip().lower()
            query = query.filter(Bug.tool_name == cleaned_tool)
        return query.order_by(Bug.id.asc()).all()
