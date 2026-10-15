"""Native tool protocol tests. All HTTP requests are mocked."""

import copy
import io
import json
import unittest
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import HTTPError, URLError
from unittest.mock import patch

from services.deepseek_client import DeepSeekClient, DeepSeekConfig, DeepSeekError


class NativeToolProtocolTests(unittest.TestCase):
    def setUp(self):
        self.client = DeepSeekClient(DeepSeekConfig(api_key="test-only-secret", model="configured-model"))
        self.messages = [{"role": "user", "content": "查询两次"}]
        self.tools = [{"type": "function", "function": {
            "name": "query_data", "description": "只读查询", "parameters": {
                "type": "object", "properties": {"dataset": {"type": "string", "minLength": 1}},
                "required": ["dataset"], "additionalProperties": False,
            },
        }}]

    @staticmethod
    def call(call_id="call-1", arguments='{"dataset":"public"}', name="query_data"):
        return {"id": call_id, "type": "function", "function": {"name": name, "arguments": arguments}}

    @staticmethod
    def response(message, *, reason="tool_calls", model="reported-model", usage=None):
        return io.BytesIO(json.dumps({
            "id": "request-mock", "choices": [{"message": message, "finish_reason": reason}],
            "model": model, "usage": {"total_tokens": 9} if usage is None else usage,
        }).encode("utf-8"))

    def complete_tools(self, messages=None, tools=None, **kwargs):
        method = getattr(self.client, "complete_tools", None)
        self.assertTrue(callable(method), "DeepSeekClient.complete_tools must support native tool calls")
        return method(self.messages if messages is None else messages,
                      self.tools if tools is None else tools, **kwargs)

    def test_null_content_multiple_calls_preserve_real_assistant_message(self):
        message = {"role": "assistant", "content": None, "tool_calls": [self.call(), self.call("call-2")],
                   "reasoning_content": None}
        with patch("services.deepseek_client.urlopen", return_value=self.response(message)) as network:
            result = self.complete_tools(max_tokens=123)
        payload = json.loads(network.call_args.args[0].data)
        self.assertEqual(payload, {
            "model": "configured-model", "messages": self.messages, "stream": False,
            "thinking": {"type": "disabled"}, "max_tokens": 123, "tools": self.tools,
        })
        self.assertEqual(result["raw_message"], message)
        self.assertIsNone(result["content"])
        self.assertEqual(result["tool_calls"], message["tool_calls"])
        self.assertEqual((result["model"], result["request_id"], result["usage"]),
                         ("reported-model", "request-mock", {"total_tokens": 9}))

    def test_raw_assistant_and_each_paired_tool_result_are_sent_unchanged(self):
        message = {"role": "assistant", "content": None,
                   "tool_calls": [self.call(arguments=' { "dataset" : "public" } '), self.call("call-2")]}
        history = self.messages + [message,
            {"role": "tool", "tool_call_id": "call-2", "content": '{"ok":true}'},
            {"role": "tool", "tool_call_id": "call-1", "content": '{"ok":false}'},
        ]
        original = copy.deepcopy(history)
        with patch("services.deepseek_client.urlopen", return_value=self.response(
                {"role": "assistant", "content": "完成"}, reason="stop")) as network:
            result = self.complete_tools(history)
        self.assertEqual(json.loads(network.call_args.args[0].data)["messages"], original)
        self.assertEqual(history, original)
        self.assertEqual(result["tool_calls"], [])
        self.assertEqual(result["content"], "完成")

    def test_missing_or_wrong_duplicate_or_interrupted_tool_pair_is_rejected_before_network(self):
        assistant = {"role": "assistant", "content": None, "tool_calls": [self.call(), self.call("call-2")]}
        good = {"role": "tool", "tool_call_id": "call-1", "content": "ok"}
        invalid = [
            self.messages + [assistant], self.messages + [assistant, good],
            self.messages + [assistant, {**good, "tool_call_id": "other"}],
            self.messages + [assistant, good, good], self.messages + [good],
            self.messages + [assistant, {"role": "user", "content": "skip"}],
        ]
        for history in invalid:
            with self.subTest(history=history), patch("services.deepseek_client.urlopen") as network:
                with self.assertRaises(DeepSeekError):
                    self.complete_tools(history)
                network.assert_not_called()

    def test_invalid_json_missing_argument_unknown_tool_and_invalid_type_are_rejected(self):
        for call in [self.call(arguments="not-json"), self.call(arguments="{}"),
                     self.call(arguments='{"dataset":3}'), self.call(name="invented"),
                     self.call(arguments='{"dataset":"public","extra":1}'),
                     self.call(arguments='{"dataset":"a","dataset":"b"}'),
                     self.call(arguments='{"dataset":NaN}'), self.call(arguments="[]")]:
            with self.subTest(call=call), patch("services.deepseek_client.urlopen", return_value=self.response(
                    {"role": "assistant", "content": None, "tool_calls": [call]})):
                with self.assertRaises(DeepSeekError) as caught:
                    self.complete_tools()
                self.assertNotIn("test-only-secret", str(caught.exception))

    def test_incomplete_or_inconsistent_finish_reasons_are_rejected(self):
        for reason, message in [
            ("length", {"role": "assistant", "content": "partial", "tool_calls": [self.call()]}),
            ("content_filter", {"role": "assistant", "content": "partial"}),
            ("stop", {"role": "assistant", "content": "partial", "tool_calls": [self.call()]}),
            ("tool_calls", {"role": "assistant", "content": "partial"}),
            ("stop", {"role": "assistant", "content": None}),
        ]:
            with self.subTest(reason=reason), patch("services.deepseek_client.urlopen", return_value=self.response(message, reason=reason)):
                with self.assertRaises(DeepSeekError):
                    self.complete_tools()

    def test_limits_and_invalid_schemas_fail_before_network(self):
        for tools, tokens in [
            (self.tools, 2049), (self.tools, True),
            ([{**self.tools[0], "function": {**self.tools[0]["function"], "strict": True}}], 100),
            ([{**self.tools[0], "function": {**self.tools[0]["function"], "parameters": {
                "type": "object", "properties": {"dataset": {"type": "string", "format": "uri"}},
            }}}], 100),
            (self.tools * 2, 100),
        ]:
            with self.subTest(tools=tools, tokens=tokens), patch("services.deepseek_client.urlopen") as network:
                with self.assertRaises(DeepSeekError):
                    self.complete_tools(tools=tools, max_tokens=tokens)
                network.assert_not_called()

    def test_too_many_or_duplicate_returned_calls_are_rejected(self):
        for calls in [[self.call(), self.call()], [self.call(f"call-{i}") for i in range(21)]]:
            with self.subTest(count=len(calls)), patch("services.deepseek_client.urlopen", return_value=self.response(
                    {"role": "assistant", "content": None, "tool_calls": calls})):
                with self.assertRaises(DeepSeekError):
                    self.complete_tools()


