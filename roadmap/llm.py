"""OpenAI 兼容的 Chat Completions 客户端（仅用标准库）。"""

import json
import re
import time
import urllib.error
import urllib.request

from .config import Settings

# 这些状态码通常是临时故障，值得退避重试
RETRY_STATUS = {408, 409, 425, 429, 500, 502, 503, 504}


class LLMError(Exception):
    """接口不可用或返回异常。"""


class ParseError(Exception):
    """模型输出里没有可用的 JSON。"""


class ChatClient:
    def __init__(
        self,
        settings: Settings,
        timeout: int = 180,
        retries: int = 2,
        on_notice=None,
    ):
        self.url = f"{settings.base_url}/chat/completions"
        self.api_key = settings.api_key
        self.model = settings.model
        self.max_tokens = settings.max_tokens
        self.timeout = timeout
        self.retries = retries
        self.on_notice = on_notice

    def notify(self, text: str) -> None:
        """把重试之类的提示交给界面；没有回调时直接打印。"""
        if self.on_notice is None:
            print(f"  ! {text}")
            return
        try:
            self.on_notice(text)
        except Exception:
            pass

    def backoff(self, attempt: int, reason: str) -> None:
        delay = min(2**attempt, 8)
        self.notify(f"{reason}，{delay} 秒后重试（{attempt + 1}/{self.retries}）")
        time.sleep(delay)

    def chat(self, messages: list[dict], temperature: float = 0.4) -> str:
        payload = json.dumps(
            {
                "model": self.model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": self.max_tokens,
                "stream": False,
            },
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
        raw = ""
        for attempt in range(self.retries + 1):
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    raw = response.read().decode("utf-8")
                break
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", "replace")[:500]
                if exc.code in RETRY_STATUS and attempt < self.retries:
                    self.backoff(attempt, f"接口返回 {exc.code}")
                    continue
                raise LLMError(f"接口返回 {exc.code}：{detail}")
            except urllib.error.URLError as exc:
                if attempt < self.retries:
                    self.backoff(attempt, f"无法连接（{exc.reason}）")
                    continue
                raise LLMError(f"无法连接 {self.url}：{exc.reason}")
            except TimeoutError:
                if attempt < self.retries:
                    self.backoff(attempt, f"请求超时（{self.timeout} 秒）")
                    continue
                raise LLMError(f"请求超时（{self.timeout} 秒），可以稍后再试，或换用更快的模型")

        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            raise LLMError(f"接口返回的不是 JSON：{raw[:300]}")

        try:
            choice = data["choices"][0]
            content = choice["message"]["content"] or ""
        except (KeyError, IndexError, TypeError):
            raise LLMError(f"接口响应缺少 choices 内容：{raw[:300]}")

        if choice.get("finish_reason") == "length":
            raise LLMError(
                f"模型输出被截断（达到 max_tokens={self.max_tokens}）：主题内容太多，"
                "可以缩小主题范围、在「额外要求」里限定阶段数，或调大 .env 里的 LLM_MAX_TOKENS 后重试"
            )
        return content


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
