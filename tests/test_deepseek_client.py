import io
import json
import os
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from services.deepseek_client import DeepSeekClient, DeepSeekConfig, DeepSeekError


class DeepSeekClientTests(unittest.TestCase):
    def setUp(self):
        self.config = DeepSeekConfig(api_key="top-secret", model="future-model", timeout=12, max_tokens=77)
        self.client = DeepSeekClient(self.config)
        self.messages = [{"role": "user", "content": "你好"}]

    @staticmethod
    def response(*, content="完成", finish_reason="stop", model="future-model", usage=None):
        return io.BytesIO(json.dumps({
            "choices": [{"message": {"role": "assistant", "content": content}, "finish_reason": finish_reason}],
            "model": model,
            "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5} if usage is None else usage,
        }).encode("utf-8"))

    def test_complete_sends_authenticated_nonthinking_request_and_returns_result(self):
        with patch("services.deepseek_client.urlopen", return_value=self.response()) as open_url:
            result = self.client.complete(self.messages, json_output=True, max_tokens=25)

        request = open_url.call_args.args[0]
        payload = json.loads(request.data)
        self.assertEqual(request.full_url, "https://api.deepseek.com/chat/completions")
        self.assertEqual(request.get_header("Authorization"), "Bearer top-secret")
        self.assertEqual(request.get_header("Content-type"), "application/json")
        self.assertEqual(open_url.call_args.kwargs["timeout"], 12)
        self.assertEqual(payload, {
            "model": "future-model", "messages": self.messages, "stream": False,
            "thinking": {"type": "disabled"}, "max_tokens": 25,
            "response_format": {"type": "json_object"},
        })
        self.assertEqual(result, {"content": "完成", "model": "future-model", "usage": {
            "prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5,
        }})

    def test_default_token_limit_and_plain_text_request(self):
        with patch("services.deepseek_client.urlopen", return_value=self.response()) as open_url:
            self.client.complete(self.messages)
        payload = json.loads(open_url.call_args.args[0].data)
        self.assertEqual(payload["max_tokens"], 77)
        self.assertNotIn("response_format", payload)

    def test_test_connection_returns_reported_model(self):
        with patch("services.deepseek_client.urlopen", return_value=self.response(model="reported-model")) as open_url:
            self.assertEqual(self.client.test_connection(), "reported-model")
        payload = json.loads(open_url.call_args.args[0].data)
        self.assertEqual(payload["max_tokens"], 32)
        self.assertEqual(payload["messages"][0]["role"], "user")

    def test_config_reads_only_key_and_model_from_environment(self):
        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": " env-key ", "DEEPSEEK_MODEL": "v-next", "DEEPSEEK_TIMEOUT": "1"}):
            config = DeepSeekConfig.from_environment()
        self.assertEqual((config.api_key, config.model, config.timeout), ("env-key", "v-next", 60.0))
        self.assertNotIn("env-key", repr(config))

    def test_missing_key_and_invalid_configuration_fail_before_network(self):
        for config in [
            DeepSeekConfig(api_key=""), DeepSeekConfig(api_key="key", model=" "),
            DeepSeekConfig(api_key="key", timeout=0), DeepSeekConfig(api_key="key", max_tokens=0),
        ]:
            with self.subTest(config=repr(config)), patch("services.deepseek_client.urlopen") as open_url:
                with self.assertRaises(DeepSeekError) as caught:
                    DeepSeekClient(config).complete(self.messages)
                self.assertIn("请", str(caught.exception))
                open_url.assert_not_called()

    def test_invalid_override_fails_before_network(self):
        with patch("services.deepseek_client.urlopen") as open_url:
            with self.assertRaises(DeepSeekError):
                self.client.complete(self.messages, max_tokens=-1)
            open_url.assert_not_called()

    def test_header_unsafe_keys_are_rejected_without_exposure_or_network(self):
        for key in ("sk-part\nsecret", "sk-part\tsecret", "sk-密钥", "sk-part secret"):
            with self.subTest(key=repr(key)), patch("services.deepseek_client.urlopen") as open_url:
                with self.assertRaises(DeepSeekError) as caught:
                    DeepSeekClient(DeepSeekConfig(api_key=key)).complete(self.messages)
                self.assertIn("密钥", str(caught.exception))
                self.assertNotIn(key, str(caught.exception))
                self.assertIsNone(caught.exception.__cause__)
                open_url.assert_not_called()

    def test_http_errors_have_safe_chinese_messages_and_no_retry(self):
        for status, expected in [(401, "密钥"), (402, "余额"), (429, "频繁"), (503, "服务"), (418, "请求")]:
            with self.subTest(status=status):
                error = HTTPError("https://api.deepseek.com/chat/completions?key=top-secret", status,
                                  "top-secret", {}, io.BytesIO(b'top-secret'))
                with patch("services.deepseek_client.urlopen", side_effect=error) as open_url:
                    with self.assertRaises(DeepSeekError) as caught:
                        self.client.complete(self.messages)
                self.assertIn(expected, str(caught.exception))
                self.assertNotIn("top-secret", str(caught.exception))
                self.assertIsNone(caught.exception.__cause__)
                self.assertEqual(open_url.call_count, 1)

    def test_network_error_does_not_leak_credentials(self):
        with patch("services.deepseek_client.urlopen", side_effect=URLError("top-secret")):
            with self.assertRaises(DeepSeekError) as caught:
                self.client.complete(self.messages)
        self.assertIn("网络", str(caught.exception))
        self.assertNotIn("top-secret", str(caught.exception))
        self.assertIsNone(caught.exception.__cause__)

    def test_malformed_and_incomplete_responses_are_rejected(self):
        bodies = [b"not-json", b"{}", b'{"choices": []}',
                  b'{"choices": [{"message": {"content": ""}, "finish_reason": "stop"}]}']
        for body in bodies:
            with self.subTest(body=body), patch("services.deepseek_client.urlopen", return_value=io.BytesIO(body)):
                with self.assertRaises(DeepSeekError) as caught:
                    self.client.complete(self.messages)
                self.assertNotIn("top-secret", str(caught.exception))

    def test_nonstop_finish_reason_rejects_even_nonempty_content(self):
        for reason in ("length", "content_filter", "tool_calls"):
            with self.subTest(reason=reason), patch("services.deepseek_client.urlopen", return_value=self.response(finish_reason=reason)):
                with self.assertRaises(DeepSeekError) as caught:
                    self.client.complete(self.messages)
                self.assertIn("完整", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
