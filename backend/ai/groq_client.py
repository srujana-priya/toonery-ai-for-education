"""Bounded Groq JSON-mode client with ordered, per-request key failover."""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Type

import httpx
from pydantic import BaseModel

from backend.config.settings import get_settings


class GroqError(Exception):
    """Base safe error metadata shared by the Groq lesson provider."""

    def __init__(
        self,
        *,
        category: str,
        status_code: int | None = None,
        provider_type: str | None = None,
        provider_code: str | None = None,
        provider_message: str | None = None,
        request_id: str | None = None,
        retry_after: str | None = None,
        retryable: bool = False,
        fallback_eligible: bool = False,
        transport_type: str | None = None,
    ) -> None:
        # Keep the public exception text empty: API handlers return a fixed safe
        # envelope. Diagnostics can inspect only explicitly retained metadata.
        super().__init__()
        self.category = category
        self.status_code = status_code
        self.provider_type = provider_type
        self.provider_code = provider_code
        self.provider_message = provider_message
        self.request_id = request_id
        self.retry_after = retry_after
        self.retryable = retryable
        self.fallback_eligible = fallback_eligible
        self.transport_type = transport_type


class GroqConfigurationError(GroqError):
    def __init__(self) -> None:
        super().__init__(category="configuration", fallback_eligible=True)


class GroqTimeoutError(GroqError):
    """A timeout with a safe phase classification and sanitized detail."""


class GroqRateLimitError(GroqError):
    """A Groq rate limit; key rotation is deliberately not used to evade it."""


class GroqAPIError(GroqError):
    """HTTP or transport failure with safe, allowlisted metadata only."""

    def __init__(
        self,
        status_code: int | None = None,
        *,
        category: str = "http_error",
        provider_type: str | None = None,
        provider_code: str | None = None,
        provider_message: str | None = None,
        request_id: str | None = None,
        retry_after: str | None = None,
        retryable: bool = False,
        fallback_eligible: bool = False,
        transport_type: str | None = None,
    ) -> None:
        super().__init__(
            category=category,
            status_code=status_code,
            provider_type=provider_type,
            provider_code=provider_code,
            provider_message=provider_message,
            request_id=request_id,
            retry_after=retry_after,
            retryable=retryable,
            fallback_eligible=fallback_eligible,
            transport_type=transport_type,
        )


class GroqMalformedResponseError(GroqError):
    """Groq returned no JSON object; the lesson validator remains authoritative."""

    def __init__(self, *, category: str = "invalid_json", status_code: int | None = None) -> None:
        super().__init__(category=category, status_code=status_code, fallback_eligible=True)


_TIMEOUT_SECONDS = 20.0
_MAX_ATTEMPTS = 2  # Preserve one same-key retry when only one key is configured.
_RETRYABLE_STATUS_CODES = {408, 500, 502, 503, 504}
_RETRY_AFTER_CAP_SECONDS = 1.0
_DEFAULT_RETRY_DELAY_SECONDS = 0.25
_ACCOUNT_RESTRICTION_CODES = {
    "account_deactivated", "billing_not_active", "insufficient_quota",
    "organization_deactivated", "quota_exceeded",
}
_MODEL_ERROR_CODES = {"model_not_found", "invalid_model", "unsupported_model"}
_JSON_OUTPUT_REJECTION_CODES = {"json_validate_failed"}
_REQUEST_ID_HEADERS = ("x-request-id", "request-id", "x-groq-request-id", "x-correlation-id")


def configured_groq_keys(settings=None) -> list[str]:
    """Return configured key values in slot order, trimmed and deduplicated."""
    settings = settings or get_settings()
    result: list[str] = []
    for name in (
        "groq_api_key", "groq_api_key_2", "groq_api_key_3",
        "groq_api_key_4", "groq_api_key_5",
    ):
        value = getattr(settings, name, None)
        if isinstance(value, str):
            value = value.strip()
            if value and value not in result:
                result.append(value)
    return result


def _safe_text(value, keys: list[str], *, limit: int = 1000) -> str | None:
    if value is None:
        return None
    text = str(value)
    for key in keys:
        if key:
            text = text.replace(key, "[REDACTED]")
    text = re.sub(r"(?i)(bearer\s+)\S+", r"\1[REDACTED]", text)
    text = re.sub(r"gsk_[A-Za-z0-9_-]{12,}", "[REDACTED]", text)
    return text[:limit]


