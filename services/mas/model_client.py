"""Injectable model protocol and the native, non-thinking DeepSeek adapter."""

from typing import Protocol, runtime_checkable

from services.deepseek_client import DeepSeekClient
from services.mas.contracts import AGENT_ROLES, ModelReply, ToolCall, parse_tool_arguments


@runtime_checkable
class AgentModel(Protocol):
    def reply(self, role: str, messages: list[dict], tools: list[dict]) -> ModelReply:
        """Return one model reply; orchestration owns role prompts and execution."""
        ...


class DeepSeekAgentModel:
    def __init__(self, client: DeepSeekClient, *, max_tokens: int = 2048):
        if isinstance(max_tokens, bool) or not isinstance(max_tokens, int) or not 1 <= max_tokens <= 2048:
            raise ValueError("Agent 模型的输出 token 上限必须为 1～2048。")
        self.client = client
        self.max_tokens = max_tokens

    def reply(self, role: str, messages: list[dict], tools: list[dict]) -> ModelReply:
        if not isinstance(role, str) or role not in AGENT_ROLES:
            raise ValueError("Agent 角色无效。")
        # Do not synthesize assistant calls or role prompts. T12 owns the latter.
        result = self.client.complete_tools(messages, tools, max_tokens=self.max_tokens)
        schemas = {tool["function"]["name"]: tool["function"].get("parameters", {
            "type": "object", "properties": {}, "additionalProperties": False,
        }) for tool in tools}
        calls = [ToolCall(call["id"], call["function"]["name"], parse_tool_arguments(
            call["function"]["arguments"], schemas[call["function"]["name"]])) for call in result["tool_calls"]]
        return ModelReply(result["content"], calls, result["usage"], result["model"], result["raw_message"])
