"""OpenAI Chat Completions 兼容协议；Key 只用于服务端 Authorization。"""

import httpx

from ..config import AIProvider


class ModelError(RuntimeError):
    pass


class ModelClient:
    def __init__(self, provider: AIProvider, transport=None):
        self.provider = provider
        self.transport = transport

    def complete(self, messages: list[dict], tools: list[dict]) -> dict:
        # 单 URL + 单 Key；失败明确报告，不悄悄切换接口或重复执行工具。
        with httpx.Client(timeout=httpx.Timeout(90, connect=15), transport=self.transport) as client:
            try:
                response = client.post(
                    self.provider.base_url + "/chat/completions",
                    headers={"Authorization": f"Bearer {self.provider.api_key}"},
                    json={"model": self.provider.model, "messages": messages,
                          "tools": tools, "tool_choice": "auto"},
                )
            except httpx.HTTPError:
                raise ModelError("AI 接口连接失败或超时，请检查服务端 URL 和网络。") from None
            if not response.is_success:
                raise ModelError(f"AI 接口返回 HTTP {response.status_code}，请检查 Key、模型和协议兼容性。")
            try:
                message = response.json()["choices"][0]["message"]
                if not isinstance(message, dict):
                    raise ValueError()
                return {"role": "assistant", "content": message.get("content"),
                        **({"tool_calls": message["tool_calls"]} if message.get("tool_calls") else {})}
            except (ValueError, KeyError, IndexError, TypeError):
                raise ModelError("AI 接口响应不符合 Chat Completions 协议。") from None
