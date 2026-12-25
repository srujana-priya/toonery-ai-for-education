"""Low-level, bounded, and mockable Google GenAI client boundary."""
from __future__ import annotations

import json
import re
from typing import Type

import httpx
from google import genai
from google.genai import errors, types
from pydantic import BaseModel

from backend.config.settings import get_settings, require_gemini_api_key


class GeminiConfigurationError(Exception):
    """Raised when the server-side Gemini configuration is unavailable."""


class GeminiTimeoutError(Exception):
    """Raised when the bounded Gemini request times out."""

    def __init__(self, *, diagnostic: dict | None = None, attempts: list[dict] | None = None) -> None:
        super().__init__()
        self.diagnostic = diagnostic or {}
        self.provider_attempts = list(attempts or [])


class GeminiRateLimitError(Exception):
    """Raised when Gemini returns a rate-limit response."""

    def __init__(self, *, diagnostic: dict | None = None, attempts: list[dict] | None = None) -> None:
        super().__init__()
        self.diagnostic = diagnostic or {}
        self.provider_attempts = list(attempts or [])


class GeminiAPIError(Exception):
    """Raised for provider/transport failures without exposing provider details."""

    def __init__(self, message: str | None = None, *, fallback_eligible: bool = False, diagnostic: dict | None = None, attempts: list[dict] | None = None) -> None:
        # Retain the historical positional constructor used by existing worker
        # and API tests/callers, but never expose provider detail in exception text.
        _ = message
        super().__init__()
        self.fallback_eligible = fallback_eligible
        self.diagnostic = diagnostic or {}
        self.provider_attempts = list(attempts or [])


class GeminiMalformedResponseError(Exception):
    """Raised when the provider response is not a JSON object."""

    def __init__(self, *, diagnostic: dict | None = None, attempts: list[dict] | None = None) -> None:
        super().__init__()
        self.diagnostic = diagnostic or {"category": "invalid_json", "retryable": False}
        self.provider_attempts = list(attempts or [])


_RETRYABLE_HTTP_CODES = {408, 429, 500, 502, 503, 504}
_RETRYABLE_PROVIDER_STATUSES = {"RESOURCE_EXHAUSTED", "UNAVAILABLE", "DEADLINE_EXCEEDED"}
_REQUEST_ID_HEADERS = ("x-goog-request-id", "x-request-id", "request-id")


def _safe_diagnostic_text(value: object, keys: list[str], prompt: str) -> str | None:
    if value is None:
        return None
    text = str(value)
    if prompt:
        text = text.replace(prompt, "[PROMPT REDACTED]")
        for fragment in sorted((part.strip() for part in prompt.splitlines()), key=len, reverse=True):
            if len(fragment) >= 24:
                text = text.replace(fragment, "[CONTENT REDACTED]")
    for key in keys:
        if key:
            text = text.replace(key, "[REDACTED]")
    text = re.sub(r"(?i)(bearer\s+)\S+", r"\1[REDACTED]", text)
    text = re.sub(r"AIza[0-9A-Za-z_-]{20,}", "[REDACTED]", text)
    text = re.sub(r"(?i)([?&](?:key|api_key)=)[^&\s]+", r"\1[REDACTED]", text)
    return " ".join(text.split())[:500]


def _api_error_diagnostic(exc: errors.APIError, keys: list[str], prompt: str) -> dict:
    status_code = getattr(exc, "code", None)
    provider_status = getattr(exc, "status", None)
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", {}) or {}
    request_id = next((headers.get(name) for name in _REQUEST_ID_HEADERS if headers.get(name)), None)
    return {
        "http_status": status_code if isinstance(status_code, int) and 100 <= status_code <= 599 else None,
        "category": provider_status.lower()[:80] if isinstance(provider_status, str) else "http_error",
        "provider_code": provider_status[:120] if isinstance(provider_status, str) else None,
        # Use the SDK's structured message attribute. str(exc) may serialize
        # additional response details, so it is intentionally not retained.
        "provider_message": _safe_diagnostic_text(getattr(exc, "message", None), keys, prompt),
        "request_id": _safe_diagnostic_text(request_id, keys, prompt),
    }


def _new_client(api_key: str, *, attempts: int = 2) -> genai.Client:
    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(
            timeout=20_000,
            retry_options=types.HttpRetryOptions(
                attempts=attempts,
                initial_delay=0.25,
                max_delay=1.0,
                exp_base=2.0,
                jitter=0.2,
                http_status_codes=sorted(_RETRYABLE_HTTP_CODES),
            ),
        ),
    )


