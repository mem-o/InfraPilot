"""Small synchronous DeepSeek client with legacy text and native tool interfaces."""

import copy
import json
import math
import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from dataclasses import dataclass, field
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from services.mas.contracts import ToolValidationError, parse_tool_arguments, validate_schema


_CHAT_URL = "https://api.deepseek.com/chat/completions"
_MAX_RESPONSE_BYTES = 4 * 1024 * 1024
_MAX_REQUEST_BYTES = 1024 * 1024
_MAX_TOOL_CALLS = 20
_MAX_TOOLS = 128
_TOOL_NAME = re.compile(r"^[a-zA-Z0-9_-]{1,128}$")


class DeepSeekError(RuntimeError):
    """An actionable, credential-safe DeepSeek request failure."""


@dataclass(frozen=True)
class DeepSeekConfig:
    api_key: str = field(default="", repr=False)
    model: str = "deepseek-flash"
    timeout: float = 60.0
    max_tokens: int = 2048

    @classmethod
    def from_environment(cls) -> "DeepSeekConfig":
        return cls(
            api_key=os.environ.get("DEEPSEEK_API_KEY", "").strip(),
            model=os.environ.get("DEEPSEEK_MODEL", "deepseek-flash").strip(),
        )


class LiveAcceptanceBudget:
    """Opt-in, dedicated SQLite ledger for a cumulative live acceptance batch.

    Every attempted HTTP request is reserved durably before sending. Failed
    requests and connection tests count. Reopening cannot change the saved caps.
    This is separate from business/session databases and stores no credentials.
    """

    def __init__(self, path: str | Path, *, max_http_calls: int = 40, max_tokens: int = 2048):
        if (isinstance(max_http_calls, bool) or not isinstance(max_http_calls, int)
                or not 1 <= max_http_calls <= 40 or isinstance(max_tokens, bool)
                or not isinstance(max_tokens, int) or not 1 <= max_tokens <= 2048):
            raise DeepSeekError("真实联调预算最多 40 次 HTTP 请求，每次最多 2048 token。")
        self.path = Path(path)
        self.max_http_calls = max_http_calls
        self.max_tokens = max_tokens
        try:
            with closing(sqlite3.connect(self.path, timeout=5)) as connection, connection:
                connection.execute("BEGIN IMMEDIATE")
                connection.execute("""CREATE TABLE IF NOT EXISTS live_acceptance_budget (
                    id INTEGER PRIMARY KEY CHECK(id=1),
                    max_http_calls INTEGER NOT NULL CHECK(max_http_calls BETWEEN 1 AND 40),
                    max_tokens INTEGER NOT NULL CHECK(max_tokens BETWEEN 1 AND 2048),
                    used INTEGER NOT NULL CHECK(used >= 0 AND used <= max_http_calls)
                )""")
                connection.execute("INSERT OR IGNORE INTO live_acceptance_budget VALUES (1, ?, ?, 0)",
                                   (max_http_calls, max_tokens))
                self._read(connection)
        except (sqlite3.Error, OSError, ValueError, TypeError):
            raise DeepSeekError("真实联调预算记录无法读取或保存，已停止请求。") from None

    def _read(self, connection):
        row = connection.execute("SELECT max_http_calls, max_tokens, used FROM live_acceptance_budget WHERE id=1").fetchone()
        if (row is None or row[:2] != (self.max_http_calls, self.max_tokens)
                or isinstance(row[2], bool) or not isinstance(row[2], int) or not 0 <= row[2] <= row[0]):
            raise DeepSeekError("真实联调预算配置与已保存记录不一致，已停止请求。")
        return row[2]

    @property
    def used(self) -> int:
        try:
            with closing(sqlite3.connect(self.path, timeout=5)) as connection:
                return self._read(connection)
        except (sqlite3.Error, OSError):
            raise DeepSeekError("真实联调预算记录无法读取，已停止请求。") from None

    def reserve(self, max_tokens: int) -> None:
        if (isinstance(max_tokens, bool) or not isinstance(max_tokens, int)
                or not 1 <= max_tokens <= self.max_tokens):
            raise DeepSeekError("请求超过已保存的真实联调输出 token 上限。")
        try:
            with closing(sqlite3.connect(self.path, timeout=5)) as connection, connection:
                connection.execute("BEGIN IMMEDIATE")
                used = self._read(connection)
                if used >= self.max_http_calls:
                    raise DeepSeekError("累计真实联调 HTTP 请求预算已用尽。")
                connection.execute("UPDATE live_acceptance_budget SET used=used+1 WHERE id=1")
        except (sqlite3.Error, OSError):
            raise DeepSeekError("真实联调预算记录无法保存，已停止请求。") from None


