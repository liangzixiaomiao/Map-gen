"""把 Roadmap 数据渲染成单文件 HTML、Markdown，或用本机浏览器转成 PDF。"""

import html
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from .glossary import merge as merge_glossary
from .schema import Roadmap

TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"
MATHJAX_FILE = Path(__file__).resolve().parent / "vendor" / "tex-svg-full.js"

# 行内 $...$、独立 $$...$$，以及 LaTeX 的 \(...\) / \[...\]
MATH_PATTERN = re.compile(r"\$\$.+?\$\$|\$[^$\n]+?\$|\\\(.+?\\\)|\\\[.+?\\\]", re.S)

MATHJAX_CONFIG = """<script>
window.MathJax = {
  tex: {
    inlineMath: [['$', '$'], ['\\\\(', '\\\\)']],
    displayMath: [['$$', '$$'], ['\\\\[', '\\\\]']]
  },
  svg: {fontCache: 'global'},
  options: {skipHtmlTags: ['script', 'noscript', 'style', 'textarea', 'pre', 'code']}
};
</script>"""


class PdfError(Exception):
    """HTML 转 PDF 失败（通常是找不到浏览器）。"""


def _env() -> Environment:
    return Environment(
        loader=FileSystemLoader(str(TEMPLATE_DIR)),
        autoescape=select_autoescape(["html", "j2"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )


def _markdown_env() -> Environment:
    """Markdown 是纯文本产物，不能做 HTML 转义，否则 & < > 会变成实体。"""
    return Environment(
        loader=FileSystemLoader(str(TEMPLATE_DIR)),
        autoescape=False,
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


def roadmap_text(roadmap: Roadmap) -> str:
    """把路线里所有会展示的文字拼起来，用于判断有没有公式。"""
    parts = [roadmap.meta.title, roadmap.meta.summary, *roadmap.tips]
    for item in roadmap.prerequisites:
        parts += [item.name, item.description or ""]
    for stage in roadmap.stages:
        parts += [stage.title, stage.goal, stage.duration or "", stage.checkpoint or ""]
        for kp in stage.knowledge_points:
            parts += [kp.name, kp.description, kp.practice or ""]
            for book in kp.books:
                parts += [book.title, book.author, book.edition, book.note or ""]
            for video in kp.videos:
                parts += [video.title, video.author or "", video.duration or "", video.note or ""]
    return "\n".join(parts)


def has_math(roadmap: Roadmap) -> bool:
    return bool(MATH_PATTERN.search(roadmap_text(roadmap)))


def mathjax_snippet() -> str:
    """把 MathJax 内嵌进页面：离线可用，SVG 输出不依赖字体文件。"""
    js = MATHJAX_FILE.read_text(encoding="utf-8").replace("</script", "<\\/script")
    return f"{MATHJAX_CONFIG}\n<script>\n{js}\n</script>\n"


def timeline_map(roadmap: Roadmap) -> dict:
    """阶段标题 → 排期，供模板在阶段标题旁显示起止日期。"""
    if not roadmap.schedule:
        return {}
    return {slot.stage: slot for slot in roadmap.schedule.slots}


def glossary_payload(roadmap: Roadmap) -> list[dict]:
    """页面用的术语表：本条路线的术语 + 全局术语库里出现在正文里的旧术语。"""
    try:
        roadmap = merge_glossary(roadmap)
    except (sqlite3.Error, OSError):
        pass  # 数据库被占用或不可写时，只用自己的术语
    return [{"term": item.term, "brief": item.brief} for item in roadmap.glossary]


def render_html(roadmap: Roadmap, mobile: bool = False) -> str:
    """mobile=True 时输出固定移动版式（桌面打开也居中显示手机布局）。"""
    template = _env().get_template("roadmap.html.j2")
    html = template.render(
        rm=roadmap,
        stats=collect_stats(roadmap),
        timeline=timeline_map(roadmap),
        glossary=glossary_payload(roadmap),
        mobile=mobile,
        generated_at=datetime.now().strftime("%Y-%m-%d"),
    )
    if has_math(roadmap):
        html = html.replace("</body>", mathjax_snippet() + "</body>", 1)
    return html


def render_roadmap(roadmap: Roadmap, out_path: Path, mobile: bool = False) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(render_html(roadmap, mobile=mobile), encoding="utf-8")
    return out_path


def _pick(html_text: str, pattern: str) -> str:
    match = re.search(pattern, html_text, re.S)
    return html.unescape(match.group(1)).strip() if match else ""


def index_entries(paths: list[Path], out_path: Path) -> list[dict]:
    """从若干路线 HTML 里取出标题、摘要和相对链接，供入口页使用。"""
    entries: list[dict] = []
    seen: set[Path] = set()
    for path in paths:
        resolved = path.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        title = _pick(text, r"<title>(.*?)</title>").replace(" · 学习路线", "") or path.stem
        summary = _pick(text, r'<p class="summary">(.*?)</p>')
        try:
            href = Path(os.path.relpath(resolved, out_path.resolve().parent)).as_posix()
        except ValueError:
            href = resolved.as_uri()
        entries.append({"title": title, "summary": summary, "href": href})
    return entries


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


def render_markdown(roadmap: Roadmap) -> str:
    template = _markdown_env().get_template("roadmap.md.j2")
    text = template.render(
        rm=roadmap,
        stats=collect_stats(roadmap),
        timeline=timeline_map(roadmap),
        generated_at=datetime.now().strftime("%Y-%m-%d"),
    )
    return re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"


def render_markdown_file(roadmap: Roadmap, out_path: Path) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(render_markdown(roadmap), encoding="utf-8")
    return out_path


def save_roadmap_json(roadmap: Roadmap, out_path: Path) -> Path:
    """把路线数据存成与产物同名的 .json，方便以后重新渲染或校验。"""
    data_path = Path(out_path).with_suffix(".json")
    data_path.parent.mkdir(parents=True, exist_ok=True)
    data_path.write_text(
        json.dumps(roadmap.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return data_path


def find_browser() -> str | None:
    """找本机的 Edge / Chrome，用来做无头打印。"""
    candidates: list[Path] = []
    if os.name == "nt":
        for env_name in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            base = os.environ.get(env_name)
            if not base:
                continue
            candidates.append(Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe")
            candidates.append(Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe")
    for name in ("msedge", "chrome", "google-chrome", "chromium"):
        found = shutil.which(name)
        if found:
            candidates.append(Path(found))
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


def render_pdf(roadmap: Roadmap, out_path: Path, mobile: bool = False) -> Path:
    """先渲染 HTML，再用无头浏览器打印成 PDF（不引入额外依赖）。"""
    browser = find_browser()
    if not browser:
        raise PdfError(
            "未找到 Edge 或 Chrome，无法转换 PDF；可以改用 --mk 输出 Markdown，"
            "或在浏览器里打开 HTML 后手动打印为 PDF"
        )

    out_path = out_path.resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="mapgen-") as tmp:
        tmp_dir = Path(tmp)
        html_file = tmp_dir / "roadmap.html"
        html_file.write_text(render_html(roadmap, mobile=mobile), encoding="utf-8")
        command = [
            browser,
            "--headless",
            "--disable-gpu",
            "--no-pdf-header-footer",
            f"--user-data-dir={tmp_dir / 'profile'}",
            f"--print-to-pdf={out_path}",
            html_file.as_uri(),
        ]
        try:
            result = subprocess.run(command, capture_output=True, timeout=120)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise PdfError(f"调用浏览器转换 PDF 失败：{exc}")

    if not out_path.is_file() or out_path.stat().st_size == 0:
        detail = (result.stderr or result.stdout).decode("utf-8", "replace").strip()[:300]
        raise PdfError("浏览器没有生成 PDF" + (f"：{detail}" if detail else ""))
    return out_path
