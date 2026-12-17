"""OpenAI 兼容的 Chat Completions 客户端（仅用标准库）。"""

import json
import re
import urllib.error
import urllib.request

from .config import Settings


class LLMError(Exception):
    """接口不可用或返回异常。"""


class ParseError(Exception):
    """模型输出里没有可用的 JSON。"""


class ChatClient:
    def __init__(self, settings: Settings, timeout: int = 180):
        self.url = f"{settings.base_url}/chat/completions"
        self.api_key = settings.api_key
        self.model = settings.model
        self.timeout = timeout

    def chat(self, messages: list[dict], temperature: float = 0.4) -> str:
        payload = json.dumps(
            {"model": self.model, "messages": messages, "temperature": temperature, "stream": False},
            ensure_ascii=False,
        ).encode("utf-8")
        request = urllib.request.Request(
            self.url,
            data=payload,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:500]
            raise LLMError(f"接口返回 {exc.code}：{detail}")
        except urllib.error.URLError as exc:
            raise LLMError(f"无法连接 {self.url}：{exc.reason}")

        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            raise LLMError(f"接口返回的不是 JSON：{raw[:300]}")

        try:
            return data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError):
            raise LLMError(f"接口响应缺少 choices 内容：{raw[:300]}")


def extract_json(text: str) -> dict:
    """从模型输出里取出 JSON 对象，容忍 ```json 代码块和前后附加文字。"""
    body = text.strip()
    fenced = re.search(r"```(?:json)?\s*(.+?)```", body, re.S)
    if fenced:
        body = fenced.group(1).strip()
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        start, end = body.find("{"), body.rfind("}")
        if start == -1 or end <= start:
            raise ParseError("模型输出里找不到 JSON 对象")
        try:
            data = json.loads(body[start : end + 1])
        except json.JSONDecodeError as exc:
            raise ParseError(f"JSON 格式错误（第 {exc.lineno} 行第 {exc.colno} 列）：{exc.msg}")
    if not isinstance(data, dict):
        raise ParseError("模型输出的 JSON 不是对象")
    return data