def _tools_by_name(tools):
    if not isinstance(tools, list) or len(tools) > _MAX_TOOLS:
        raise DeepSeekError("请提供有效的工具列表。")
    schemas = {}
    for tool in tools:
        if not isinstance(tool, dict) or set(tool) != {"type", "function"} or tool["type"] != "function":
            raise DeepSeekError("工具定义仅支持 function 类型。")
        function = tool["function"]
        if (not isinstance(function, dict) or set(function) - {"name", "description", "parameters", "strict"}
                or not isinstance(function.get("name"), str) or not _TOOL_NAME.fullmatch(function["name"])
                or function["name"] in schemas
                or ("description" in function and not isinstance(function["description"], str))
                or ("strict" in function and function["strict"] is not False)):
            raise DeepSeekError("工具名称、描述或非 Beta 配置无效。")
        schema = function.get("parameters", {"type": "object", "properties": {}, "additionalProperties": False})
        if not isinstance(schema, dict) or schema.get("type") != "object":
            raise DeepSeekError("工具参数 schema 必须是 object 类型。")
        try:
            validate_schema(schema)
        except ToolValidationError:
            raise DeepSeekError("工具参数 schema 无效或使用了不支持的约束。") from None
        schemas[function["name"]] = schema
    return schemas


def _validate_calls(calls, schemas=None):
    if not isinstance(calls, list) or not calls or len(calls) > _MAX_TOOL_CALLS:
        raise DeepSeekError("DeepSeek 工具调用数量或格式无效。")
    ids = set()
    for call in calls:
        if (not isinstance(call, dict) or call.get("type") != "function"
                or not isinstance(call.get("id"), str) or not call["id"].strip()
                or len(call["id"]) > 256 or call["id"] in ids
                or not isinstance(call.get("function"), dict)):
            raise DeepSeekError("DeepSeek 工具调用 ID 或格式无效。")
        function = call["function"]
        name = function.get("name")
        if not isinstance(name, str) or not _TOOL_NAME.fullmatch(name):
            raise DeepSeekError("DeepSeek 工具调用名称无效。")
        if schemas is not None and name not in schemas:
            raise DeepSeekError("DeepSeek 请求了未注册的工具。")
        try:
            parse_tool_arguments(function.get("arguments"), schemas[name] if schemas is not None else {})
        except ToolValidationError:
            raise DeepSeekError("DeepSeek 工具参数不是有效 JSON 或不符合 schema。") from None
        ids.add(call["id"])
    return ids


def _validate_tool_history(messages):
    if not isinstance(messages, list) or not messages:
        raise DeepSeekError("请提供有效的对话消息。")
    pending, seen = set(), set()
    for message in messages:
        if not isinstance(message, dict):
            raise DeepSeekError("请提供有效的对话消息。")
        role = message.get("role")
        content = message.get("content")
        if not isinstance(role, str) or role not in {"system", "user", "assistant", "tool"}:
            raise DeepSeekError("对话消息角色无效。")
        if role == "tool":
            call_id = message.get("tool_call_id")
            if not isinstance(content, str) or not isinstance(call_id, str) or call_id not in pending:
                raise DeepSeekError("工具结果必须与原始 tool_call_id 配对。")
            pending.remove(call_id)
            continue
        if pending:
            raise DeepSeekError("请先提供全部已请求工具的配对结果。")
        calls = message.get("tool_calls")
        if role == "assistant" and calls:
            if content is not None and not isinstance(content, str):
                raise DeepSeekError("assistant 消息内容格式无效。")
            pending = _validate_calls(calls)
            if seen & pending:
                raise DeepSeekError("工具调用 ID 不得重复。")
            seen.update(pending)
        elif not isinstance(content, str) or calls:
            raise DeepSeekError("请提供有效的对话消息。")
        if role != "tool" and "tool_call_id" in message:
            raise DeepSeekError("只有工具结果可以携带 tool_call_id。")
    if pending:
        raise DeepSeekError("请先提供全部已请求工具的配对结果。")
    return seen