class ModelContractsTests(unittest.TestCase):
    def contracts(self):
        try:
            from services.mas import contracts
        except ImportError:
            self.fail("MAS model contracts must be implemented")
        return contracts

    def test_contracts_carry_native_messages_and_tool_result_data(self):
        contracts = self.contracts()
        call = contracts.ToolCall("c1", "query_data", {"dataset": "public"})
        raw = {"role": "assistant", "content": None, "tool_calls": []}
        reply = contracts.ModelReply(None, [call], {"total_tokens": 1}, "configured-model", raw)
        self.assertIs(reply.raw_message, raw)
        result = contracts.ToolResult(True, {"count": 10})
        self.assertEqual(result.artifacts, [])
        self.assertIsNone(result.error)
        self.assertEqual(call.arguments, {"dataset": "public"})

    def test_schema_checks_nested_required_types_bounds_and_unknown_fields(self):
        c = self.contracts()
        schema = {"type": "object", "properties": {
            "count": {"type": "integer", "minimum": 1, "maximum": 3},
            "items": {"type": "array", "items": {"type": "object", "properties": {
                "label": {"type": ["string", "null"], "maxLength": 5}},
                "required": ["label"], "additionalProperties": False}, "minItems": 1, "maxItems": 2},
            "mode": {"enum": ["read", "describe"]},
        }, "required": ["count", "items"], "additionalProperties": False}
        c.validate_arguments(schema, {"count": 2, "items": [{"label": None}], "mode": "read"})
        for value in [{"count": True, "items": [{"label": None}]},
                      {"count": 4, "items": [{"label": None}]},
                      {"count": 2, "items": [{}]}, {"count": 2, "items": []},
                      {"count": 2, "items": [{"label": "abcdef"}]},
                      {"count": 2, "items": [{"label": None}], "extra": 1}]:
            with self.subTest(value=value), self.assertRaises(c.ToolValidationError):
                c.validate_arguments(schema, value)

    def test_schema_rejects_unsupported_keywords_and_invalid_definitions(self):
        c = self.contracts()
        for schema in [{"type": "object", "$ref": "https://invalid"},
                       {"type": "object", "required": ["missing"], "properties": {}},
                       {"type": "object", "properties": {"a": {"type": "number", "minimum": True}}},
                       {"type": "object", "properties": {"a": {"type": "unknown"}}}]:
            with self.subTest(schema=schema), self.assertRaises(c.ToolValidationError):
                c.validate_schema(schema)

    def test_review_acceptance_requires_boolean_acceptance_and_finite_high_confidence(self):
        c = self.contracts()
        self.assertTrue(c.StepReview(True, 0.8, "符合").approved)
        self.assertFalse(c.StepReview(True, 0.79, "再检查").approved)
        self.assertFalse(c.StepReview(False, 1.0, "拒绝").approved)
        for accepted, confidence in [(1, 0.9), (True, True), (True, -0.1), (True, 1.1), (True, float("nan"))]:
            with self.subTest(accepted=accepted, confidence=confidence), self.assertRaises(ValueError):
                c.StepReview(accepted, confidence, "invalid")
        with self.assertRaises(ValueError):
            c.StepReview.from_dict({"accepted": True, "confidence": 0.9, "feedback": "ok", "extra": 1})

    def test_proposal_has_strict_next_action_and_dictionary_parameters(self):
        c = self.contracts()
        values = {"title": "查询", "member": "sql", "tool_name": "query_data", "arguments": {},
                  "expected_result": "记录", "rationale_summary": "需要数据", "next_action": "continue"}
        self.assertEqual(c.StepProposal.from_dict(values).member, "sql")
        for update in [{"next_action": "execute"}, {"arguments": []}, {"extra": "ignored"}]:
            with self.subTest(update=update), self.assertRaises(ValueError):
                c.StepProposal.from_dict({**values, **update})