def _retry_delay(response: httpx.Response) -> float | None:
    """Return a bounded Retry-After delay, or None rather than retrying early."""
    value = response.headers.get("retry-after")
    if value is None:
        return _DEFAULT_RETRY_DELAY_SECONDS
    try:
        delay = float(value)
    except (TypeError, ValueError):
        try:
            retry_at = parsedate_to_datetime(value)
            if retry_at.tzinfo is None:
                retry_at = retry_at.replace(tzinfo=timezone.utc)
            delay = (retry_at - datetime.now(timezone.utc)).total_seconds()
        except (TypeError, ValueError, OverflowError):
            return _DEFAULT_RETRY_DELAY_SECONDS
    if delay < 0:
        return 0.0
    if delay > _RETRY_AFTER_CAP_SECONDS:
        return None
    return delay


def _response_metadata(response: httpx.Response, keys: list[str]) -> dict:
    request_id = next((response.headers.get(h) for h in _REQUEST_ID_HEADERS if response.headers.get(h)), None)
    metadata = {
        "status_code": response.status_code,
        "request_id": _safe_text(request_id, keys),
        "retry_after": _safe_text(response.headers.get("retry-after"), keys, limit=100),
        "provider_type": None,
        "provider_code": None,
        "provider_message": None,
    }
    try:
        payload = response.json()
    except (ValueError, json.JSONDecodeError):
        return metadata
    error = payload.get("error") if isinstance(payload, dict) else None
    if isinstance(error, dict):
        metadata["provider_type"] = _safe_text(error.get("type"), keys, limit=200)
        metadata["provider_code"] = _safe_text(error.get("code"), keys, limit=200)
        metadata["provider_message"] = _safe_text(error.get("message"), keys)
    return metadata


def _http_failure(response: httpx.Response, keys: list[str]) -> GroqError:
    metadata = _response_metadata(response, keys)
    status = response.status_code
    code = (metadata["provider_code"] or "").strip().lower()
    message = (metadata["provider_message"] or "").strip().lower()
    if code in _ACCOUNT_RESTRICTION_CODES or status == 403:
        return GroqAPIError(
            category="account_restriction", **metadata,
            fallback_eligible=True,
        )
    if status == 401:
        return GroqAPIError(
            category="authentication", **metadata,
            retryable=False, fallback_eligible=True,
        )
    if status == 429:
        return GroqRateLimitError(
            category="rate_limit", status_code=status,
            provider_type=metadata["provider_type"], provider_code=metadata["provider_code"],
            provider_message=metadata["provider_message"], request_id=metadata["request_id"],
            retry_after=metadata["retry_after"], retryable=True, fallback_eligible=True,
        )
    # Groq can reject a completed JSON Object Mode generation when its model
    # cannot produce valid JSON. This is a provider-output failure, not a bad
    # WH request shape; allow the task-level fallback without retrying or
    # rotating credentials for the same rejected 400 response.
    if status == 400 and code in _JSON_OUTPUT_REJECTION_CODES:
        return GroqAPIError(
            category="invalid_json_output", **metadata,
            fallback_eligible=True,
        )
    if code in _MODEL_ERROR_CODES or status == 404 or "model" in message and status in {400, 422}:
        return GroqAPIError(
            category="model_configuration", **metadata,
            fallback_eligible=False,
        )
    if status in {400, 422}:
        return GroqAPIError(
            category="invalid_request", **metadata,
            fallback_eligible=False,
        )
    if status in _RETRYABLE_STATUS_CODES:
        return GroqAPIError(
            category="provider_temporary", **metadata,
            retryable=True, fallback_eligible=True,
        )
    return GroqAPIError(category="http_error", **metadata, fallback_eligible=False)