def _unique_response_object(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError("Duplicate JSON field")
        result[name] = value
    return result


def _invalid_response_constant(_):
    raise ValueError("Nonfinite JSON")


def _finite_response_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Nonfinite JSON")
    return number


class DeepSeekClient:
    def __init__(self, config: DeepSeekConfig, *, request_budget: LiveAcceptanceBudget | None = None):
        self.config = config
        self.request_budget = request_budget

    def _post(self, messages, *, max_tokens=None, json_output=False, tools=None):
        config = self.config
        if not isinstance(config.api_key, str) or not config.api_key.strip():
            raise DeepSeekError("请先配置 DeepSeek API 密钥。")
        api_key = config.api_key.strip()
        if any(ord(character) < 33 or ord(character) > 126 for character in api_key):
            raise DeepSeekError("请检查 DeepSeek API 密钥，不能包含空白或非 ASCII 字符。")
        if not isinstance(config.model, str) or not config.model.strip():
            raise DeepSeekError("请配置有效的 DeepSeek 模型名称。")
        if (isinstance(config.timeout, bool) or not isinstance(config.timeout, (int, float))
                or not math.isfinite(config.timeout) or config.timeout <= 0):
            raise DeepSeekError("请配置大于零的请求超时时间。")
        token_limit = config.max_tokens if max_tokens is None else max_tokens
        if isinstance(token_limit, bool) or not isinstance(token_limit, int) or token_limit <= 0:
            raise DeepSeekError("请配置大于零的最大输出 token 数。")
        payload = {
            "model": config.model.strip(), "messages": messages, "stream": False,
            "thinking": {"type": "disabled"}, "max_tokens": token_limit,
        }
        if json_output:
            payload["response_format"] = {"type": "json_object"}
        if tools is not None:
            payload["tools"] = tools
        try:
            encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
        except (TypeError, ValueError, RecursionError, UnicodeError):
            raise DeepSeekError("对话与工具定义必须是有效 JSON 数据。") from None
        if len(encoded) > _MAX_REQUEST_BYTES:
            raise DeepSeekError("DeepSeek 请求超出大小限制，请缩减历史或工具定义。")
        request = Request(
            _CHAT_URL, data=encoded,
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            method="POST",
        )
        if self.request_budget is not None:
            self.request_budget.reserve(token_limit)
        try:
            with urlopen(request, timeout=config.timeout) as response:
                body = response.read(_MAX_RESPONSE_BYTES + 1)
        except HTTPError as error:
            if error.code == 401:
                message = "DeepSeek API 密钥无效，请检查密钥。"
            elif error.code == 402:
                message = "DeepSeek 账户余额不足，请检查余额。"
            elif error.code == 429:
                message = "DeepSeek 请求过于频繁，请稍后手动重试。"
            elif 500 <= error.code <= 599:
                message = "DeepSeek 服务暂时不可用，请稍后手动重试。"
            else:
                message = "DeepSeek 请求失败，请检查配置后手动重试。"
            raise DeepSeekError(message) from None
        except (URLError, TimeoutError, OSError):
            raise DeepSeekError("DeepSeek 网络连接或请求超时，请检查网络后手动重试。") from None
        if len(body) > _MAX_RESPONSE_BYTES:
            raise DeepSeekError("DeepSeek 响应超出大小限制，请缩减请求后手动重试。")
        try:
            return json.loads(body, object_pairs_hook=_unique_response_object,
                              parse_constant=_invalid_response_constant, parse_float=_finite_response_float)
        except (ValueError, TypeError, RecursionError):
            raise DeepSeekError("DeepSeek 返回的数据格式无效，请手动重试。") from None

    def complete(
        self, messages: list[dict[str, str]], *, json_output: bool = False,
        max_tokens: int | None = None,
    ) -> dict:
        if not isinstance(messages, list) or not messages or any(
            not isinstance(message, dict) or not isinstance(message.get("role"), str)
            or not isinstance(message.get("content"), str) for message in messages
        ):
            raise DeepSeekError("请提供有效的对话消息。")
        data = self._post(messages, json_output=json_output, max_tokens=max_tokens)
        try:
            choice = data["choices"][0]
            content = choice["message"]["content"]
            finish_reason = choice["finish_reason"]
            model = data.get("model") or self.config.model
            usage = data.get("usage") or {}
        except (ValueError, TypeError, KeyError, IndexError, AttributeError):
            raise DeepSeekError("DeepSeek 返回的数据格式无效，请手动重试。") from None
        if finish_reason != "stop":
            raise DeepSeekError("DeepSeek 未返回完整内容，请调整请求后手动重试。")
        if not isinstance(content, str) or not content.strip():
            raise DeepSeekError("DeepSeek 返回了空内容，请手动重试。")
        if not isinstance(model, str) or not isinstance(usage, dict):
            raise DeepSeekError("DeepSeek 返回的数据格式无效，请手动重试。")
        return {"content": content, "model": model, "usage": usage}

    def complete_tools(self, messages: list[dict], tools: list[dict], *, max_tokens: int = 2048) -> dict:
        """Return actual assistant/tool calls, validated locally before any execution."""
        if isinstance(max_tokens, bool) or not isinstance(max_tokens, int) or not 1 <= max_tokens <= 2048:
            raise DeepSeekError("工具请求的最大输出 token 数必须为 1～2048。")
        schemas = _tools_by_name(tools)
        historical_ids = _validate_tool_history(messages)
        data = self._post(messages, tools=tools, max_tokens=max_tokens)
        try:
            choice = data["choices"][0]
            message = choice["message"]
            reason = choice["finish_reason"]
            model = data.get("model") or self.config.model
            usage = data.get("usage", {})
            request_id = data.get("id")
            if (not isinstance(message, dict) or message.get("role") != "assistant" or "content" not in message
                    or not isinstance(model, str) or not model.strip() or not isinstance(usage, dict)
                    or (request_id is not None and not isinstance(request_id, str))):
                raise ValueError
            content, calls = message["content"], message.get("tool_calls", [])
        except (ValueError, TypeError, KeyError, IndexError, AttributeError):
            raise DeepSeekError("DeepSeek 返回的数据格式无效，请手动重试。") from None
        if not isinstance(reason, str) or reason not in {"stop", "tool_calls"}:
            raise DeepSeekError("DeepSeek 未返回完整内容，请调整请求后手动重试。")
        if reason == "tool_calls":
            if content is not None and not isinstance(content, str):
                raise DeepSeekError("DeepSeek 返回的数据格式无效，请手动重试。")
            returned_ids = _validate_calls(calls, schemas)
            if historical_ids & returned_ids:
                raise DeepSeekError("DeepSeek 返回的工具调用 ID 已在历史中使用。")
        elif not isinstance(calls, list) or calls or not isinstance(content, str) or not content.strip():
            raise DeepSeekError("DeepSeek 返回了空内容或不一致的工具调用。")
        return {"content": content, "tool_calls": copy.deepcopy(calls), "usage": copy.deepcopy(usage),
                "model": model, "raw_message": copy.deepcopy(message), "request_id": request_id}

    def test_connection(self) -> str:
        result = self.complete([{"role": "user", "content": "请回复：好"}], max_tokens=32)
        return result["model"] or self.config.model
