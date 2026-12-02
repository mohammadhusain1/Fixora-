"""
SQLAlchemy ORM Models for FIXORA API.
Defines User, Project, Upload, Analysis, and Bug entities for persistent user management,
authentication, project management, archive uploads, and static code analysis.
"""
from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship
from app.database.connection import Base


class User(Base):
    """
    User account model.
    Stores identity, hashed credentials, activation status, and audit timestamps.
    Owns multiple projects (one-to-many relationship).
    """
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    full_name = Column(String(255), nullable=False)
    email = Column(String(255), unique=True, index=True, nullable=False)
    password_hash = Column(String(255), nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )
    updated_at = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    # One-to-many relationship: One user owns multiple projects
    projects = relationship(
        "Project",
        back_populates="owner",
        cascade="all, delete-orphan",
        order_by="desc(Project.created_at)"
    )

    def __repr__(self) -> str:
        return f"<User(id={self.id}, email='{self.email}', full_name='{self.full_name}', is_active={self.is_active})>"


class Project(Base):
    """
    Project model.
    Stores workspace details, programming language, status, and owner reference.
    Belongs to a single User and owns multiple Upload and Analysis records.
    """
    __tablename__ = "projects"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    name = Column(String(255), nullable=False, index=True)
    description = Column(Text, nullable=True)
    programming_language = Column(String(100), default="Python", nullable=False)
    status = Column(String(50), default="active", nullable=False)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    created_at = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )
    updated_at = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    # Many-to-one relationship: Each project belongs to a user
    owner = relationship("User", back_populates="projects")

    # One-to-many relationship: One project has multiple upload versions
    uploads = relationship(
        "Upload",
        back_populates="project",
        cascade="all, delete-orphan",
        order_by="desc(Upload.uploaded_at)"
    )

    # One-to-many relationship: One project has multiple analysis runs
    analyses = relationship(
        "Analysis",
        back_populates="project",
        cascade="all, delete-orphan",
        order_by="desc(Analysis.started_at)"
    )

    # One-to-many relationship: One project has multiple applied fix history records
    applied_fixes = relationship(
        "AppliedFix",
        back_populates="project",
        cascade="all, delete-orphan",
        order_by="desc(AppliedFix.applied_at)"
    )

    # One-to-many relationship: One project has multiple test execution runs (Step 8)
    test_executions = relationship(
        "TestExecution",
        back_populates="project",
        cascade="all, delete-orphan",
        order_by="desc(TestExecution.started_at)"
    )

    def __repr__(self) -> str:
        return f"<Project(id={self.id}, name='{self.name}', status='{self.status}', user_id={self.user_id})>"


class Upload(Base):
    """
    Upload model.
    Stores metadata for uploaded project archive files, storage paths,
    file sizes, extraction status, and upload timestamps.
    Belongs to a Project.
    """
    __tablename__ = "uploads"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    original_filename = Column(String(255), nullable=False)
    stored_filename = Column(String(255), nullable=False)
    file_size = Column(Integer, nullable=False)
    upload_status = Column(String(50), default="uploaded", nullable=False)
    extracted_path = Column(String(500), nullable=True)
    uploaded_at = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    # Many-to-one relationship: Each upload belongs to a project
    project = relationship("Project", back_populates="uploads")

    # One-to-many relationship: An upload can be analyzed multiple times
    analyses = relationship(
        "Analysis",
        back_populates="upload",
        cascade="all, delete-orphan",
        order_by="desc(Analysis.started_at)"
    )

    def __repr__(self) -> str:
        return f"<Upload(id={self.id}, project_id={self.project_id}, filename='{self.original_filename}', status='{self.upload_status}')>"


