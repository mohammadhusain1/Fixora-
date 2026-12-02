"""
AI Provider Factory.
Instantiates the configured LLM provider (Gemini, OpenAI) based on application settings.
"""
from typing import Optional
from app.config import settings
from app.services.ai.base_provider import AIProviderError, BaseAIProvider
from app.services.ai.gemini_provider import GeminiProvider
from app.services.ai.openai_provider import OpenAIProvider


def get_ai_provider() -> BaseAIProvider:
    """
    Instantiate and return the configured AI provider.
    Raises AIProviderError if AI_API_KEY is not configured.
    """
    api_key = (settings.AI_API_KEY or "").strip()
    if not api_key:
        raise AIProviderError("AI service is not configured. AI_API_KEY is missing or empty.")

    provider_name = (settings.AI_PROVIDER or "gemini").strip().lower()

    if provider_name == "openai":
        return OpenAIProvider(
            api_key=api_key,
            model=settings.AI_MODEL,
            base_url=settings.AI_BASE_URL,
        )

    # Default to Gemini
    return GeminiProvider(
        api_key=api_key,
        model=settings.AI_MODEL,
    )
