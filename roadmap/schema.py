"""学习路线的数据结构。

AI 只负责产出符合本文件的 JSON，排版全部交给模板，
因此字段变更后需要同步修改 prompts/system.md 里的填写规则。
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _clean_url(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    if not value.startswith(("http://", "https://")):
        raise ValueError("链接必须以 http:// 或 https:// 开头")
    return value


class Book(BaseModel):
    """参考书籍：不要求链接，但作者与版本必填。"""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(description="书名")
    author: str = Field(description="作者，多位作者用顿号分隔")
    edition: str = Field(description="版本，如“第 3 版”“2023 年修订版”")
    note: str | None = Field(default=None, description="建议重点阅读的章节，如“第 1-6 章”")
    url: str | None = Field(default=None, description="可选：购买或在线阅读链接，没有就省略")

    @field_validator("url")
    @classmethod
    def _valid_url(cls, value: str | None) -> str | None:
        return _clean_url(value)


class Video(BaseModel):
    """B 站网课：必须给出真实可访问的链接。"""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(description="课程名")
    url: str = Field(description="B 站视频链接，必须是真实地址")
    author: str | None = Field(default=None, description="UP 主")
    duration: str | None = Field(default=None, description="总时长，如“42 小时”")
    note: str | None = Field(default=None, description="建议观看的分集或章节，如“P1-P20”")

    @field_validator("url")
    @classmethod
    def _require_url(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("视频必须提供链接；没有可靠链接就不要收录这条视频")
        return _clean_url(value)


class KnowledgePoint(BaseModel):
    """一个知识点：学什么、为什么重要、配套书和课。"""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(description="具体知识点名称，如“闭包与装饰器”")
    description: str = Field(description="学什么、为什么重要，一两句话")
    priority: Literal["must", "optional"] = Field(default="must", description="must=必备，optional=选修")
    practice: str | None = Field(default=None, description="动手练习或小产出")
    books: list[Book] = Field(default_factory=list)
    videos: list[Video] = Field(default_factory=list)


class Stage(BaseModel):
    """学习阶段：一组按顺序推进的知识点。"""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(description="阶段名，如“阶段二：工程能力”")
    goal: str = Field(description="这一阶段结束后应该能做到什么")
    duration: str | None = Field(default=None, description="建议投入，如“2-3 周”")
    checkpoint: str | None = Field(default=None, description="阶段验收标准")
    knowledge_points: list[KnowledgePoint] = Field(min_length=1)


class Prerequisite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(description="前置能力名称")
    description: str | None = Field(default=None, description="需要达到什么程度，可省略")
    level: Literal["必须", "建议"] = Field(default="必须")
    mastered: bool = Field(default=False, description="true 表示知识池里已经掌握")


class ScheduleSlot(BaseModel):
    """一个阶段在时间表里的起止日期。"""

    model_config = ConfigDict(extra="forbid")

    stage: str = Field(description="阶段标题，与 stages 里的一致")
    start: str = Field(description="开始日期，YYYY-MM-DD")
    end: str = Field(description="结束日期，YYYY-MM-DD")
    weeks: float = Field(description="这一段安排的周数")


class Schedule(BaseModel):
    """时间表：把阶段排到具体日期上。没有这个字段就表示只排顺序、不排日期。"""

    model_config = ConfigDict(extra="forbid")

    start: str = Field(description="开始日期，YYYY-MM-DD")
    end: str = Field(description="结束日期，YYYY-MM-DD")
    weekly_hours: str | None = Field(default=None, description="每周投入，如“10-15 小时”")
    slots: list[ScheduleSlot] = Field(default_factory=list)


class GlossaryTerm(BaseModel):
    """专业名词的一句话简介，页面会在正文中加悬浮提示。"""

    model_config = ConfigDict(extra="forbid")

    term: str = Field(description="专业名词，写法必须与正文完全一致")
    brief: str = Field(description="一句话简介，不超过 40 字，讲清是什么或解决什么问题")


class Meta(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(description="路线标题，如“Python 后端开发学习路线”")
    slug: str | None = Field(default=None, description="输出文件名，如 python-backend")
    summary: str = Field(description="一两句话说明适合谁、学完能做什么")
    audience: str = Field(description="目标人群")
    difficulty: str = Field(description="难度，如“入门 → 进阶”")
    duration: str = Field(description="整体建议周期，如“约 3 个月”")


class Roadmap(BaseModel):
    """一条完整的学习路线。"""

    model_config = ConfigDict(extra="forbid")

    meta: Meta
    prerequisites: list[Prerequisite] = Field(default_factory=list)
    stages: list[Stage] = Field(min_length=1)
    tips: list[str] = Field(default_factory=list)
    glossary: list[GlossaryTerm] = Field(
        default_factory=list, description="正文里出现的专业名词及一句话简介；页面会在正文中加悬浮提示"
    )
    schedule: Schedule | None = Field(default=None, description="时间表；为空表示不排具体日期")
