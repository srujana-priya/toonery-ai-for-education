"""Deterministic tests for server-side Gemini key selection and failover."""
from __future__ import annotations

import json
import os
import threading
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from google.genai import errors
from pydantic import BaseModel, ConfigDict

from backend.ai.gemini_client import (
    GeminiAPIError,
    GeminiConfigurationError,
    GeminiRateLimitError,
    GeminiTimeoutError,
    generate_structured_content,
)
from backend.config import settings as settings_module


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    value: str


class FakeModels:
    def __init__(self, key: str, behavior):
        self.key = key
        self.behavior = behavior
        self.call_count = 0

    def generate_content(self, **kwargs):
        self.call_count += 1
        result = self.behavior(self.key, kwargs)
        if isinstance(result, BaseException):
            raise result
        return SimpleNamespace(text=json.dumps(result))


class FakeClient:
    def __init__(self, key: str, behavior):
        self.models = FakeModels(key, behavior)
        self.closed = False

    def close(self):
        self.closed = True


class GeminiClientFailoverTests(unittest.TestCase):
    def setUp(self):
        self.primary = "fake-primary-" + uuid.uuid4().hex
        self.secondary = "fake-secondary-" + uuid.uuid4().hex
        self.third = "fake-third-" + uuid.uuid4().hex
        self.settings = SimpleNamespace(
            gemini_model="model-test",
            gemini_api_key_2=self.secondary,
            gemini_api_key_3=None,
        )
        self.key_patcher = patch("backend.ai.gemini_client.require_gemini_api_key", return_value=self.primary)
        self.settings_patcher = patch("backend.ai.gemini_client.get_settings", return_value=self.settings)
        self.key_patcher.start()
        self.settings_patcher.start()
        self.addCleanup(self.key_patcher.stop)
        self.addCleanup(self.settings_patcher.stop)

    def _fake_factory(self, behavior):
        clients = []

        def create(key, *, attempts):
            client = FakeClient(key, behavior)
            client.sdk_attempts = attempts
            clients.append(client)
            return client

        return clients, create

    def test_single_key_succeeds_and_keeps_existing_sdk_retry_limit(self):
        self.settings.gemini_api_key_2 = None
        clients, factory = self._fake_factory(lambda _key, _kwargs: {"value": "ok"})
        with patch("backend.ai.gemini_client._new_client", side_effect=factory) as new_client:
            result = generate_structured_content("prompt", Payload)
        self.assertEqual(result, {"value": "ok"})
        new_client.assert_called_once_with(self.primary, attempts=2)
        self.assertTrue(clients[0].closed)

    def test_generation_request_preserves_structured_json_configuration(self):
        captured = {}

        def behavior(_key, kwargs):
            captured.update(kwargs)
            return {"value": "ok"}

        _clients, factory = self._fake_factory(behavior)
        with patch("backend.ai.gemini_client._new_client", side_effect=factory):
            self.assertEqual(generate_structured_content("prompt", Payload), {"value": "ok"})
        self.assertEqual(captured["contents"], "prompt")
        self.assertEqual(captured["model"], "model-test")
        self.assertEqual(captured["config"].response_mime_type, "application/json")
        self.assertEqual(
            captured["config"].response_json_schema,
            Payload.model_json_schema(),
        )

    def test_distinct_keys_are_used_in_primary_then_alternate_order(self):
        clients, factory = self._fake_factory(
            lambda key, _kwargs: errors.APIError(503, {"error": {"message": "transient"}})
            if key == self.primary else {"value": "alternate"}
        )
        with patch("backend.ai.gemini_client._new_client", side_effect=factory) as new_client:
            result = generate_structured_content("prompt", Payload)
        self.assertEqual(result, {"value": "alternate"})
        self.assertEqual([call.args[0] for call in new_client.call_args_list], [self.primary, self.secondary])
        self.assertEqual([client.sdk_attempts for client in clients], [1, 1])
        self.assertTrue(all(client.closed for client in clients))

    def test_three_distinct_keys_are_used_in_primary_secondary_third_order(self):
        self.settings.gemini_api_key_3 = self.third
        clients, factory = self._fake_factory(
            lambda key, _kwargs: errors.APIError(503, {"error": {"message": "transient"}})
            if key != self.third else {"value": "third"}
        )
        with patch("backend.ai.gemini_client._new_client", side_effect=factory) as new_client:
            result = generate_structured_content("prompt", Payload)
        self.assertEqual(result, {"value": "third"})
        self.assertEqual(
            [call.args[0] for call in new_client.call_args_list],
            [self.primary, self.secondary, self.third],
        )
        self.assertEqual([client.sdk_attempts for client in clients], [1, 1, 1])

    def test_retryable_failures_exhaust_all_three_keys_before_raising(self):
        self.settings.gemini_api_key_3 = self.third
        clients, factory = self._fake_factory(
            lambda _key, _kwargs: errors.APIError(503, {"error": {"message": "transient"}})
        )
        with patch("backend.ai.gemini_client._new_client", side_effect=factory) as new_client:
            with self.assertRaises(GeminiAPIError) as raised:
                generate_structured_content("prompt", Payload)
        self.assertTrue(raised.exception.fallback_eligible)
        self.assertEqual(
            [call.args[0] for call in new_client.call_args_list],
            [self.primary, self.secondary, self.third],
        )
        self.assertEqual([client.sdk_attempts for client in clients], [1, 1, 1])

    def test_missing_secondary_does_not_block_third_key(self):
        self.settings.gemini_api_key_2 = None
        self.settings.gemini_api_key_3 = self.third
        clients, factory = self._fake_factory(
            lambda key, _kwargs: errors.APIError(503, {"error": {"message": "transient"}})
            if key == self.primary else {"value": "third"}
        )
        with patch("backend.ai.gemini_client._new_client", side_effect=factory) as new_client:
            result = generate_structured_content("prompt", Payload)
        self.assertEqual(result, {"value": "third"})
        self.assertEqual([call.args[0] for call in new_client.call_args_list], [self.primary, self.third])
        self.assertEqual([client.sdk_attempts for client in clients], [1, 1])

    def test_duplicate_third_key_is_not_attempted_twice(self):
        self.settings.gemini_api_key_3 = self.secondary
        clients, factory = self._fake_factory(
            lambda _key, _kwargs: errors.APIError(503, {"error": {"message": "transient"}})
        )
        with patch("backend.ai.gemini_client._new_client", side_effect=factory) as new_client:
            with self.assertRaises(GeminiAPIError):
                generate_structured_content("prompt", Payload)
        self.assertEqual([call.args[0] for call in new_client.call_args_list], [self.primary, self.secondary])
        self.assertEqual(len(clients), 2)

    def test_nonretryable_failure_does_not_attempt_secondary_or_third_key(self):
        self.settings.gemini_api_key_3 = self.third
        clients, factory = self._fake_factory(
            lambda _key, _kwargs: errors.APIError(400, {"error": {"message": "invalid request"}})
        )
        with patch("backend.ai.gemini_client._new_client", side_effect=factory) as new_client:
            with self.assertRaises(GeminiAPIError):
                generate_structured_content("prompt", Payload)
        new_client.assert_called_once_with(self.primary, attempts=1)
        self.assertEqual(len(clients), 1)

    def test_duplicate_keys_are_not_attempted_twice(self):
        self.settings.gemini_api_key_2 = self.primary
        clients, factory = self._fake_factory(
            lambda _key, _kwargs: errors.APIError(503, {"error": {"message": "transient"}})
        )
        with patch("backend.ai.gemini_client._new_client", side_effect=factory) as new_client:
            with self.assertRaises(GeminiAPIError):
                generate_structured_content("prompt", Payload)
        new_client.assert_called_once_with(self.primary, attempts=2)
        self.assertEqual(len(clients), 1)

    def test_transient_server_failure_fails_over_to_alternate(self):
        clients, factory = self._fake_factory(
            lambda key, _kwargs: errors.APIError(503, {"error": {"message": "temporary"}})
            if key == self.primary else {"value": "recovered"}
        )
        with patch("backend.ai.gemini_client._new_client", side_effect=factory) as new_client:
            self.assertEqual(generate_structured_content("prompt", Payload), {"value": "recovered"})
        self.assertEqual([call.args[0] for call in new_client.call_args_list], [self.primary, self.secondary])
        self.assertEqual(sum(client.models.call_count for client in clients), 2)

    def test_timeout_fails_over_with_at_most_one_attempt_per_key(self):
        clients, factory = self._fake_factory(
            lambda key, _kwargs: httpx.ReadTimeout("timeout")
            if key == self.primary else {"value": "recovered"}
        )
        with patch("backend.ai.gemini_client._new_client", side_effect=factory) as new_client:
            self.assertEqual(generate_structured_content("prompt", Payload), {"value": "recovered"})
        self.assertEqual([client.sdk_attempts for client in clients], [1, 1])
        self.assertEqual(new_client.call_count, 2)

    def test_504_advances_to_next_distinct_key(self):
        clients, factory = self._fake_factory(
            lambda key, _kwargs: errors.APIError(504, {"error": {"status": "DEADLINE_EXCEEDED", "message": "deadline"}})
            if key == self.primary else {"value": "recovered"}
        )
        with patch("backend.ai.gemini_client._new_client", side_effect=factory) as new_client:
            self.assertEqual(generate_structured_content("prompt", Payload), {"value": "recovered"})
        self.assertEqual([call.args[0] for call in new_client.call_args_list], [self.primary, self.secondary])
        self.assertEqual([client.sdk_attempts for client in clients], [1, 1])

    def test_401_stops_rotation_and_preserves_safe_attempt_metadata(self):
        self.settings.gemini_api_key_3 = self.third

        def provider_failure(code, status, message, request_id):
            failure = errors.APIError(code, {"error": {"status": status, "message": message}})
            failure.response = SimpleNamespace(headers={"x-goog-request-id": request_id})
            return failure

        clients, factory = self._fake_factory(
            lambda key, _kwargs: provider_failure(504, "DEADLINE_EXCEEDED", "deadline", "req-gem-504")
            if key == self.primary else provider_failure(
                401, "UNAUTHENTICATED", f"denied {self.secondary}", "req-gem-401"
            )
        )
        with patch("backend.ai.gemini_client._new_client", side_effect=factory) as new_client:
            with self.assertRaises(GeminiAPIError) as raised:
                generate_structured_content("prompt", Payload)
        self.assertEqual([call.args[0] for call in new_client.call_args_list], [self.primary, self.secondary])
        attempts = raised.exception.provider_attempts
        self.assertEqual([item["http_status"] for item in attempts], [504, 401])
        self.assertEqual([item["provider_code"] for item in attempts], ["DEADLINE_EXCEEDED", "UNAUTHENTICATED"])
        self.assertEqual([item["retryable"] for item in attempts], [True, False])
        self.assertEqual([item["request_id"] for item in attempts], ["req-gem-504", "req-gem-401"])
        self.assertEqual(attempts[1]["provider_message"], "denied [REDACTED]")
        self.assertTrue(all(self.primary not in str(item) and self.secondary not in str(item) for item in attempts))
        self.assertEqual(len(clients), 2)

    def test_rate_limit_and_quota_status_fail_over(self):
        clients, factory = self._fake_factory(
            lambda key, _kwargs: errors.APIError(429, {"error": {"status": "RESOURCE_EXHAUSTED"}})
            if key == self.primary else {"value": "recovered"}
        )
        with patch("backend.ai.gemini_client._new_client", side_effect=factory):
            self.assertEqual(generate_structured_content("prompt", Payload), {"value": "recovered"})
        self.assertEqual([client.models.call_count for client in clients], [1, 1])

    def test_nonretryable_invalid_request_does_not_use_alternate(self):
        clients, factory = self._fake_factory(
            lambda _key, _kwargs: errors.APIError(400, {"error": {"message": "schema rejected"}})
        )
        with patch("backend.ai.gemini_client._new_client", side_effect=factory) as new_client:
            with self.assertRaises(GeminiAPIError):
                generate_structured_content("prompt", Payload)
        new_client.assert_called_once_with(self.primary, attempts=1)
        self.assertEqual(len(clients), 1)

    def test_all_keys_failing_returns_sanitized_error(self):
        private_detail = "provider detail " + uuid.uuid4().hex
        clients, factory = self._fake_factory(
            lambda _key, _kwargs: errors.APIError(503, {"error": {"message": private_detail}})
        )
        with patch("backend.ai.gemini_client._new_client", side_effect=factory):
            with self.assertRaises(GeminiAPIError) as raised:
                generate_structured_content("prompt", Payload)
        safe_text = str(raised.exception)
        self.assertNotIn(self.primary, safe_text)
        self.assertNotIn(self.secondary, safe_text)
        self.assertNotIn(private_detail, safe_text)
        self.assertIsNone(raised.exception.__cause__)
        self.assertTrue(all(client.closed for client in clients))

    def test_legacy_positional_error_message_is_accepted_but_not_exposed(self):
        private_detail = "provider detail must remain private"
        error = GeminiAPIError(private_detail)
        self.assertEqual(str(error), "")
        self.assertFalse(error.fallback_eligible)

    def test_concurrent_requests_keep_each_attempt_on_its_own_client(self):
        both_primary_started = threading.Barrier(2)
        clients = []
        clients_lock = threading.Lock()

        def create(key, *, attempts):
            def behavior(client_key, kwargs):
                if client_key == self.primary:
                    both_primary_started.wait(timeout=5)
                    if kwargs["contents"] == "fail over":
                        return errors.APIError(503, {"error": {"message": "temporary"}})
                return {"value": "primary" if client_key == self.primary else "alternate"}

            client = FakeClient(key, behavior)
            client.sdk_attempts = attempts
            with clients_lock:
                clients.append(client)
            return client

        with patch("backend.ai.gemini_client._new_client", side_effect=create):
            with ThreadPoolExecutor(max_workers=2) as pool:
                alternate_future = pool.submit(generate_structured_content, "fail over", Payload)
                primary_future = pool.submit(generate_structured_content, "stay primary", Payload)
                alternate_result = alternate_future.result(timeout=10)
                primary_result = primary_future.result(timeout=10)

        self.assertEqual(alternate_result, {"value": "alternate"})
        self.assertEqual(primary_result, {"value": "primary"})
        self.assertEqual(len(clients), 3)
        self.assertTrue(all(client.closed for client in clients))

    def test_missing_or_blank_primary_key_is_a_safe_configuration_error(self):
        with patch("backend.ai.gemini_client.require_gemini_api_key", side_effect=RuntimeError("missing")):
            with self.assertRaises(GeminiConfigurationError):
                generate_structured_content("prompt", Payload)


