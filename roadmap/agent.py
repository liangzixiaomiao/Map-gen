"""Agent 逻辑：先澄清主题，再让模型产出结构化 JSON，校验不过自动修正。"""

from pydantic import ValidationError

from .llm import ChatClient, LLMError, ParseError, extract_json
from .prompts import (
    DEFAULT_AUDIENCE,
    DEFAULT_DURATION,
    build_clarify_prompt,
    build_prompts,
)
from .schema import Roadmap

REPAIR_HINT = """上面的 JSON 无法通过校验，问题如下：
{errors}

请重新输出完整且合法的 JSON：只输出 JSON 本身，不要解释，字段严格遵循之前给出的 Schema。"""


class AgentError(Exception):
    """多轮修正后仍未得到合格数据。"""


def format_validation_errors(exc: ValidationError) -> str:
    lines = []
    for err in exc.errors():
        location = ".".join(str(part) for part in err["loc"]) or "(根节点)"
        lines.append(f"- {location}: {err['msg']}")
    return "\n".join(lines[:12])


class RoadmapAgent:
    def __init__(self, client: ChatClient, max_repair: int = 2, on_progress=None, cancelled=None):
        self.client = client
        self.max_repair = max_repair
        self.on_progress = on_progress
        self.cancelled = cancelled

    def report(self, text: str) -> None:
        """把进度交给界面；命令行没有回调时只打印。"""
        if self.on_progress is None:
            return
        try:
            self.on_progress(text)
        except Exception:
            pass

    def check_cancel(self) -> None:
        if self.cancelled is not None and self.cancelled():
            raise AgentError("已取消")

    def clarify(self, topic: str, max_questions: int = 3) -> list[dict]:
        """返回澄清问题列表，每个元素形如 {"question": ..., "options": [...]}。"""
        system, user = build_clarify_prompt(topic, max_questions)
        raw = self.client.chat(
            [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            temperature=0.2,
        )
        try:
            data = extract_json(raw)
        except ParseError:
            return []

        questions: list[dict] = []
        for item in data.get("questions") or []:
            if isinstance(item, str) and item.strip():
                questions.append({"question": item.strip(), "options": []})
            elif isinstance(item, dict):
                text = str(item.get("question", "")).strip()
                if not text:
                    continue
                options = [str(option).strip() for option in item.get("options") or [] if str(option).strip()]
                questions.append({"question": text, "options": options[:4]})
        return questions[:max_questions]

    def generate(
        self,
        topic: str,
        audience: str | None = None,
        duration: str | None = None,
        notes: str = "",
        pooled: list[str] | None = None,
    ) -> Roadmap:
        system, user = build_prompts(
            topic,
            audience or DEFAULT_AUDIENCE,
            duration or DEFAULT_DURATION,
            notes,
            pooled=pooled,
        )
        base_messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        messages = list(base_messages)
        last_problem = "未知错误"

        for attempt in range(self.max_repair + 1):
            self.check_cancel()
            content = self.client.chat(messages, temperature=0.5)
            try:
                return Roadmap.model_validate(extract_json(content))
            except ParseError as exc:
                last_problem = str(exc)
            except ValidationError as exc:
                last_problem = format_validation_errors(exc)

            if attempt < self.max_repair:
                message = f"第 {attempt + 1} 次输出未通过校验，正在让模型修正…"
                print(f"  ! {message}")
                self.report(f"第 {attempt + 1} 次输出未通过校验，正在让模型修正…")
                messages = base_messages + [
                    {"role": "assistant", "content": content},
                    {"role": "user", "content": REPAIR_HINT.format(errors=last_problem)},
                ]

        raise AgentError(f"模型多次输出不合格：\n{last_problem}")


__all__ = ["AgentError", "RoadmapAgent", "LLMError"]