class AgentModelAdapterTests(unittest.TestCase):
    setUp = NativeToolProtocolTests.setUp
    call = staticmethod(NativeToolProtocolTests.call)
    response = staticmethod(NativeToolProtocolTests.response)
    def adapter(self):
        try:
            from services.mas.model_client import DeepSeekAgentModel
        except ImportError:
            self.fail("DeepSeekAgentModel must implement the shared model reply contract")
        return DeepSeekAgentModel(self.client, max_tokens=144)

    def test_reply_parses_calls_but_retains_untouched_raw_message(self):
        raw = {"role": "assistant", "content": None, "tool_calls": [self.call(), self.call("call-2")]}
        with patch("services.deepseek_client.urlopen", return_value=self.response(raw)) as network:
            reply = self.adapter().reply("sql", self.messages, self.tools)
        self.assertEqual(reply.raw_message, raw)
        self.assertEqual([(c.id, c.name, c.arguments) for c in reply.tool_calls], [
            ("call-1", "query_data", {"dataset": "public"}), ("call-2", "query_data", {"dataset": "public"})])
        self.assertEqual(reply.usage, {"total_tokens": 9})
        self.assertEqual(json.loads(network.call_args.args[0].data)["max_tokens"], 144)

    def test_role_is_explicit_and_unknown_role_rejected_before_network(self):
        model = self.adapter()
        with patch("services.deepseek_client.urlopen") as network:
            with self.assertRaises(ValueError):
                model.reply("administrator", self.messages, self.tools)
            network.assert_not_called()

    def test_protocol_is_structural_and_adapter_does_not_insert_role_prompts(self):
        model = self.adapter()
        from services.mas.model_client import AgentModel
        self.assertIsInstance(model, AgentModel)
        raw = {"role": "assistant", "content": "结果"}
        for role in ("leader", "reasoning", "sql", "analysis", "visualization", "document"):
            with self.subTest(role=role), patch("services.deepseek_client.urlopen", return_value=self.response(raw, reason="stop")) as network:
                reply = model.reply(role, self.messages, [])
            self.assertEqual(reply.raw_message, raw)
            self.assertEqual(json.loads(network.call_args.args[0].data)["messages"], self.messages)


