"""
OpenAI-Compatible AI Provider Implementation.
Communicates with OpenAI or OpenAI-compatible REST endpoints using httpx with json_object mode.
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

logger = logging.getLogger("fixora.services.ai.openai")


class OpenAIProvider(BaseAIProvider):
    """OpenAI / OpenAI-compatible API provider."""

    def __init__(self, api_key: str, model: str = "gpt-4o-mini", base_url: str = None):
        self.api_key = api_key
        self.model = model
        self.base_url = base_url or "https://api.openai.com/v1"

    @property
    def model_identifier(self) -> str:
        return f"openai/{self.model}"

    async def generate_structured_fix(
        self,
        prompt: str,
        system_instruction: str,
    ) -> Dict[str, Any]:
        """Send chat completion request with JSON format enforced."""
        url = f"{self.base_url.rstrip('/')}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_instruction},
                {"role": "user", "content": prompt},
            ],
            "response_format": {"type": "json_object"},
            "temperature": 0.2,
            "max_tokens": settings.AI_MAX_TOKENS,
        }

        try:
            async with httpx.AsyncClient(timeout=settings.AI_TIMEOUT_SECONDS) as client:
                res = await client.post(url, headers=headers, json=payload)

            if res.status_code == 429:
                raise AIRateLimitError("OpenAI API rate limit exceeded. Please retry shortly.")
            if res.status_code in (401, 403):
                raise AIProviderError("OpenAI API authentication failed. Verify AI_API_KEY.")
            if res.status_code != 200:
                raise AIProviderError(f"OpenAI API returned error {res.status_code}: {res.text}")

            data = res.json()
            content = data.get("choices", [{}])[0].get("message", {}).get("content", "")
            if not content:
                raise AIProviderError("OpenAI API returned empty response content")

            parsed = json.loads(content.strip())
            return parsed

        except httpx.TimeoutException:
            raise AITimeoutError(f"OpenAI API request timed out after {settings.AI_TIMEOUT_SECONDS}s")
        except json.JSONDecodeError as exc:
            raise AIProviderError(f"OpenAI API returned malformed JSON: {str(exc)}")
        except (AIRateLimitError, AITimeoutError, AIProviderError):
            raise
        except Exception as exc:
            raise AIProviderError(f"Failed to communicate with OpenAI API: {str(exc)}")
