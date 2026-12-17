"""Offline tests. Never call a live provider."""

import json
import unittest
from unittest.mock import patch

import provider


class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.https = self.enterContext(patch("provider.HTTPSConnection"))
        self.conn = self.https.return_value
        self.response = self.conn.getresponse.return_value
        self.response.status = 200
        self.messages = [{"role": "user", "content": "Строки передачи значения"}]
        self.data = {
            "id": "test-call", "provider": "example", "model": "actual", "created": 123,
            "usage": {"prompt_tokens": 70, "completion_tokens": 9},
            "choices": [{"finish_reason": "stop", "message": {"content": '{"lines":[4,8]}'}}],
        }
        self.response.read.side_effect = lambda: json.dumps(self.data).encode()

    def call(self):
        return provider.openrouter("requested", self.messages, "dummy-key")

    def test_request_and_response(self):
        result = self.call()
        self.https.assert_called_once_with("openrouter.ai", timeout=provider.TIMEOUT_SECONDS)
        self.conn.request.assert_called_once()
        args, kwargs = self.conn.request.call_args
        self.assertEqual(args, ("POST", "/api/v1/chat/completions"))
        payload = json.loads(kwargs["body"])
        self.assertEqual(payload["messages"], self.messages)
        self.assertEqual(payload["model"], "requested")
        self.assertEqual(payload["temperature"], 0)
        self.assertTrue(payload["provider"]["require_parameters"])
        self.assertTrue(payload["response_format"]["json_schema"]["strict"])
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer dummy-key")
        self.assertNotIn(b"dummy-key", kwargs["body"])
        self.assertGreaterEqual(result.pop("latency_ms"), 0)
        self.assertEqual(result, {
            "lines": [4, 8], "model": "actual", "provider": "example", "created": 123,
            "usage": self.data["usage"], "request_id": "test-call",
        })
        self.conn.close.assert_called_once()

    def test_valid_abstention(self):
        self.data["choices"][0]["message"]["content"] = '{"lines":[]}'
        self.assertEqual(self.call()["lines"], [])

    def test_no_request_for_empty_arguments(self):
        for args in [("", self.messages, "key"), ("m", [], "key"), ("m", self.messages, " ")]:
            with self.assertRaises(RuntimeError):
                provider.openrouter(*args)
        self.https.assert_not_called()

    def test_errors_are_sanitized_and_not_retried(self):
        self.response.status = 429
        with self.assertRaisesRegex(RuntimeError, "^OpenRouter HTTP 429$"):
            self.call()
        self.response.read.assert_not_called()
        self.conn.request.assert_called_once()
        self.conn.request.side_effect = TimeoutError("dummy-key")
        with self.assertRaisesRegex(RuntimeError, "^OpenRouter request timed out$"):
            self.call()
        self.assertEqual(self.conn.request.call_count, 2)
        self.assertEqual(self.conn.close.call_count, 2)

    def test_invalid_predictions_and_truncation_are_not_abstentions(self):
        choice = self.data["choices"][0]
        for content in ('dummy-key', '{}', '{"lines":[0]}', '{"lines":[true]}',
                        '{"lines":["2"]}', '{"lines":[1.5]}', '{"lines":[],"extra":2}'):
            with self.subTest(content=content), self.assertRaisesRegex(RuntimeError, "^Invalid or incomplete OpenRouter response$"):
                choice["message"]["content"] = content
                self.call()
        choice["message"]["content"] = '{"lines":[]}'
        choice["finish_reason"] = "length"
        with self.assertRaises(RuntimeError):
            self.call()
