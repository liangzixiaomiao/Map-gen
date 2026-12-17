"""构建交给大模型的 prompt。"""

import json
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from .schema import Roadmap

PROMPT_DIR = Path(__file__).resolve().parent.parent / "prompts"

DEFAULT_AUDIENCE = "未指定（按零基础设计）"
DEFAULT_DURATION = "未指定（按每周 10-15 小时设计）"


def _env() -> Environment:
    return Environment(
        loader=FileSystemLoader(str(PROMPT_DIR)),
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
    )


def json_schema_text() -> str:
    """由 pydantic 模型直接生成 JSON Schema，保证 prompt 与数据字段同步。"""
    return json.dumps(Roadmap.model_json_schema(), ensure_ascii=False, indent=2)


def build_prompts(
    topic: str,
    audience: str = DEFAULT_AUDIENCE,
    duration: str = DEFAULT_DURATION,
    notes: str = "",
    pooled: list[str] | None = None,
) -> tuple[str, str]:
    """生成路线用：返回 (system_prompt, user_prompt)。"""
    pooled_names = [item.strip() for item in (pooled or []) if item.strip()]
    template = _env().get_template("user.md")
    system = _env().get_template("system.md").render()
    user = template.render(
        topic=topic,
        audience=audience,
        duration=duration,
        notes=notes.strip(),
        pooled=pooled_names,
        pooled_text="\n".join(f"- {name}" for name in pooled_names),
        schema=json_schema_text(),
    )
    return system, user


def build_clarify_prompt(topic: str, max_questions: int = 3) -> tuple[str, str]:
    """澄清主题用：返回 (system_prompt, user_prompt)。"""
    system = _env().get_template("clarify.md").render(max_questions=max_questions)
    return system, f"学习主题：{topic}"
