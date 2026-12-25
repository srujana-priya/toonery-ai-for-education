import unittest
from types import SimpleNamespace
from unittest.mock import patch

from pydantic import BaseModel, ConfigDict

from backend.ai.gemini_client import generate_structured_content


class StrictPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    ok: bool


class GeminiSchemaCompatibilityTests(unittest.TestCase):
    def test_pydantic_json_schema_is_sent_via_json_schema_field(self):
        class FakeModels:
            kwargs = None

            def generate_content(self, **kwargs):
                self.kwargs = kwargs
                return SimpleNamespace(text='{"ok": true}')

        class FakeClient:
            def __init__(self):
                self.models = FakeModels()
                self.closed = False

            def close(self):
                self.closed = True

        client = FakeClient()
        with patch("backend.ai.gemini_client.require_gemini_api_key", return_value="unit-test-only"), \
             patch("backend.ai.gemini_client.get_settings", return_value=SimpleNamespace(gemini_model="model-test")), \
             patch("backend.ai.gemini_client._new_client", return_value=client):
            result = generate_structured_content("safe test prompt", StrictPayload)

        config = client.models.kwargs["config"]
        self.assertEqual(result, {"ok": True})
        self.assertIsNone(config.response_schema)
        self.assertEqual(config.response_json_schema, StrictPayload.model_json_schema())
        self.assertFalse(config.response_json_schema["additionalProperties"])
        self.assertTrue(client.closed)


if __name__ == "__main__":
    unittest.main()
