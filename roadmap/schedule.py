"""排期：把学习路线排成含具体日期的时间表（默认仍然是不排日期的计划表）。"""

import re
from datetime import date, datetime, timedelta

from .schema import Roadmap, Schedule, ScheduleSlot

DEFAULT_STAGE_WEEKS = 2.0

WEEK_PATTERN = re.compile(r"(\d+(?:\.\d+)?)\s*(?:[-~到至]\s*(\d+(?:\.\d+)?))?\s*周")
HOURS_PATTERN = re.compile(r"每周\s*(\d+(?:\.\d+)?(?:\s*[-~到至]\s*\d+(?:\.\d+)?)?\s*小时)")


def parse_weeks(text: str | None) -> float:
    """从「2-3 周」这类描述里取周数：有区间取上限，避免排期偏紧。"""
    if not text:
        return DEFAULT_STAGE_WEEKS
    match = WEEK_PATTERN.search(text)
    if not match:
        return DEFAULT_STAGE_WEEKS
    return float(match.group(2) or match.group(1))


def parse_weekly_hours(text: str | None) -> str | None:
    """从「约 12 周（每周 10-15 小时）」里取出每周时长。"""
    if not text:
        return None
    match = HOURS_PATTERN.search(text)
    return match.group(1) if match else None


def parse_start(text: str | None) -> date:
    """解析开始日期；留空就用今天。"""
    if not text or not str(text).strip():
        return date.today()
    raw = str(text).strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"日期格式不对，应为 YYYY-MM-DD：{raw}")


def build_schedule(roadmap: Roadmap, start: date | None = None, weekly_hours: str | None = None) -> Roadmap:
    """按各阶段的 duration 依次排期，结果写进 roadmap.schedule。"""
    cursor = start or date.today()
    slots: list[ScheduleSlot] = []
    for stage in roadmap.stages:
        weeks = parse_weeks(stage.duration)
        days = max(1, round(weeks * 7))
        end = cursor + timedelta(days=days - 1)
        slots.append(
            ScheduleSlot(
                stage=stage.title,
                start=cursor.isoformat(),
                end=end.isoformat(),
                weeks=round(weeks, 1),
            )
        )
        cursor = end + timedelta(days=1)

    begin = date.fromisoformat(slots[0].start) if slots else cursor
    finish = date.fromisoformat(slots[-1].end) if slots else cursor
    roadmap.schedule = Schedule(
        start=begin.isoformat(),
        end=finish.isoformat(),
        weekly_hours=weekly_hours or parse_weekly_hours(roadmap.meta.duration),
        slots=slots,
    )
    return roadmap


def clear_schedule(roadmap: Roadmap) -> Roadmap:
    """去掉时间表，回到计划表形态。"""
    roadmap.schedule = None
    return roadmap


__all__ = ["build_schedule", "clear_schedule", "parse_start", "parse_weeks", "parse_weekly_hours"]
