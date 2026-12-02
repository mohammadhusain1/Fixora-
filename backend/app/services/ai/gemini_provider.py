"""
Google Gemini AI Provider Implementation.
Communicates with the Google Gemini REST API using httpx with JSON-mode structured output.
"""
import json
import logging
from typing import Any, Dict
import httpx

from app.config import settings
from app.services.ai.base_provider import (
    AIProviderError,
    AIRateLimitError,
    AITimeoutError,
    BaseAIProvider,
)

logger = logging.getLogger("fixora.services.ai.gemini")


class GeminiProvider(BaseAIProvider):
    """Google Gemini LLM provider implementation."""

    def __init__(self, api_key: str, model: str = "gemini-1.5-flash"):
        self.api_key = api_key
        self.model = model

    @property
    def model_identifier(self) -> str:
        return f"gemini/{self.model}"

    async def generate_structured_fix(
        self,
        prompt: str,
        system_instruction: str,
    ) -> Dict[str, Any]:
        """Execute structured JSON generation request to Gemini API."""
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
            f"?key={self.api_key}"
        )

        payload = {
            "contents": [
                {
                    "role": "user",
                    "parts": [{"text": prompt}],
                }
            ],
            "systemInstruction": {
                "parts": [{"text": system_instruction}],
            },
            "generationConfig": {
                "temperature": 0.2,
                "maxOutputTokens": settings.AI_MAX_TOKENS,
                "responseMimeType": "application/json",
            },
        }

        try:
            async with httpx.AsyncClient(timeout=settings.AI_TIMEOUT_SECONDS) as client:
                res = await client.post(url, json=payload)

            if res.status_code == 429:
                raise AIRateLimitError("Gemini API rate limit exceeded. Please retry shortly.")
            if res.status_code == 401 or res.status_code == 403:
                raise AIProviderError("Gemini API authentication failed. Please verify AI_API_KEY.")
            if res.status_code != 200:
                raise AIProviderError(f"Gemini API returned error {res.status_code}: {res.text}")

            data = res.json()
            candidates = data.get("candidates", [])
            if not candidates:
                raise AIProviderError("Gemini API returned empty candidates list")

            text_content = candidates[0].get("content", {}).get("parts", [{}])[0].get("text", "")
            if not text_content:
                raise AIProviderError("Gemini API returned empty text response")

            parsed = json.loads(text_content.strip())
            return parsed

        except httpx.TimeoutException:
            raise AITimeoutError(f"Gemini API request timed out after {settings.AI_TIMEOUT_SECONDS}s")
        except json.JSONDecodeError as exc:
            raise AIProviderError(f"Gemini API returned malformed JSON: {str(exc)}")
        except (AIRateLimitError, AITimeoutError, AIProviderError):
            raise
        except Exception as exc:
            raise AIProviderError(f"Failed to communicate with Gemini API: {str(exc)}")
