"""构建交给大模型的 prompt（当前不发起任何模型调用）。"""

import json
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from .schema import Roadmap

PROMPT_DIR = Path(__file__).resolve().parent.parent / "prompts"


def json_schema_text() -> str:
    """由 pydantic 模型直接生成 JSON Schema，保证 prompt 与数据字段同步。"""
    return json.dumps(Roadmap.model_json_schema(), ensure_ascii=False, indent=2)


def build_prompts(
    topic: str,
    audience: str = "未指定（按零基础设计）",
    duration: str = "未指定（按每周 10-15 小时设计）",
    notes: str = "",
) -> tuple[str, str]:
    """返回 (system_prompt, user_prompt)。"""
    env = Environment(
        loader=FileSystemLoader(str(PROMPT_DIR)),
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
    )
    system = env.get_template("system.md").render()
    user = env.get_template("user.md").render(
        topic=topic,
        audience=audience,
        duration=duration,
        notes=notes.strip(),
        schema=json_schema_text(),
    )
    return system, user