class Analysis(Base):
    """
    Analysis model.
    Stores summary results of static code analysis runs (AST, Ruff, Bandit).
    """
    __tablename__ = "analyses"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    upload_id = Column(Integer, ForeignKey("uploads.id", ondelete="CASCADE"), nullable=False, index=True)
    status = Column(String(50), default="pending", nullable=False)  # pending, in_progress, completed, failed
    total_files = Column(Integer, default=0, nullable=False)
    total_issues = Column(Integer, default=0, nullable=False)
    critical_count = Column(Integer, default=0, nullable=False)
    high_count = Column(Integer, default=0, nullable=False)
    medium_count = Column(Integer, default=0, nullable=False)
    low_count = Column(Integer, default=0, nullable=False)
    started_at = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )
    completed_at = Column(DateTime(timezone=True), nullable=True)

    # Relationships
    project = relationship("Project", back_populates="analyses")
    upload = relationship("Upload", back_populates="analyses")
    bugs = relationship(
        "Bug",
        back_populates="analysis",
        cascade="all, delete-orphan",
        order_by="Bug.id"
    )

    def __repr__(self) -> str:
        return f"<Analysis(id={self.id}, project_id={self.project_id}, status='{self.status}', issues={self.total_issues})>"


class Bug(Base):
    """
    Bug model.
    Stores individual code defects, quality issues, or vulnerabilities found during analysis.
    """
    __tablename__ = "bugs"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    analysis_id = Column(Integer, ForeignKey("analyses.id", ondelete="CASCADE"), nullable=False, index=True)
    file_path = Column(String(500), nullable=False)  # Relative file path inside the project
    line_number = Column(Integer, nullable=True)
    column_number = Column(Integer, nullable=True)
    issue_type = Column(String(100), nullable=False)  # syntax_error, undefined_name, security_issue, style_violation, etc.
    severity = Column(String(50), nullable=False)     # Critical, High, Medium, Low
    title = Column(String(255), nullable=False)
    description = Column(Text, nullable=False)
    tool_name = Column(String(50), nullable=False)    # ast, ruff, bandit
    code_snippet = Column(Text, nullable=True)
    created_at = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    # Many-to-one relationship: Each bug belongs to an analysis
    analysis = relationship("Analysis", back_populates="bugs")

    # One-to-many relationship: A bug can have AI fix suggestions
    ai_suggestions = relationship(
        "AIFixSuggestion",
        back_populates="bug",
        cascade="all, delete-orphan",
        order_by="desc(AIFixSuggestion.created_at)"
    )

    def __repr__(self) -> str:
        return f"<Bug(id={self.id}, tool='{self.tool_name}', severity='{self.severity}', file='{self.file_path}:{self.line_number}')>"


class AIFixSuggestion(Base):
    """
    AI Fix Suggestion model.
    Stores AI-generated explanations, root-cause analyses, impact assessments,
    and suggested code fixes for detected bugs.
    """
    __tablename__ = "ai_fix_suggestions"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    bug_id = Column(Integer, ForeignKey("bugs.id", ondelete="CASCADE"), nullable=False, index=True)
    explanation = Column(Text, nullable=False)
    root_cause = Column(Text, nullable=False)
    impact = Column(Text, nullable=False)
    suggested_fix = Column(Text, nullable=False)
    corrected_code = Column(Text, nullable=True)
    reasoning = Column(Text, nullable=False)
    confidence = Column(String(50), nullable=False)  # low, medium, high
    model_identifier = Column(String(100), nullable=False)  # e.g. gemini/gemini-1.5-flash
    status = Column(String(50), default="pending_review", nullable=False)  # pending_review, approved, rejected, applied, apply_failed
    reviewed_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)
    rejection_reason = Column(Text, nullable=True)
    applied_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )
    updated_at = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    # Relationships
    bug = relationship("Bug", back_populates="ai_suggestions")
    applied_fixes = relationship(
        "AppliedFix",
        back_populates="suggestion",
        cascade="all, delete-orphan",
        order_by="desc(AppliedFix.applied_at)"
    )

    @property
    def original_code(self) -> Optional[str]:
        """Convenience property resolving original code snippet from associated bug."""
        return self.bug.code_snippet if self.bug else None

    def __repr__(self) -> str:
        return f"<AIFixSuggestion(id={self.id}, bug_id={self.bug_id}, confidence='{self.confidence}', status='{self.status}')>"


