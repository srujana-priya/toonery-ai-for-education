"""Offline tests for the bounded Groq HTTP client."""
from __future__ import annotations

import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from pydantic import BaseModel, ConfigDict

from backend.ai.groq_client import (
    GroqAPIError,
    GroqConfigurationError,
    GroqMalformedResponseError,
    GroqRateLimitError,
    GroqTimeoutError,
    configured_groq_keys,
    generate_structured_content,
)


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    value: str


class FakeResponse:
    def __init__(self, status_code=200, payload=None, headers=None):
        self.status_code = status_code
        self._payload = payload if payload is not None else {
            "choices": [{"message": {"content": json.dumps({"value": "ok"})}}]
        }
        self.headers = httpx.Headers(headers or {})

    def json(self):
        if isinstance(self._payload, BaseException):
            raise self._payload
        return self._payload


class GroqClientTests(unittest.TestCase):
    def setUp(self):
        self.secret = "test-only-credential-do-not-print"
        self.settings = SimpleNamespace(
            groq_api_key=self.secret,
            groq_model="openai/gpt-oss-120b",
            groq_base_url="https://api.groq.com/openai/v1/",
        )
        self.settings_patcher = patch("backend.ai.groq_client.get_settings", return_value=self.settings)
        self.settings_patcher.start()
        self.addCleanup(self.settings_patcher.stop)

    def test_json_mode_uses_configured_endpoint_model_and_includes_wh_schema(self):
        response = FakeResponse()
        with patch("backend.ai.groq_client.httpx.post", return_value=response) as post:
            result = generate_structured_content("Use the lesson request.", Payload)
        self.assertEqual(result, {"value": "ok"})
        args, kwargs = post.call_args
        self.assertEqual(args[0], "https://api.groq.com/openai/v1/chat/completions")
        self.assertEqual(kwargs["timeout"], 20.0)
        self.assertEqual(kwargs["headers"]["Authorization"], f"Bearer {self.secret}")
        self.assertEqual(kwargs["json"]["model"], "openai/gpt-oss-120b")
        self.assertEqual(kwargs["json"]["response_format"], {"type": "json_object"})
        self.assertIn(Payload.model_json_schema()["properties"]["value"]["type"], kwargs["json"]["messages"][0]["content"])

    def test_transient_failure_is_retried_once_then_succeeds(self):
        with patch("backend.ai.groq_client.httpx.post", side_effect=[FakeResponse(503), FakeResponse()]) as post, \
             patch("backend.ai.groq_client.time.sleep") as sleep:
            self.assertEqual(generate_structured_content("prompt", Payload), {"value": "ok"})
        self.assertEqual(post.call_count, 2)
        sleep.assert_called_once_with(0.25)

    def test_rate_limit_respects_retry_after_within_cap(self):
        with patch("backend.ai.groq_client.httpx.post", side_effect=[FakeResponse(429, headers={"retry-after": "0.4"}), FakeResponse()]) as post, \
             patch("backend.ai.groq_client.time.sleep") as sleep:
            self.assertEqual(generate_structured_content("prompt", Payload), {"value": "ok"})
        self.assertEqual(post.call_count, 2)
        sleep.assert_called_once_with(0.4)

    def test_long_retry_after_is_not_violated_or_retried_early(self):
        with patch("backend.ai.groq_client.httpx.post", return_value=FakeResponse(429, headers={"retry-after": "10"})) as post, \
             patch("backend.ai.groq_client.time.sleep") as sleep:
            with self.assertRaises(GroqRateLimitError):
                generate_structured_content("prompt", Payload)
        post.assert_called_once()
        sleep.assert_not_called()

    def test_timeout_has_one_bounded_retry_and_sanitized_failure(self):
        with patch("backend.ai.groq_client.httpx.post", side_effect=httpx.ReadTimeout("private detail")) as post, \
             patch("backend.ai.groq_client.time.sleep") as sleep:
            with self.assertRaises(GroqTimeoutError) as raised:
                generate_structured_content("prompt", Payload)
        self.assertEqual(post.call_count, 2)
        sleep.assert_called_once_with(0.25)
        self.assertNotIn(self.secret, str(raised.exception))
        self.assertNotIn("private detail", str(raised.exception))

    def test_authentication_and_model_errors_are_not_retried(self):
        for status in (401, 403, 400, 404, 422):
            with self.subTest(status=status), patch("backend.ai.groq_client.httpx.post", return_value=FakeResponse(status)) as post:
                with self.assertRaises(GroqAPIError) as raised:
                    generate_structured_content("prompt", Payload)
                self.assertEqual(raised.exception.status_code, status)
                post.assert_called_once()
                self.assertNotIn(self.secret, str(raised.exception))

    def test_malformed_or_non_object_content_is_rejected(self):
        responses = (
            FakeResponse(payload={"choices": [{"message": {"content": "not JSON"}}]}),
            FakeResponse(payload={"choices": [{"message": {"content": "[1, 2]"}}]}),
            FakeResponse(payload={"choices": []}),
        )
        for response in responses:
            with self.subTest(response=response), patch("backend.ai.groq_client.httpx.post", return_value=response):
                with self.assertRaises(GroqMalformedResponseError):
                    generate_structured_content("prompt", Payload)

    def test_missing_configuration_is_safe(self):
        self.settings.groq_api_key = None
        with patch("backend.ai.groq_client.httpx.post") as post:
            with self.assertRaises(GroqConfigurationError) as raised:
                generate_structured_content("prompt", Payload)
        self.assertNotIn(self.secret, str(raised.exception))
        post.assert_not_called()

    def test_all_five_slots_are_trimmed_deduplicated_and_ordered(self):
        settings = SimpleNamespace(
            groq_api_key=" first ", groq_api_key_2="", groq_api_key_3=" second ",
            groq_api_key_4="first", groq_api_key_5=" third ",
        )
        self.assertEqual(configured_groq_keys(settings), ["first", "second", "third"])

    def test_each_distinct_key_is_attempted_in_slot_order_after_transient_failure(self):
        self.settings.groq_api_key_2 = "second-test-key"
        self.settings.groq_api_key_3 = "third-test-key"
        self.settings.groq_api_key_4 = "fourth-test-key"
        self.settings.groq_api_key_5 = "fifth-test-key"
        responses = [FakeResponse(503) for _ in range(4)] + [FakeResponse()]
        observed_keys = []

        def respond(_url, *, headers, **_kwargs):
            observed_keys.append(headers["Authorization"])
            return responses[len(observed_keys) - 1]

        with patch("backend.ai.groq_client.httpx.post", side_effect=respond) as post:
            self.assertEqual(generate_structured_content("prompt", Payload), {"value": "ok"})
        self.assertEqual(post.call_count, 5)
        self.assertEqual(
            observed_keys,
            [f"Bearer {key}" for key in [self.secret, "second-test-key", "third-test-key", "fourth-test-key", "fifth-test-key"]],
        )

    def test_authentication_failure_moves_to_next_distinct_key_once(self):
        self.settings.groq_api_key_2 = "second-test-key"
        with patch("backend.ai.groq_client.httpx.post", side_effect=[FakeResponse(401), FakeResponse()]) as post:
            self.assertEqual(generate_structured_content("prompt", Payload), {"value": "ok"})
        self.assertEqual(post.call_count, 2)

    def test_account_restriction_does_not_rotate_keys(self):
        self.settings.groq_api_key_2 = "second-test-key"
        response = FakeResponse(403, {"error": {"type": "account_deactivated", "message": "account disabled"}})
        with patch("backend.ai.groq_client.httpx.post", return_value=response) as post:
            with self.assertRaises(GroqAPIError) as raised:
                generate_structured_content("prompt", Payload)
        post.assert_called_once()
        self.assertEqual(raised.exception.category, "account_restriction")
        self.assertFalse(raised.exception.retryable)

    def test_rate_limit_does_not_rotate_keys_to_evade_account_limit(self):
        self.settings.groq_api_key_2 = "second-test-key"
        response = FakeResponse(429, headers={"retry-after": "10"})
        with patch("backend.ai.groq_client.httpx.post", return_value=response) as post:
            with self.assertRaises(GroqRateLimitError):
                generate_structured_content("prompt", Payload)
        post.assert_called_once()

    def test_rate_limit_without_retry_after_is_not_retried(self):
        with patch("backend.ai.groq_client.httpx.post", return_value=FakeResponse(429)) as post:
            with self.assertRaises(GroqRateLimitError):
                generate_structured_content("prompt", Payload)
        post.assert_called_once()

    def test_long_provider_retry_after_does_not_rotate_to_another_key_early(self):
        self.settings.groq_api_key_2 = "second-test-key"
        response = FakeResponse(503, headers={"retry-after": "10"})
        with patch("backend.ai.groq_client.httpx.post", return_value=response) as post, \
             patch("backend.ai.groq_client.time.sleep") as sleep:
            with self.assertRaises(GroqAPIError):
                generate_structured_content("prompt", Payload)
        post.assert_called_once()
        sleep.assert_not_called()

    def test_safe_http_metadata_is_retained_without_credentials(self):
        self.settings.groq_api_key_2 = "secondary-test-secret"
        response = FakeResponse(
            503,
            {"error": {
                "type": "server_error", "code": "upstream_busy",
                "message": f"retry later, token {self.secret}",
            }},
            {"x-request-id": "req-safe-123", "retry-after": "0.2"},
        )
        with patch("backend.ai.groq_client.httpx.post", return_value=response):
            with self.assertRaises(GroqAPIError) as raised:
                generate_structured_content("prompt", Payload)
        error = raised.exception
        self.assertEqual(error.status_code, 503)
        self.assertEqual(error.provider_type, "server_error")
        self.assertEqual(error.provider_code, "upstream_busy")
        self.assertEqual(error.request_id, "req-safe-123")
        self.assertEqual(error.retry_after, "0.2")
        self.assertNotIn(self.secret, error.provider_message)
        self.assertNotIn("secondary-test-secret", error.provider_message)
        self.assertNotIn(self.secret, str(error))

    def test_bad_request_metadata_is_preserved_as_safe_nonretryable_error(self):
        self.settings.groq_api_key_2 = "secondary-test-secret"
        response = FakeResponse(
            400,
            {"error": {
                "type": "invalid_request_error", "code": "invalid_request",
                "message": f"response format rejected for token {self.secret}",
            }},
            {"x-groq-request-id": "req-safe-400"},
        )
        with patch("backend.ai.groq_client.httpx.post", return_value=response) as post:
            with self.assertRaises(GroqAPIError) as raised:
                generate_structured_content("prompt", Payload)
        error = raised.exception
        self.assertEqual(error.status_code, 400)
        self.assertEqual(error.category, "invalid_request")
        self.assertEqual(error.provider_type, "invalid_request_error")
        self.assertEqual(error.provider_code, "invalid_request")
        self.assertEqual(error.request_id, "req-safe-400")
        self.assertFalse(error.retryable)
        self.assertFalse(error.fallback_eligible)
        self.assertNotIn(self.secret, error.provider_message)
        self.assertNotIn("secondary-test-secret", error.provider_message)
        post.assert_called_once()

    def test_groq_json_validate_failed_400_is_fallback_eligible_without_retry(self):
        response = FakeResponse(
            400,
            {"error": {
                "type": "invalid_request_error", "code": "json_validate_failed",
                "message": "Failed to generate JSON; failed_generation omitted.",
            }},
            {"x-groq-request-id": "req-json-400"},
        )
        with patch("backend.ai.groq_client.httpx.post", return_value=response) as post:
            with self.assertRaises(GroqAPIError) as raised:
                generate_structured_content("prompt", Payload)
        error = raised.exception
        self.assertEqual(error.status_code, 400)
        self.assertEqual(error.category, "invalid_json_output")
        self.assertEqual(error.provider_code, "json_validate_failed")
        self.assertFalse(error.retryable)
        self.assertTrue(error.fallback_eligible)
        post.assert_called_once()

    def test_transport_categories_are_retained_and_bounded_across_keys(self):
        cases = (
            (httpx.ConnectTimeout("secret"), "connect_timeout", GroqTimeoutError),
            (httpx.ReadTimeout("secret"), "read_timeout", GroqTimeoutError),
            (httpx.WriteTimeout("secret"), "write_timeout", GroqTimeoutError),
            (httpx.ConnectError("secret"), "connection_error", GroqAPIError),
        )
        for exc, category, expected_type in cases:
            with self.subTest(category=category):
                self.settings.groq_api_key_2 = "second-test-key"
                with patch("backend.ai.groq_client.httpx.post", side_effect=exc) as post:
                    with self.assertRaises(expected_type) as raised:
                        generate_structured_content("prompt", Payload)
                self.assertEqual(post.call_count, 2)
                self.assertEqual(raised.exception.category, category)
                self.assertTrue(raised.exception.retryable)
                self.assertEqual(raised.exception.transport_type, type(exc).__name__)

    def test_provider_error_messages_are_bounded(self):
        long_message = "x" * 4000
        response = FakeResponse(500, {"error": {"message": long_message}})
        with patch("backend.ai.groq_client.httpx.post", return_value=response):
            with self.assertRaises(GroqAPIError) as raised:
                generate_structured_content("prompt", Payload)
        self.assertLessEqual(len(raised.exception.provider_message), 1000)


class GroqSettingsTests(unittest.TestCase):
    def test_five_environment_slots_load_with_whitespace_trimmed(self):
        from backend.config.settings import get_settings

        keys = {
            "GROQ_API_KEY": " first ", "GROQ_API_KEY_2": " second ",
            "GROQ_API_KEY_3": " third ", "GROQ_API_KEY_4": " fourth ",
            "GROQ_API_KEY_5": " fifth ",
        }
        with patch("backend.config.settings.load_dotenv"), patch.dict("os.environ", keys, clear=True):
            get_settings.cache_clear()
            try:
                settings = get_settings()
            finally:
                get_settings.cache_clear()
        self.assertEqual(
            [settings.groq_api_key, settings.groq_api_key_2, settings.groq_api_key_3,
             settings.groq_api_key_4, settings.groq_api_key_5],
            ["first", "second", "third", "fourth", "fifth"],
        )
        self.assertNotIn("first", repr(settings))


if __name__ == "__main__":
    unittest.main()