class AcceptanceBudgetTests(unittest.TestCase):
    def budget(self, path, **kwargs):
        from services import deepseek_client
        cls = getattr(deepseek_client, "LiveAcceptanceBudget", None)
        self.assertTrue(callable(cls), "Persisted acceptance budget must count every HTTP attempt")
        return cls(path, **kwargs)

    def client(self, budget):
        return DeepSeekClient(DeepSeekConfig(api_key="test-only-secret", model="configured-model"), request_budget=budget)

    def test_text_tool_and_connection_requests_share_persisted_budget_after_reopen(self):
        messages = [{"role": "user", "content": "public"}]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "live-budget.sqlite3"
            first = self.budget(path, max_http_calls=3)
            client = self.client(first)
            with patch("services.deepseek_client.urlopen", side_effect=lambda *a, **k: NativeToolProtocolTests.response(
                    {"role": "assistant", "content": "ok"}, reason="stop")):
                self.assertEqual(client.test_connection(), "reported-model")
                client.complete(messages)
                self.assertEqual(first.used, 2)
                reopened = self.budget(path, max_http_calls=3)
                client = self.client(reopened)
                client.complete_tools(messages, [])
                self.assertEqual(reopened.used, 3)
            with patch("services.deepseek_client.urlopen") as network:
                with self.assertRaises(DeepSeekError):
                    self.client(self.budget(path, max_http_calls=3)).test_connection()
                network.assert_not_called()

    def test_each_failed_attempt_is_counted_and_never_automatically_retried(self):
        with tempfile.TemporaryDirectory() as directory:
            budget = self.budget(Path(directory) / "budget.sqlite3", max_http_calls=3)
            for error in [HTTPError("https://api.deepseek.com", 429, "test-only-secret", {}, None),
                          TimeoutError("test-only-secret"), URLError("test-only-secret")]:
                with self.subTest(error=type(error).__name__), patch("services.deepseek_client.urlopen", side_effect=error) as network:
                    with self.assertRaises(DeepSeekError) as caught:
                        self.client(budget).test_connection()
                    self.assertNotIn("test-only-secret", str(caught.exception))
                    self.assertIsNone(caught.exception.__cause__)
                    self.assertEqual(network.call_count, 1)
            self.assertEqual(budget.used, 3)

    def test_validation_does_not_consume_budget_and_no_restart_can_expand_it(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "budget.sqlite3"
            budget = self.budget(path, max_http_calls=2)
            with patch("services.deepseek_client.urlopen") as network:
                with self.assertRaises(DeepSeekError):
                    self.client(budget).complete([{"role": "user", "content": "ok"}], max_tokens=2049)
                with self.assertRaises(DeepSeekError):
                    self.client(budget).complete_tools([], [])
                network.assert_not_called()
            self.assertEqual(budget.used, 0)
            with self.assertRaises(DeepSeekError):
                self.budget(path, max_http_calls=3)

    def test_concurrent_reservations_do_not_overspend(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "budget.sqlite3"
            self.budget(path, max_http_calls=3)
            def reserve(_):
                try:
                    self.budget(path, max_http_calls=3).reserve(32)
                    return True
                except DeepSeekError:
                    return False
            with ThreadPoolExecutor(max_workers=8) as pool:
                self.assertEqual(sum(pool.map(reserve, range(12))), 3)
            self.assertEqual(self.budget(path, max_http_calls=3).used, 3)


class ProtocolBoundaryTests(unittest.TestCase):
    setUp = NativeToolProtocolTests.setUp
    call = staticmethod(NativeToolProtocolTests.call)
    response = staticmethod(NativeToolProtocolTests.response)
    complete_tools = NativeToolProtocolTests.complete_tools
    def test_http_429_and_timeout_are_safe_single_attempts(self):
        for error in [HTTPError("https://api.deepseek.com?secret=test-only-secret", 429, "test-only-secret", {}, None),
                      TimeoutError("test-only-secret")]:
            with self.subTest(error=type(error).__name__), patch("services.deepseek_client.urlopen", side_effect=error) as network:
                with self.assertRaises(DeepSeekError) as caught:
                    self.complete_tools()
                self.assertNotIn("test-only-secret", str(caught.exception))
                self.assertIsNone(caught.exception.__cause__)
                self.assertEqual(network.call_count, 1)

    def test_malformed_roles_and_finish_reasons_raise_safe_client_errors(self):
        with patch("services.deepseek_client.urlopen") as network:
            with self.assertRaises(DeepSeekError):
                self.complete_tools([{"role": [], "content": "ok"}])
            network.assert_not_called()
        for message, reason in [({"role": "assistant", "content": "ok"}, []),
                                ({"role": "assistant", "content": "ok", "tool_calls": None}, "stop")]:
            with self.subTest(message=message, reason=reason), patch("services.deepseek_client.urlopen", return_value=self.response(message, reason=reason)):
                with self.assertRaises(DeepSeekError):
                    self.complete_tools()

    def test_oversized_arguments_request_and_response_are_rejected(self):
        call = self.call(arguments=json.dumps({"dataset": "x" * (64 * 1024)}))
        with patch("services.deepseek_client.urlopen", return_value=self.response(
                {"role": "assistant", "content": None, "tool_calls": [call]})):
            with self.assertRaises(DeepSeekError):
                self.complete_tools()
        with patch("services.deepseek_client.urlopen") as network:
            with self.assertRaises(DeepSeekError):
                self.complete_tools([{"role": "user", "content": "x" * (1024 * 1024)}])
            network.assert_not_called()
        with patch("services.deepseek_client.urlopen", return_value=io.BytesIO(b"x" * (4 * 1024 * 1024 + 1))):
            with self.assertRaises(DeepSeekError):
                self.complete_tools()

    def test_nonfinite_or_duplicate_json_response_and_malformed_usage_rejected(self):
        for body in [b'{"choices":[{"message":{"role":"assistant","content":"ok"},"finish_reason":"stop"}], "usage":{"total_tokens":NaN}}',
                     b'{"choices": [], "choices": [{"message":{"role":"assistant","content":"ok"},"finish_reason":"stop"}]}']:
            with self.subTest(body=body), patch("services.deepseek_client.urlopen", return_value=io.BytesIO(body)):
                with self.assertRaises(DeepSeekError):
                    self.complete_tools()
        for usage in [[], "bad", None]:
            response = self.response({"role": "assistant", "content": "ok"}, reason="stop")
            data = json.loads(response.getvalue())
            data["usage"] = usage
            with self.subTest(usage=usage), patch("services.deepseek_client.urlopen", return_value=io.BytesIO(json.dumps(data).encode())):
                with self.assertRaises(DeepSeekError):
                    self.complete_tools()

    def test_schema_defaults_not_applied_and_no_argument_tools_require_empty_object(self):
        tools = [{"type": "function", "function": {"name": "ping"}}]
        with patch("services.deepseek_client.urlopen", return_value=self.response({"role": "assistant", "content": None,
                 "tool_calls": [self.call(name="ping", arguments="{}")]})):
            self.assertEqual(self.complete_tools(tools=tools)["tool_calls"][0]["function"]["arguments"], "{}")
        with patch("services.deepseek_client.urlopen", return_value=self.response({"role": "assistant", "content": None,
                 "tool_calls": [self.call(name="ping", arguments='{"extra":1}')]})):
            with self.assertRaises(DeepSeekError):
                self.complete_tools(tools=tools)


class AdditionalContractBoundaryTests(unittest.TestCase):
    contracts = ModelContractsTests.contracts
    def test_arguments_are_strict_json_at_every_depth(self):
        c = self.contracts()
        for arguments in [{"extra": {1: "not-json-key"}}, {"extra": (1, 2)},
                          {"extra": float("nan")}, {"extra": float("inf")}]:
            with self.subTest(arguments=arguments), self.assertRaises(c.ToolValidationError):
                c.validate_arguments({"type": "object"}, arguments)
        arguments = {}
        for _ in range(18):
            arguments = {"extra": arguments}
        with self.assertRaises(c.ToolValidationError):
            c.validate_arguments({"type": "object"}, arguments)

    def test_union_enum_const_and_exclusive_bounds_have_json_semantics(self):
        c = self.contracts()
        schema = {"type": "object", "properties": {
            "number": {"type": "number", "exclusiveMinimum": 0, "exclusiveMaximum": 5},
            "choice": {"anyOf": [{"const": "a"}, {"type": "null"}]},
            "exact": {"enum": [1]},
            "unique": {"oneOf": [{"type": "integer"}, {"type": "string"}]},
        }, "additionalProperties": False}
        c.validate_arguments(schema, {"number": 2, "choice": None, "exact": 1, "unique": "text"})
        for arguments in [{"number": 0}, {"number": 5}, {"choice": "b"}, {"exact": True}, {"unique": False}]:
            with self.subTest(arguments=arguments), self.assertRaises(c.ToolValidationError):
                c.validate_arguments(schema, arguments)
        c.validate_arguments({"type": "object", "properties": {"value": {"type": "integer"}}}, {"value": 10**1000})

    def test_non_string_next_action_is_validation_failure(self):
        c = self.contracts()
        values = {"title": "x", "member": "sql", "tool_name": "query_data", "arguments": {},
                  "expected_result": "x", "rationale_summary": "x", "next_action": []}
        with self.assertRaises(ValueError):
            c.StepProposal.from_dict(values)


class BudgetDurabilityBoundaryTests(unittest.TestCase):
    budget = AcceptanceBudgetTests.budget
    client = AcceptanceBudgetTests.client

    def test_budget_survives_fresh_process_and_counts_malformed_responses(self):
        import subprocess
        import sys
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "budget.sqlite3"
            budget = self.budget(path, max_http_calls=2)
            with patch("services.deepseek_client.urlopen", return_value=io.BytesIO(b"not-json")):
                with self.assertRaises(DeepSeekError):
                    self.client(budget).test_connection()
            program = ("from services.deepseek_client import LiveAcceptanceBudget; "
                       "import sys; budget=LiveAcceptanceBudget(sys.argv[1], max_http_calls=2); "
                       "assert budget.used==1; budget.reserve(32); assert budget.used==2")
            result = subprocess.run([sys.executable, "-c", program, str(path)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(budget.used, 2)

    def test_invalid_caps_and_corrupt_ledgers_fail_closed_without_network(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "budget.sqlite3"
            path.write_text("not a database", encoding="utf-8")
            with self.assertRaises(DeepSeekError):
                self.budget(path)
            for kwargs in [{"max_http_calls": 41}, {"max_http_calls": True}, {"max_tokens": 2049}, {"max_tokens": 0}]:
                with self.subTest(kwargs=kwargs), self.assertRaises(DeepSeekError):
                    self.budget(Path(directory) / "other.sqlite3", **kwargs)

    def test_native_configuration_failures_and_empty_tool_list_require_text(self):
        for config in [DeepSeekConfig(api_key=""), DeepSeekConfig(api_key="test-only-secret", timeout=0),
                       DeepSeekConfig(api_key="bad key"), DeepSeekConfig(api_key="test-only-secret", model="")]:
            with self.subTest(config=repr(config)), patch("services.deepseek_client.urlopen") as network:
                with self.assertRaises(DeepSeekError) as caught:
                    DeepSeekClient(config).complete_tools([{"role": "user", "content": "ok"}], [])
                self.assertNotIn("test-only-secret", str(caught.exception))
                network.assert_not_called()
        from services.mas.model_client import DeepSeekAgentModel
        for max_tokens in [0, 2049, True]:
            with self.subTest(max_tokens=max_tokens), self.assertRaises(ValueError):
                DeepSeekAgentModel(DeepSeekClient(DeepSeekConfig()), max_tokens=max_tokens)


class ReviewContinuationRegressionTests(unittest.TestCase):
    setUp = NativeToolProtocolTests.setUp
    call = staticmethod(NativeToolProtocolTests.call)
    response = staticmethod(NativeToolProtocolTests.response)
    complete_tools = NativeToolProtocolTests.complete_tools

    def test_reused_completed_historical_id_is_rejected_before_reply_is_returned(self):
        assistant = {"role": "assistant", "content": None, "tool_calls": [self.call("completed-id")]}
        history = self.messages + [assistant,
            {"role": "tool", "tool_call_id": "completed-id", "content": "ok"}]
        with patch("services.deepseek_client.urlopen", return_value=self.response(assistant)) as network:
            with self.assertRaises(DeepSeekError) as caught:
                self.complete_tools(history)
        self.assertNotIn("test-only-secret", str(caught.exception))
        self.assertIsNone(caught.exception.__cause__)
        self.assertEqual(network.call_count, 1)

    def test_distinct_call_retains_raw_fields_and_can_be_resent_after_pairing(self):
        previous = {"role": "assistant", "content": None, "tool_calls": [self.call("completed-id")]}
        history = self.messages + [previous,
            {"role": "tool", "tool_call_id": "completed-id", "content": "ok"}]
        current = {"role": "assistant", "content": None, "source": "mock-only",
                   "tool_calls": [self.call("new-id", arguments=' { "dataset" : "public" } ')]}
        with patch("services.deepseek_client.urlopen", return_value=self.response(current)):
            reply = self.complete_tools(history)
        self.assertEqual(reply["raw_message"], current)
        continued = history + [reply["raw_message"],
            {"role": "tool", "tool_call_id": "new-id", "content": "done"}]
        with patch("services.deepseek_client.urlopen", return_value=self.response(
                {"role": "assistant", "content": "complete"}, reason="stop")) as network:
            self.complete_tools(continued)
        self.assertEqual(json.loads(network.call_args.args[0].data)["messages"], continued)
        self.assertEqual(reply["raw_message"], current)

    def test_exponent_overflow_in_usage_or_optional_raw_field_rejected_by_both_interfaces(self):
        from services.deepseek_client import LiveAcceptanceBudget
        for method_name in ("complete", "complete_tools"):
            for field in ("usage", "raw_message"):
                for exponent in ("1e400", "-1e400"):
                    with self.subTest(method=method_name, field=field, exponent=exponent), tempfile.TemporaryDirectory() as directory:
                        budget = LiveAcceptanceBudget(Path(directory) / "budget.sqlite3", max_http_calls=2)
                        client = DeepSeekClient(self.client.config, request_budget=budget)
                        data = {"choices": [{"message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
                                "model": "reported-model", "usage": {"total_tokens": 1}}
                        if field == "usage":
                            data["usage"]["total_tokens"] = "OVERFLOW"
                        else:
                            data["choices"][0]["message"]["extra"] = {"nested": ["OVERFLOW"]}
                        body = json.dumps(data).replace('"OVERFLOW"', exponent).encode()
                        with patch("services.deepseek_client.urlopen", return_value=io.BytesIO(body)) as network:
                            with self.assertRaises(DeepSeekError) as caught:
                                if method_name == "complete":
                                    client.complete(self.messages)
                                else:
                                    client.complete_tools(self.messages, [])
                        self.assertNotIn("test-only-secret", str(caught.exception))
                        self.assertIsNone(caught.exception.__cause__)
                        self.assertEqual(network.call_count, 1)
                        self.assertEqual(budget.used, 1)

    def test_finite_exponent_numbers_remain_valid_in_usage_and_raw_messages(self):
        data = {"choices": [{"message": {"role": "assistant", "content": "ok", "extra": 1e300},
                             "finish_reason": "stop"}], "usage": {"total_tokens": 1.25}}
        body = json.dumps(data).encode()
        with patch("services.deepseek_client.urlopen", return_value=io.BytesIO(body)):
            native = self.complete_tools(tools=[])
        self.assertEqual(native["usage"], {"total_tokens": 1.25})
        self.assertEqual(native["raw_message"]["extra"], 1e300)
        with patch("services.deepseek_client.urlopen", return_value=io.BytesIO(body)):
            self.assertEqual(self.client.complete(self.messages)["usage"], {"total_tokens": 1.25})
        with patch("services.deepseek_client.urlopen", return_value=self.response(
                {"role": "assistant", "content": "next"}, reason="stop")) as network:
            self.complete_tools(self.messages + [native["raw_message"]], tools=[])
        self.assertEqual(json.loads(network.call_args.args[0].data)["messages"][-1], native["raw_message"])


if __name__ == "__main__":
    unittest.main()
