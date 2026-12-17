#!/usr/bin/env python3
"""学习路线生成器 CLI：校验数据、渲染页面、导出给 AI 的 prompt。

示例：
    python main.py validate -d examples/python-backend.json
    python main.py render -d examples/python-backend.json --open
    python main.py prompt -t "Python 后端开发" --out prompt.md
"""

import argparse
import json
import sys
import webbrowser
from pathlib import Path

from pydantic import ValidationError

from roadmap.prompts import build_prompts
from roadmap.render import collect_stats, render_roadmap
from roadmap.schema import Roadmap

ROOT = Path(__file__).resolve().parent


def load_roadmap(path: Path) -> Roadmap:
    if not path.exists():
        raise SystemExit(f"找不到数据文件：{path}")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SystemExit(f"JSON 解析失败（第 {exc.lineno} 行第 {exc.colno} 列）：{exc.msg}")
    try:
        return Roadmap.model_validate(raw)
    except ValidationError as exc:
        lines = ["数据校验失败，请修正以下字段："]
        for err in exc.errors():
            loc = ".".join(str(part) for part in err["loc"]) or "(根节点)"
            lines.append(f"  - {loc}: {err['msg']}")
        raise SystemExit("\n".join(lines))


def describe(roadmap: Roadmap) -> str:
    stats = collect_stats(roadmap)
    return (
        f"{roadmap.meta.title}｜{len(roadmap.stages)} 个阶段 / "
        f"{stats['kp_total']} 个知识点（必备 {stats['kp_must']}）/ "
        f"{stats['books']} 本书 / {stats['videos']} 门课"
    )


def cmd_validate(args: argparse.Namespace) -> None:
    roadmap = load_roadmap(Path(args.data))
    print(f"校验通过：{describe(roadmap)}")


def cmd_render(args: argparse.Namespace) -> None:
    roadmap = load_roadmap(Path(args.data))
    default_name = f"{roadmap.meta.slug or 'roadmap'}.html"
    out_path = Path(args.out) if args.out else ROOT / "output" / default_name
    render_roadmap(roadmap, out_path)
    print(f"已生成：{out_path.resolve()}")
    if args.open:
        webbrowser.open(out_path.resolve().as_uri())


def cmd_prompt(args: argparse.Namespace) -> None:
    system, user = build_prompts(
        topic=args.topic,
        audience=args.audience,
        duration=args.duration,
        notes=args.notes,
    )
    text = f"===== system =====\n\n{system}\n===== user =====\n\n{user}\n"
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"prompt 已写入：{Path(args.out).resolve()}")
    else:
        print(text)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="map-gen", description="学习路线生成器（数据 + 模板，不调用模型）")
    sub = parser.add_subparsers(dest="command")

    p_validate = sub.add_parser("validate", help="校验一份学习路线 JSON")
    p_validate.add_argument("-d", "--data", required=True, help="JSON 数据文件路径")
    p_validate.set_defaults(func=cmd_validate)

    p_render = sub.add_parser("render", help="渲染成单文件 HTML")
    p_render.add_argument("-d", "--data", required=True, help="JSON 数据文件路径")
    p_render.add_argument("-o", "--out", help="输出路径，默认 output/<slug>.html")
    p_render.add_argument("--open", action="store_true", help="生成后用默认浏览器打开")
    p_render.set_defaults(func=cmd_render)

    p_prompt = sub.add_parser("prompt", help="生成交给 AI 的 system/user prompt")
    p_prompt.add_argument("-t", "--topic", required=True, help="学习主题")
    p_prompt.add_argument("--audience", default="未指定（按零基础设计）", help="目标人群")
    p_prompt.add_argument("--duration", default="未指定（按每周 10-15 小时设计）", help="可投入时间")
    p_prompt.add_argument("--notes", default="", help="额外要求")
    p_prompt.add_argument("-o", "--out", help="写入文件，默认打印到终端")
    p_prompt.set_defaults(func=cmd_prompt)

    return parser


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = build_parser()
    args = parser.parse_args()
    if not getattr(args, "func", None):
        parser.print_help()
        return
    args.func(args)


if __name__ == "__main__":
    main()
