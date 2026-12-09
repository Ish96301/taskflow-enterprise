"""Configurable AI Provider abstraction for TaskFlow Intelligence."""

import json
import logging
from abc import ABC, abstractmethod
from typing import Any, Dict, Optional

import httpx
from fastapi import HTTPException, status

from app.core.config import Settings

logger = logging.getLogger(__name__)


class AIProvider(ABC):
    """Abstract base class for external or local LLM providers."""

    name: str = "base"

    @abstractmethod
    def generate_json(self, system_prompt: str, user_prompt: str) -> Dict[str, Any]:
        """Generate a structured JSON response from the LLM."""

    @abstractmethod
    def generate_text(self, system_prompt: str, user_prompt: str) -> str:
        """Generate a natural-language response from the LLM."""


class OpenAICompatibleProvider(AIProvider):
    """Provider for OpenAI, Azure OpenAI, Groq, OpenRouter, Ollama, etc."""

    def __init__(self, settings: Settings) -> None:
        self.name = f"openai_compatible:{settings.AI_MODEL}"
        self.api_key = settings.AI_API_KEY
        self.model = settings.AI_MODEL
        self.base_url = settings.AI_BASE_URL.rstrip("/")
        self.timeout = settings.AI_TIMEOUT_SECONDS

    def _chat(self, system_prompt: str, user_prompt: str, json_mode: bool = False) -> str:
        if not self.api_key:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="AI provider API key is not configured. Set AI_API_KEY in environment or switch AI_PROVIDER=mock.",
            )
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        body: Dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.3,
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}

        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(f"{self.base_url}/chat/completions", headers=headers, json=body)
                resp.raise_for_status()
                data = resp.json()
                return data["choices"][0]["message"]["content"]
        except httpx.TimeoutException as exc:
            logger.warning("AI provider timeout: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                detail="AI provider request timed out. Please try again.",
            ) from exc
        except httpx.HTTPError as exc:
            logger.error("AI provider HTTP error: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="AI provider is currently unavailable. Please try again later.",
            ) from exc

    def generate_json(self, system_prompt: str, user_prompt: str) -> Dict[str, Any]:
        raw = self._chat(system_prompt + " Return valid JSON only.", user_prompt, json_mode=True)
        return _safe_parse_json(raw)

    def generate_text(self, system_prompt: str, user_prompt: str) -> str:
        return self._chat(system_prompt, user_prompt, json_mode=False)


class GeminiProvider(AIProvider):
    """Provider for Google Gemini Generative Language API."""

    def __init__(self, settings: Settings) -> None:
        self.name = f"gemini:{settings.AI_MODEL}"
        self.api_key = settings.AI_API_KEY
        self.model = settings.AI_MODEL or "gemini-2.0-flash"
        self.timeout = settings.AI_TIMEOUT_SECONDS

    def _generate(self, system_prompt: str, user_prompt: str, json_mode: bool = False) -> str:
        if not self.api_key:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Gemini AI_API_KEY is not configured.",
            )
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        body: Dict[str, Any] = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"parts": [{"text": user_prompt}]}],
        }
        if json_mode:
            body["generationConfig"] = {"responseMimeType": "application/json"}

        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(url, params={"key": self.api_key}, json=body)
                resp.raise_for_status()
                data = resp.json()
                return data["candidates"][0]["content"]["parts"][0]["text"]
        except httpx.TimeoutException as exc:
            raise HTTPException(status_code=status.HTTP_504_GATEWAY_TIMEOUT, detail="Gemini request timed out.") from exc
        except httpx.HTTPError as exc:
            logger.error("Gemini HTTP error: %s", exc)
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Gemini provider unavailable.") from exc

    def generate_json(self, system_prompt: str, user_prompt: str) -> Dict[str, Any]:
        raw = self._generate(system_prompt + " Return valid JSON only.", user_prompt, json_mode=True)
        return _safe_parse_json(raw)

    def generate_text(self, system_prompt: str, user_prompt: str) -> str:
        return self._generate(system_prompt, user_prompt, json_mode=False)


class AnthropicProvider(AIProvider):
    """Provider for Anthropic Claude Messages API."""

    def __init__(self, settings: Settings) -> None:
        self.name = f"anthropic:{settings.AI_MODEL}"
        self.api_key = settings.AI_API_KEY
        self.model = settings.AI_MODEL or "claude-3-5-sonnet-latest"
        self.timeout = settings.AI_TIMEOUT_SECONDS

    def _messages(self, system_prompt: str, user_prompt: str) -> str:
        if not self.api_key:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Anthropic AI_API_KEY is not configured.",
            )
        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        body = {
            "model": self.model,
            "max_tokens": 1200,
            "system": system_prompt,
            "messages": [{"role": "user", "content": user_prompt}],
        }
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post("https://api.anthropic.com/v1/messages", headers=headers, json=body)
                resp.raise_for_status()
                return resp.json()["content"][0]["text"]
        except httpx.TimeoutException as exc:
            raise HTTPException(status_code=status.HTTP_504_GATEWAY_TIMEOUT, detail="Anthropic request timed out.") from exc
        except httpx.HTTPError as exc:
            logger.error("Anthropic HTTP error: %s", exc)
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Anthropic provider unavailable.") from exc

    def generate_json(self, system_prompt: str, user_prompt: str) -> Dict[str, Any]:
        raw = self._messages(system_prompt + " Return valid JSON only without markdown fences.", user_prompt)
        return _safe_parse_json(raw)

    def generate_text(self, system_prompt: str, user_prompt: str) -> str:
        return self._messages(system_prompt, user_prompt)


class MockRuleBasedProvider(AIProvider):
    """Deterministic offline/demo AI provider for local testing without external API keys."""

    name = "mock:taskflow-local"

    def generate_json(self, system_prompt: str, user_prompt: str) -> Dict[str, Any]:
        # Parsed by intelligence_service fallback/mock handlers
        return {"_mock": True, "prompt": user_prompt}

    def generate_text(self, system_prompt: str, user_prompt: str) -> str:
        return f"[TaskFlow Intelligence Demo Mode] Analyzed your query: {user_prompt[:240]}"


def _safe_parse_json(raw: str) -> Dict[str, Any]:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if len(lines) >= 3:
            cleaned = "\n".join(lines[1:-1]).strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError as exc:
        logger.error("Failed to parse JSON from AI provider: %s", raw[:200])
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="AI provider returned an invalid structured response.",
        ) from exc


def get_ai_provider(settings: Settings) -> AIProvider:
    """Factory returning the configured AIProvider."""
    if not settings.AI_ENABLED:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="TaskFlow Intelligence AI features are currently disabled by system configuration.",
        )

    provider = settings.AI_PROVIDER.lower().strip()
    if provider == "mock":
        return MockRuleBasedProvider()
    if provider == "gemini":
        return GeminiProvider(settings)
    if provider == "anthropic":
        return AnthropicProvider(settings)
    if provider in {"openai", "openai_compatible"}:
        if not settings.AI_API_KEY:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="AI_API_KEY is not configured. Set AI_API_KEY or set AI_PROVIDER=mock for offline demo mode.",
            )
        return OpenAICompatibleProvider(settings)

    raise HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail=f"Unsupported AI_PROVIDER configured: '{settings.AI_PROVIDER}'.",
    )