class AppliedFix(Base):
    """
    Applied Fix Audit & History Model.
    Tracks each fix application attempt, target file, content hashes,
    lifecycle status, reviewer/actor, and error messages.
    Maintains full auditability and change history for applied patches.
    """
    __tablename__ = "applied_fixes"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    suggestion_id = Column(Integer, ForeignKey("ai_fix_suggestions.id", ondelete="CASCADE"), nullable=False, index=True)
    target_file = Column(String(500), nullable=False)  # Relative file path inside workspace
    original_content_hash = Column(String(64), nullable=False)  # SHA-256
    patched_content_hash = Column(String(64), nullable=True)    # SHA-256
    status = Column(String(50), nullable=False)  # applied, failed
    applied_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    applied_at = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )
    error_message = Column(Text, nullable=True)

    # Relationships
    project = relationship("Project", back_populates="applied_fixes")
    suggestion = relationship("AIFixSuggestion", back_populates="applied_fixes")
    user = relationship("User")

    def __repr__(self) -> str:
        return (
            f"<AppliedFix(id={self.id}, project_id={self.project_id}, "
            f"suggestion_id={self.suggestion_id}, file='{self.target_file}', status='{self.status}')>"
        )


class TestExecution(Base):
    """
    Test Execution Model (Step 8: Docker Sandbox Testing Engine).
    Stores results of isolated containerized test runs on baseline or patched working copies.
    Tracks test counts, stdout/stderr, durations, exit codes, and comparison outcomes.
    """
    __tablename__ = "test_executions"
    __test__ = False

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    execution_id = Column(String(36), unique=True, index=True, nullable=False)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    associated_suggestion_id = Column(Integer, ForeignKey("ai_fix_suggestions.id", ondelete="SET NULL"), nullable=True, index=True)
    baseline_execution_id = Column(String(36), nullable=True)  # References baseline execution_id for comparison
    execution_type = Column(String(50), nullable=False)  # baseline, patched, verification
    detected_language = Column(String(50), nullable=False)  # python, javascript, java, unknown
    test_framework = Column(String(50), nullable=False)  # pytest, unittest, npm-test, junit, unknown
    test_command_identifier = Column(String(100), nullable=False)  # pytest, unittest, npm test
    execution_status = Column(String(50), default="queued", nullable=False)  # queued, running, completed, failed, timed_out, blocked
    test_result = Column(String(50), default="INCONCLUSIVE", nullable=False)  # PASS, FAIL, IMPROVED, REGRESSED, UNCHANGED, INCONCLUSIVE, BLOCKED
    tests_total = Column(Integer, default=0, nullable=False)
    tests_passed = Column(Integer, default=0, nullable=False)
    tests_failed = Column(Integer, default=0, nullable=False)
    tests_skipped = Column(Integer, default=0, nullable=False)
    exit_code = Column(Integer, nullable=True)
    stdout = Column(Text, nullable=True)
    stderr = Column(Text, nullable=True)
    duration_ms = Column(Integer, default=0, nullable=False)
    timed_out = Column(Boolean, default=False, nullable=False)
    resource_limit_events = Column(String(255), nullable=True)
    comparison_summary = Column(Text, nullable=True)
    error_message = Column(Text, nullable=True)
    started_at = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )
    completed_at = Column(DateTime(timezone=True), nullable=True)

    # Relationships
    project = relationship("Project", back_populates="test_executions")
    user = relationship("User")
    suggestion = relationship("AIFixSuggestion")

    def __repr__(self) -> str:
        return (
            f"<TestExecution(id={self.id}, exec_id='{self.execution_id}', "
            f"type='{self.execution_type}', result='{self.test_result}')>"
        )
