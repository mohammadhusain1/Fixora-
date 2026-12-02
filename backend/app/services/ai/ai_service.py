"""
AI Bug Explanation and Fix Suggestion Service.
Orchestrates AI reviews, batching, deduplication, structured validation,
and database persistence of AI fix suggestions.
"""
from datetime import datetime, timezone
import logging
from typing import List, Optional

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.config import settings
from app.database.models import AIFixSuggestion, Analysis, Bug
from app.schemas.ai_review import (
    AIFixOutputSchema,
    AIFixSuggestionResponse,
    AIReviewSummaryResponse,
)
from app.services.ai.base_provider import (
    AIProviderError,
    AIRateLimitError,
    AITimeoutError,
    BaseAIProvider,
)
from app.services.ai.factory import get_ai_provider
from app.services.ai.prompt_builder import PromptBuilder

logger = logging.getLogger("fixora.services.ai.review")


class AIService:
    """Service to coordinate AI-powered bug analysis and fix generation."""

    @staticmethod
    async def review_analysis_bugs(
        db: Session,
        analysis: Analysis,
        provider: Optional[BaseAIProvider] = None,
    ) -> AIReviewSummaryResponse:
        """
        Generate AI explanations and fix suggestions for bugs in the specified analysis:
        - Prevents duplicate suggestions for already reviewed bugs
        - Enforces AI_MAX_BUGS_PER_REVIEW batch limit
        - Validates structured AI output with Pydantic
        - Persists AIFixSuggestion records in SQLite
        """
        # Resolve AI provider
        ai_provider = provider or get_ai_provider()
        model_id = ai_provider.model_identifier

        # Fetch all bugs in the analysis
        bugs = db.query(Bug).filter(Bug.analysis_id == analysis.id).order_by(Bug.id.asc()).all()
        total_bugs = len(bugs)

        if total_bugs == 0:
            logger.info("Analysis id=%s has no bugs to review.", analysis.id)
            return AIReviewSummaryResponse(
                analysis_id=analysis.id,
                status="no_bugs",
                total_bugs=0,
                suggestions_generated=0,
                skipped_existing=0,
                failed_count=0,
                model_identifier=model_id,
                suggestions=[],
            )

        # Check existing suggestions to avoid duplicate API calls and costs
        existing_suggestions = db.query(AIFixSuggestion).filter(
            AIFixSuggestion.bug_id.in_([b.id for b in bugs])
        ).all()
        existing_bug_ids = {s.bug_id for s in existing_suggestions}

        bugs_to_process = [b for b in bugs if b.id not in existing_bug_ids]
        skipped_count = total_bugs - len(bugs_to_process)

        # Apply rate limiting & cost protection batch limit
        batch = bugs_to_process[: settings.AI_MAX_BUGS_PER_REVIEW]

        new_suggestions: List[AIFixSuggestion] = []
        failed_count = 0

        for bug in batch:
            prompt, system_instruction = PromptBuilder.build_bug_prompt(bug)

            try:
                raw_response = await ai_provider.generate_structured_fix(
                    prompt=prompt,
                    system_instruction=system_instruction,
                )

                # Validate structured response
                validated_output = AIFixOutputSchema.model_validate(raw_response)

                now = datetime.now(timezone.utc)
                suggestion = AIFixSuggestion(
                    bug_id=bug.id,
                    explanation=validated_output.explanation,
                    root_cause=validated_output.root_cause,
                    impact=validated_output.impact,
                    suggested_fix=validated_output.suggested_fix,
                    corrected_code=validated_output.corrected_code,
                    reasoning=validated_output.reasoning,
                    confidence=validated_output.confidence,
                    model_identifier=model_id,
                    status="pending_review",
                    created_at=now,
                    updated_at=now,
                )
                db.add(suggestion)
                new_suggestions.append(suggestion)

            except (AIRateLimitError, AITimeoutError):
                # Propagate rate limit and timeout errors so the route can return 429/504
                raise
            except (ValidationError, AIProviderError) as exc:
                logger.warning("AI generation failed for bug id=%s: %s", bug.id, exc)
                failed_count += 1
            except Exception as exc:
                logger.error("Unexpected error analyzing bug id=%s: %s", bug.id, exc, exc_info=True)
                failed_count += 1

        if new_suggestions:
            db.commit()
            for s in new_suggestions:
                db.refresh(s)

        status_str = "completed" if failed_count == 0 else "partial"
        logger.info(
            "AI Review completed for analysis id=%s: %d generated, %d skipped, %d failed",
            analysis.id,
            len(new_suggestions),
            skipped_count,
            failed_count,
        )

        return AIReviewSummaryResponse(
            analysis_id=analysis.id,
            status=status_str,
            total_bugs=total_bugs,
            suggestions_generated=len(new_suggestions),
            skipped_existing=skipped_count,
            failed_count=failed_count,
            model_identifier=model_id,
            suggestions=[AIFixSuggestionResponse.model_validate(s) for s in new_suggestions],
        )

    @staticmethod
    def get_analysis_suggestions(
        db: Session,
        analysis_id: int,
        bug_id: Optional[int] = None,
        status: Optional[str] = None,
    ) -> List[AIFixSuggestion]:
        """Fetch all stored AI fix suggestions for an analysis with optional filters."""
        query = (
            db.query(AIFixSuggestion)
            .join(Bug, AIFixSuggestion.bug_id == Bug.id)
            .filter(Bug.analysis_id == analysis_id)
        )
        if bug_id:
            query = query.filter(AIFixSuggestion.bug_id == bug_id)
        if status:
            cleaned_status = status.strip().lower()
            query = query.filter(AIFixSuggestion.status == cleaned_status)

        return query.order_by(AIFixSuggestion.created_at.desc()).all()

    @staticmethod
    def get_suggestion_by_id(
        db: Session,
        suggestion_id: int,
    ) -> Optional[AIFixSuggestion]:
        """Fetch a specific suggestion by primary key ID."""
        return db.query(AIFixSuggestion).filter(AIFixSuggestion.id == suggestion_id).first()