def _transport_failure(exc: httpx.TransportError, keys: list[str]) -> GroqError:
    if isinstance(exc, httpx.ConnectTimeout):
        cls, category = GroqTimeoutError, "connect_timeout"
    elif isinstance(exc, httpx.ReadTimeout):
        cls, category = GroqTimeoutError, "read_timeout"
    elif isinstance(exc, httpx.WriteTimeout):
        cls, category = GroqTimeoutError, "write_timeout"
    elif isinstance(exc, httpx.PoolTimeout):
        cls, category = GroqTimeoutError, "pool_timeout"
    elif isinstance(exc, httpx.TimeoutException):
        cls, category = GroqTimeoutError, "timeout"
    elif isinstance(exc, httpx.ConnectError):
        cls, category = GroqAPIError, "connection_error"
    else:
        cls, category = GroqAPIError, "transport_error"
    return cls(
        category=category,
        provider_message=_safe_text(exc, keys),
        retryable=True,
        fallback_eligible=True,
        transport_type=type(exc).__name__,
    )


def _parse_success(response: httpx.Response, keys: list[str]) -> dict:
    try:
        provider_payload = response.json()
        choices = provider_payload.get("choices") if isinstance(provider_payload, dict) else None
        message = choices[0].get("message") if isinstance(choices, list) and choices else None
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str) or not content.strip():
            raise GroqMalformedResponseError(status_code=response.status_code)
        parsed = json.loads(content)
    except GroqMalformedResponseError:
        raise
    except (TypeError, ValueError, IndexError, KeyError):
        raise GroqMalformedResponseError(status_code=response.status_code) from None
    if not isinstance(parsed, dict):
        raise GroqMalformedResponseError(status_code=response.status_code)
    return parsed


def generate_structured_content(prompt: str, response_schema: Type[BaseModel]) -> dict:
    """Request JSON from Groq, exhausting safe key failover before returning."""
    settings = get_settings()
    keys = configured_groq_keys(settings)
    if not keys:
        raise GroqConfigurationError

    url = f"{settings.groq_base_url.rstrip('/')}/chat/completions"
    schema_text = json.dumps(response_schema.model_json_schema(), ensure_ascii=False, separators=(",", ":"))
    payload = {
        "model": settings.groq_model,
        "messages": [{
            "role": "user",
            "content": f"{prompt}\n\nReturn a JSON object conforming to this JSON Schema:\n{schema_text}",
        }],
        "response_format": {"type": "json_object"},
    }
    headers = {"Content-Type": "application/json"}
    last_failure: GroqError | None = None

    for key_index, key in enumerate(keys):
        headers["Authorization"] = f"Bearer {key}"
        # One-key deployments retain their original bounded retry. With
        # multiple configured keys, transient failures move to the next unique
        # key instead of multiplying retries or quota use.
        # Two loop slots permit a short 429 Retry-After retry for every
        # configuration. Other multi-key transient failures advance to the
        # next credential after their first attempt.
        key_attempt_limit = _MAX_ATTEMPTS
        rate_limit_retried = False
        for attempt in range(key_attempt_limit):
            try:
                response = httpx.post(url, headers=headers, json=payload, timeout=_TIMEOUT_SECONDS)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_failure = _transport_failure(exc, keys)
                if attempt + 1 < key_attempt_limit:
                    if len(keys) == 1:
                        time.sleep(_DEFAULT_RETRY_DELAY_SECONDS)
                        continue
                if key_index + 1 < len(keys):
                    time.sleep(_DEFAULT_RETRY_DELAY_SECONDS)
                    break
                raise last_failure from None

            if 200 <= response.status_code < 300:
                return _parse_success(response, keys)

            last_failure = _http_failure(response, keys)
            if isinstance(last_failure, GroqRateLimitError):
                # A 429 is commonly model/account scoped. Respect its delay,
                # retry this key at most once when bounded, and never rotate
                # keys to evade the provider's limit.
                delay = _retry_delay(response)
                if (
                    not rate_limit_retried
                    and response.headers.get("retry-after") is not None
                    and delay is not None
                ):
                    time.sleep(delay)
                    rate_limit_retried = True
                    continue
                raise last_failure from None

            if last_failure.category == "authentication":
                if key_index + 1 < len(keys):
                    break  # Do not repeat the rejected credential.
                raise last_failure from None

            if last_failure.retryable:
                delay = _retry_delay(response)
                if delay is None:
                    raise last_failure from None
                if len(keys) == 1 and attempt + 1 < key_attempt_limit:
                    time.sleep(delay)
                    continue
                if key_index + 1 < len(keys):
                    time.sleep(delay)
                    break
            raise last_failure from None

    assert last_failure is not None
    raise last_failure from None
