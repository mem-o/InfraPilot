"""Fail-closed local tool dispatch, independent of model/transport validation."""
from dataclasses import dataclass, replace
import json
from pathlib import Path
import re
from typing import Any

from services.mas.contracts import AGENT_ROLES, ToolCall, ToolResult, validate_arguments, validate_schema
from services.mas.session_store import _encode

_NAME = re.compile(r'[a-z][a-z0-9_]{0,63}\Z')


@dataclass(frozen=True)
class ToolContext:
    session_id: str
    run_id: str
    repo: Any
    legacy_storage: Any
    sessions: Any
    artifact_dir: Path
    cancel_event: Any
    tool_call_id: str | None = None
    knowledge: Any = None


class ToolRegistry:
    def __init__(self):
        self._tools = {}

    def register(self, name, schema, roles, handler):
        if not isinstance(name, str) or not _NAME.fullmatch(name) or name in self._tools:
            raise ValueError('Invalid or duplicate tool name')
        if not isinstance(roles, (set, frozenset, list, tuple)) or not roles or any(
                not isinstance(role, str) or role not in AGENT_ROLES or role == 'reasoning' for role in roles):
            raise ValueError('Invalid tool roles')
        validate_schema(schema)
        if schema.get('type') != 'object' or schema.get('additionalProperties') is not False or not callable(handler):
            raise ValueError('Tools require a closed object schema and a callable handler')
        self._tools[name] = (json.loads(_encode(schema)), frozenset(roles), handler)

    def schemas(self, role):
        if not isinstance(role, str) or role not in AGENT_ROLES or role == 'reasoning':
            return []
        return [{'type': 'function', 'function': {'name': name,
                 'description': schema.get('description', name), 'parameters': json.loads(_encode(schema))}}
                for name, (schema, roles, _) in self._tools.items() if role in roles]

    def invoke(self, role, call, context):
        if not isinstance(call, ToolCall) or not isinstance(context, ToolContext):
            return ToolResult(False, error='invalid_tool_call')
        try:
            frozen = json.loads(_encode(call))
            call = ToolCall(**frozen)
            if not isinstance(call.id, str) or not call.id.strip() or not isinstance(call.name, str):
                return ToolResult(False, error='invalid_tool_call')
        except (TypeError, ValueError):
            return ToolResult(False, error='invalid_tool_call')
        entry = self._tools.get(call.name)
        error = None
        if not isinstance(role, str) or role not in AGENT_ROLES or role == 'reasoning':
            error = 'role_not_allowed'
        elif entry is None:
            error = 'unknown_tool'
        elif role not in entry[1]:
            error = 'role_not_allowed'
        else:
            try:
                validate_arguments(entry[0], call.arguments)
            except ValueError:
                error = 'invalid_tool_arguments'
        try:
            reservation = context.sessions.begin_tool_call(context.session_id, context.run_id, role, call)
        except Exception:
            return ToolResult(False, error='tool_state_conflict')
        if reservation['state'] == 'complete':
            return ToolResult(False, error=error) if error is not None else ToolResult(**reservation['result'])
        if reservation['state'] == 'pending':
            return ToolResult(False, error='tool_call_incomplete')
        if error is not None:
            result = ToolResult(False, error=error)
        elif context.cancel_event is not None and context.cancel_event.is_set():
            result = ToolResult(False, error='cancelled')
        else:
            try:
                arguments = json.loads(_encode(call.arguments))
                result = entry[2](arguments, replace(context, tool_call_id=call.id))
                if not isinstance(result, ToolResult) or type(result.ok) is not bool or not isinstance(result.artifacts, list):
                    result = ToolResult(False, error='invalid_tool_result')
                else:
                    result = ToolResult(**json.loads(_encode(result)))
            except Exception:
                # Handler exception text may contain SQL values, config or credentials.
                result = ToolResult(False, error='tool_failed')
        try:
            context.sessions.complete_tool_call(context.session_id, context.run_id, call.id, result)
        except Exception:
            return ToolResult(False, error='tool_state_conflict')
        return result
