"""
Base AI Provider Interface and Exceptions.
Abstracts LLM provider implementations (Gemini, OpenAI, etc.) to allow
seamless configuration and mock injection during testing.
"""
from abc import ABC, abstractmethod
from typing import Any, Dict


class AIProviderError(Exception):
    """Base exception for AI provider communication or payload errors."""
    pass


class AIRateLimitError(AIProviderError):
    """Raised when an AI provider responds with HTTP 429 (rate limit)."""
    pass


class AITimeoutError(AIProviderError):
    """Raised when an AI provider request exceeds timeout."""
    pass


class BaseAIProvider(ABC):
    """Abstract interface defining the contract for LLM fix suggestion providers."""

    @abstractmethod
    async def generate_structured_fix(
        self,
        prompt: str,
        system_instruction: str,
    ) -> Dict[str, Any]:
        """
        Send a prompt to the LLM and return a parsed structured JSON dictionary.
        Must raise AIProviderError on failure.
        """
        pass

    @property
    @abstractmethod
    def model_identifier(self) -> str:
        """Return the provider and model descriptor string (e.g. 'gemini/gemini-1.5-flash')."""
        pass