def generate_structured_content(prompt: str, response_schema: Type[BaseModel]) -> dict:
    """Request JSON under a strict schema, with bounded, per-request key failover."""
    try:
        primary_key = require_gemini_api_key()
    except RuntimeError:
        raise GeminiConfigurationError from None

    settings = get_settings()
    keys = []
    for configured_key in (
        primary_key,
        getattr(settings, "gemini_api_key_2", None),
        getattr(settings, "gemini_api_key_3", None),
    ):
        if not isinstance(configured_key, str):
            continue
        configured_key = configured_key.strip()
        if configured_key and configured_key not in keys:
            keys.append(configured_key)

    response_text = None
    attempts: list[dict] = []
    last_failure: Exception | None = None
    for index, api_key in enumerate(keys):
        # Keep the legacy one-key retry behavior. With multiple distinct keys,
        # each client makes one SDK attempt so each configured key is tried at
        # most once in order.
        sdk_attempts = 2 if len(keys) == 1 else 1
        client = None
        retryable = False
        last_failure = None
        try:
            client = _new_client(api_key, attempts=sdk_attempts)
            response = client.models.generate_content(
                model=settings.gemini_model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    # Pydantic's OpenAPI schema includes additionalProperties.
                    # Gemini's JSON-Schema field accepts it, while response_schema
                    # converts it to a Schema proto field the API rejects.
                    response_json_schema=response_schema.model_json_schema(),
                ),
            )
            response_text = response.text
        except (httpx.TimeoutException, TimeoutError) as exc:
            diagnostic = {
                "http_status": None, "category": "transport_timeout", "provider_code": None,
                "provider_message": _safe_diagnostic_text(str(exc), keys, prompt), "request_id": None,
            }
            attempts.append({**diagnostic, "retryable": True})
            last_failure = GeminiTimeoutError(diagnostic=diagnostic, attempts=attempts)
            retryable = True
        except errors.APIError as exc:
            code = getattr(exc, "code", None)
            provider_status = getattr(exc, "status", None)
            provider_status = provider_status.upper() if isinstance(provider_status, str) else None
            diagnostic = _api_error_diagnostic(exc, keys, prompt)
            if code == 429 or provider_status == "RESOURCE_EXHAUSTED":
                diagnostic["category"] = "rate_limit"
                attempts.append({**diagnostic, "retryable": True})
                last_failure = GeminiRateLimitError(diagnostic=diagnostic, attempts=attempts)
                retryable = True
            elif code in {408, 504} or provider_status == "DEADLINE_EXCEEDED":
                diagnostic["category"] = "deadline_exceeded" if code == 504 or provider_status == "DEADLINE_EXCEEDED" else "timeout"
                attempts.append({**diagnostic, "retryable": True})
                last_failure = GeminiTimeoutError(diagnostic=diagnostic, attempts=attempts)
                retryable = True
            else:
                retryable = code in _RETRYABLE_HTTP_CODES or provider_status in _RETRYABLE_PROVIDER_STATUSES
                attempts.append({**diagnostic, "retryable": bool(retryable)})
                last_failure = GeminiAPIError(fallback_eligible=retryable, diagnostic=diagnostic, attempts=attempts)
        except httpx.TransportError as exc:
            retryable = True
            diagnostic = {
                "http_status": None, "category": "transport_error", "provider_code": None,
                "provider_message": _safe_diagnostic_text(str(exc), keys, prompt), "request_id": None,
            }
            attempts.append({**diagnostic, "retryable": True})
            last_failure = GeminiAPIError(fallback_eligible=True, diagnostic=diagnostic, attempts=attempts)
        except Exception as exc:
            # Unknown client/configuration errors are sanitized and are not
            # rotated because their retryability cannot be established.
            diagnostic = {
                "http_status": None, "category": "client_error", "provider_code": None,
                "provider_message": type(exc).__name__, "request_id": None,
            }
            attempts.append({**diagnostic, "retryable": False})
            raise GeminiAPIError(diagnostic=diagnostic, attempts=attempts) from None
        finally:
            if client is not None:
                try:
                    client.close()
                except Exception:
                    pass

        if last_failure is not None:
            if retryable and index + 1 < len(keys):
                continue
            last_failure.provider_attempts = list(attempts)
            raise last_failure from None
        break

    if not isinstance(response_text, str) or not response_text.strip():
        attempts.append({"http_status": None, "category": "invalid_json", "provider_code": None, "provider_message": "Successful provider response had no JSON text.", "request_id": None, "retryable": False})
        raise GeminiMalformedResponseError(attempts=attempts)
    try:
        parsed = json.loads(response_text)
    except (TypeError, json.JSONDecodeError):
        attempts.append({"http_status": None, "category": "invalid_json", "provider_code": None, "provider_message": "Successful provider response was not valid JSON.", "request_id": None, "retryable": False})
        raise GeminiMalformedResponseError(attempts=attempts) from None
    if not isinstance(parsed, dict):
        attempts.append({"http_status": None, "category": "invalid_json", "provider_code": None, "provider_message": "Successful provider response was not a JSON object.", "request_id": None, "retryable": False})
        raise GeminiMalformedResponseError(attempts=attempts)
    return parsed
