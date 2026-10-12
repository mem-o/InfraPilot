"""Small synchronous DeepSeek chat client used by the analysis service."""

import json
import math
import os
from dataclasses import dataclass, field
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


_CHAT_URL = "https://api.deepseek.com/chat/completions"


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


class DeepSeekClient:
    def __init__(self, config: DeepSeekConfig):
        self.config = config

    def complete(
        self,
        messages: list[dict[str, str]],
        *,
        json_output: bool = False,
        max_tokens: int | None = None,
    ) -> dict:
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
        if not isinstance(messages, list) or not messages or any(
            not isinstance(message, dict)
            or not isinstance(message.get("role"), str)
            or not isinstance(message.get("content"), str)
            for message in messages
        ):
            raise DeepSeekError("请提供有效的对话消息。")

        payload = {
            "model": config.model.strip(),
            "messages": messages,
            "stream": False,
            "thinking": {"type": "disabled"},
            "max_tokens": token_limit,
        }
        if json_output:
            payload["response_format"] = {"type": "json_object"}
        request = Request(
            _CHAT_URL,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=config.timeout) as response:
                body = response.read()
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

        try:
            data = json.loads(body)
            choice = data["choices"][0]
            content = choice["message"]["content"]
            finish_reason = choice["finish_reason"]
            model = data.get("model") or config.model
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

    def test_connection(self) -> str:
        result = self.complete([{"role": "user", "content": "请回复：好"}], max_tokens=32)
        return result["model"] or self.config.model
