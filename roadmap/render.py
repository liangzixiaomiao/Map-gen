"""把 Roadmap 数据渲染成自包含的单文件 HTML。"""

from datetime import datetime
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from .schema import Roadmap

TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"


def _env() -> Environment:
    return Environment(
        loader=FileSystemLoader(str(TEMPLATE_DIR)),
        autoescape=select_autoescape(["html", "j2"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )


def collect_stats(roadmap: Roadmap) -> dict[str, int]:
    points = [kp for stage in roadmap.stages for kp in stage.knowledge_points]
    return {
        "kp_total": len(points),
        "kp_must": sum(1 for kp in points if kp.priority == "must"),
        "books": sum(len(kp.books) for kp in points),
        "videos": sum(len(kp.videos) for kp in points),
    }


def render_html(roadmap: Roadmap) -> str:
    template = _env().get_template("roadmap.html.j2")
    return template.render(
        rm=roadmap,
        stats=collect_stats(roadmap),
        generated_at=datetime.now().strftime("%Y-%m-%d"),
    )


def render_roadmap(roadmap: Roadmap, out_path: Path) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(render_html(roadmap), encoding="utf-8")
    return out_path


def render_index(entries: list[dict], out_path: Path, title: str = "学习路线合集") -> Path:
    """entries: [{"title": ..., "href": ..., "summary": ...}]"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    template = _env().get_template("index.html.j2")
    html = template.render(
        title=title,
        entries=entries,
        generated_at=datetime.now().strftime("%Y-%m-%d"),
    )
    out_path.write_text(html, encoding="utf-8")
    return out_path
