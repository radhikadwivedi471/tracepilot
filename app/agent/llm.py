"""Provider-agnostic OpenAI-compatible LLM gateway and JSON parsing helpers."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from openai import OpenAI

from app.config import Settings
from app.errors import ConfigurationError, LLMError
from app.schemas import TokenUsage


@dataclass(frozen=True, slots=True)
class LLMCompletion:
    """A single structured-output completion and its accounting metadata."""

    text: str
    usage: TokenUsage
    model: str


@runtime_checkable
class LLMClient(Protocol):
    """Interface used by the orchestrator for one structured LLM call."""

    def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> LLMCompletion:
        """Return a raw JSON-object response from the model."""


class OpenAICompatibleLLM:
    """OpenAI SDK client that works with OpenAI, Groq, OpenRouter, Gemini proxies, Ollama."""

    def __init__(self, settings: Settings, client: Any | None = None) -> None:
        self.settings = settings
        if client is not None:
            self._client = client
            return
        if not settings.llm_configured:
            raise ConfigurationError(
                "LLM is not configured. Set LLM_API_KEY (and optionally LLM_BASE_URL and "
                "LLM_MODEL)."
            )
        assert settings.llm_api_key is not None
        try:
            self._client = OpenAI(
                api_key=settings.llm_api_key.get_secret_value(),
                base_url=settings.llm_base_url or None,
                timeout=settings.llm_timeout_seconds,
                max_retries=settings.llm_max_retries,
            )
        except Exception as exc:
            raise ConfigurationError(f"Unable to initialize the LLM client: {exc}") from exc

    def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> LLMCompletion:
        kwargs: dict[str, Any] = {
            "model": self.settings.llm_model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": self.settings.llm_temperature,
            "max_tokens": self.settings.llm_max_output_tokens,
        }
        if self.settings.llm_json_mode:
            kwargs["response_format"] = {"type": "json_object"}

        try:
            response = self._client.chat.completions.create(**kwargs)
        except Exception as exc:
            raise LLMError(
                f"LLM request failed: {type(exc).__name__}: {str(exc)[:500]}"
            ) from exc

        choices = getattr(response, "choices", None) or []
        if not choices:
            raise LLMError("LLM returned no choices")
        message = getattr(choices[0], "message", None)
        text = _extract_message_content(message)
        if not text.strip():
            raise LLMError("LLM returned an empty response")

        raw_usage = getattr(response, "usage", None)
        prompt_tokens = int(getattr(raw_usage, "prompt_tokens", 0) or 0)
        completion_tokens = int(getattr(raw_usage, "completion_tokens", 0) or 0)
        total_tokens = int(getattr(raw_usage, "total_tokens", 0) or 0)
        if total_tokens == 0:
            total_tokens = prompt_tokens + completion_tokens
        usage = TokenUsage(
            prompt_tokens=max(0, prompt_tokens),
            completion_tokens=max(0, completion_tokens),
            total_tokens=max(0, total_tokens),
            calls=1,
        )
        model = str(getattr(response, "model", None) or self.settings.llm_model)
        return LLMCompletion(text=text, usage=usage, model=model)


def _extract_message_content(message: Any) -> str:
    if message is None:
        return ""
    content = getattr(message, "content", None)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        pieces: list[str] = []
        for part in content:
            if isinstance(part, str):
                pieces.append(part)
            elif isinstance(part, dict) and isinstance(part.get("text"), str):
                pieces.append(part["text"])
            else:
                text = getattr(part, "text", None)
                if isinstance(text, str):
                    pieces.append(text)
        return "".join(pieces)
    return ""


def parse_json_object(text: str) -> dict[str, Any]:
    """Parse a JSON object from plain text, a fenced block, or text with surrounding prose."""
    if not isinstance(text, str):
        raise ValueError("LLM response must be a string")
    cleaned = text.lstrip("\ufeff").strip()
    if not cleaned:
        raise ValueError("LLM response was empty")

    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].strip().startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()

    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as first_error:
        start = cleaned.find("{")
        if start < 0:
            raise ValueError("response did not contain a JSON object") from first_error
        try:
            parsed, _ = json.JSONDecoder().raw_decode(cleaned[start:])
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid JSON: {exc.msg}") from exc

    if not isinstance(parsed, dict):
        raise ValueError("JSON response must be an object")
    return parsed