class GeminiSettingsTests(unittest.TestCase):
    def _settings_for(self, values):
        with patch("backend.config.settings.load_dotenv", return_value=False), patch.dict(os.environ, values, clear=True):
            settings_module.get_settings.cache_clear()
            try:
                settings = settings_module.get_settings()
                return settings.gemini_api_key, settings.gemini_api_key_2, settings.gemini_api_key_3
            finally:
                settings_module.get_settings.cache_clear()

    def test_one_key_configuration_remains_supported(self):
        primary = "fake-primary-" + uuid.uuid4().hex
        self.assertEqual(self._settings_for({"GEMINI_API_KEY": primary}), (primary, None, None))

    def test_two_distinct_keys_are_loaded_and_whitespace_is_trimmed(self):
        primary = "fake-primary-" + uuid.uuid4().hex
        secondary = "fake-secondary-" + uuid.uuid4().hex
        self.assertEqual(
            self._settings_for({"GEMINI_API_KEY": f" {primary} ", "GEMINI_API_KEY_2": f" {secondary} "}),
            (primary, secondary, None),
        )

    def test_three_keys_are_loaded_and_whitespace_is_trimmed(self):
        primary = "fake-primary-" + uuid.uuid4().hex
        secondary = "fake-secondary-" + uuid.uuid4().hex
        third = "fake-third-" + uuid.uuid4().hex
        self.assertEqual(
            self._settings_for({
                "GEMINI_API_KEY": f" {primary} ",
                "GEMINI_API_KEY_2": f" {secondary} ",
                "GEMINI_API_KEY_3": f" {third} ",
            }),
            (primary, secondary, third),
        )

    def test_blank_third_key_is_ignored(self):
        primary = "fake-primary-" + uuid.uuid4().hex
        self.assertEqual(
            self._settings_for({"GEMINI_API_KEY": primary, "GEMINI_API_KEY_3": "  "}),
            (primary, None, None),
        )

    def test_blank_secondary_key_is_ignored(self):
        primary = "fake-primary-" + uuid.uuid4().hex
        self.assertEqual(
            self._settings_for({"GEMINI_API_KEY": primary, "GEMINI_API_KEY_2": "  "}),
            (primary, None, None),
        )

    def test_settings_repr_never_contains_configured_keys(self):
        primary = "fake-primary-" + uuid.uuid4().hex
        secondary = "fake-secondary-" + uuid.uuid4().hex
        with patch("backend.config.settings.load_dotenv", return_value=False), patch.dict(
                os.environ,
                {
                    "GEMINI_API_KEY": primary,
                    "GEMINI_API_KEY_2": secondary,
                    "GEMINI_API_KEY_3": "fake-third-" + uuid.uuid4().hex,
                },
                clear=True,
        ):
            settings_module.get_settings.cache_clear()
            try:
                rendered = repr(settings_module.get_settings())
            finally:
                settings_module.get_settings.cache_clear()
        self.assertNotIn(primary, rendered)
        self.assertNotIn(secondary, rendered)

    def test_groq_settings_are_separate_configurable_and_hidden_from_repr(self):
        groq_key = "fake-groq-credential-" + uuid.uuid4().hex
        with patch("backend.config.settings.load_dotenv", return_value=False), patch.dict(
            os.environ,
            {
                "GEMINI_API_KEY": "fake-gemini-primary",
                "GROQ_API_KEY": f" {groq_key} ",
                "GROQ_MODEL": "openai/gpt-oss-120b-test",
                "GROQ_BASE_URL": "https://groq.example/openai/v1/",
            },
            clear=True,
        ):
            settings_module.get_settings.cache_clear()
            try:
                settings = settings_module.get_settings()
                self.assertEqual(settings.gemini_api_key, "fake-gemini-primary")
                self.assertEqual(settings.groq_api_key, groq_key)
                self.assertEqual(settings.groq_model, "openai/gpt-oss-120b-test")
                self.assertEqual(settings.groq_base_url, "https://groq.example/openai/v1")
                self.assertNotIn(groq_key, repr(settings))
            finally:
                settings_module.get_settings.cache_clear()


if __name__ == "__main__":
    unittest.main()
