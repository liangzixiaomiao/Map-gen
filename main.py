#!/usr/bin/env python3
"""学习路线生成器 CLI。

    直接运行（或 map-gen.bat）        进入交互模式
    map-gen.bat "Python 后端开发"      快速生成一条路线
    python main.py validate -d x.json 校验 / 渲染已有数据
"""

import argparse
import json
import sys
import webbrowser
from pathlib import Path

from pydantic import ValidationError

from roadmap.agent import AgentError, RoadmapAgent
from roadmap.config import ConfigError, Settings, load_settings
from roadmap.llm import ChatClient, LLMError
from roadmap.prompts import build_prompts
from roadmap.render import collect_stats, render_roadmap
from roadmap.schema import Roadmap

ROOT = Path(__file__).resolve().parent
SUBCOMMANDS = {"validate", "render", "prompt", "generate"}


# ---------- 公共 ----------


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


def save_roadmap(roadmap: Roadmap, out: str | None, open_after: bool) -> Path:
    out_path = Path(out) if out else ROOT / "output" / f"{roadmap.meta.slug or 'roadmap'}.html"
    render_roadmap(roadmap, out_path)
    print(f"\n已生成：{out_path.resolve()}")
    print(f"  {describe(roadmap)}")
    if open_after:
        webbrowser.open(out_path.resolve().as_uri())
    return out_path


# ---------- 生成 ----------


def ask_questions(questions: list[dict]) -> str:
    """把 AI 的澄清问题打印出来，收集用户回答，拼成 notes。"""
    if not questions:
        return ""
    print("\n为了让路线更贴合，先确认几个问题：")
    answers: list[str] = []
    for index, item in enumerate(questions, start=1):
        text = item.get("question", "").strip()
        if not text:
            continue
        options = item.get("options") or []
        print(f"\n{index}. {text}")
        for option_index, option in enumerate(options, start=1):
            print(f"   {option_index}) {option}")
        hint = "输入序号或直接描述，回车跳过" if options else "直接描述，回车跳过"
        answer = input(f"   > ({hint}) ").strip()
        if answer.isdigit() and options and 1 <= int(answer) <= len(options):
            answer = options[int(answer) - 1]
        if answer:
            answers.append(f"- {text}\n  {answer}")
    return "\n".join(answers)


def run_generation(
    settings: Settings,
    topic: str,
    audience: str | None = None,
    duration: str | None = None,
    notes: str = "",
    out: str | None = None,
    open_after: bool = True,
) -> Roadmap:
    agent = RoadmapAgent(ChatClient(settings))
    print(f"正在生成「{topic}」的学习路线（模型：{settings.model}），内容较多请稍等…")
    roadmap = agent.generate(topic, audience=audience, duration=duration, notes=notes)
    save_roadmap(roadmap, out, open_after=open_after)
    return roadmap


def run_quick(args: argparse.Namespace) -> None:
    settings = load_settings(args.api_key, args.base)
    run_generation(
        settings=settings,
        topic=args.topic,
        audience=args.audience,
        duration=args.duration,
        notes=args.notes or "",
        out=args.out,
        open_after=not args.no_open,
    )


def run_interactive(args: argparse.Namespace) -> None:
    settings = load_settings(args.api_key, args.base)
    print("Map-gen · 学习路线生成器")
    print(f"模型：{settings.model} @ {settings.base_url}")
    print("直接回车退出。\n")

    while True:
        try:
            topic = input("想学什么？> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n已退出。")
            return
        if not topic:
            print("已退出。")
            return

        try:
            agent = RoadmapAgent(ChatClient(settings))
            print("正在判断主题是否需要补充信息…")
            questions = agent.clarify(topic)
            notes = ask_questions(questions)

            print(f"\n正在生成「{topic}」的学习路线（模型：{settings.model}），内容较多请稍等…")
            roadmap = agent.generate(topic, notes=notes)
            save_roadmap(roadmap, args.out, open_after=not args.no_open)
        except (LLMError, AgentError, ConfigError) as exc:
            print(f"生成失败：{exc}")
        except (EOFError, KeyboardInterrupt):
            print("\n已取消本次生成。")

        try:
            again = input("\n继续生成另一条路线？(y/N) > ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print("\n已退出。")
            return
        if again not in {"y", "yes", "是"}:
            print("已退出。")
            return


# ---------- 已有数据的校验 / 渲染 ----------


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


# ---------- 参数 ----------


def add_generate_options(parser: argparse.ArgumentParser, positional: bool) -> None:
    if positional:
        parser.add_argument("topic", nargs="?", help="想学习的主题，例如“Python 后端开发”；留空进入交互模式")
    else:
        parser.add_argument("-t", "--topic", required=True, help="想学习的主题")
    parser.add_argument("--audience", help="目标人群，例如“零基础”")
    parser.add_argument("--duration", help="可投入时间，例如“每周 10 小时”")
    parser.add_argument("--notes", help="额外要求")
    parser.add_argument("--api-key", help="本次使用的 API Key，缺省读取 .env 或环境变量")
    parser.add_argument("--base", "-base", dest="base", help="本次使用的模型接口地址，如 https://api.deepseek.com/v1")
    parser.add_argument("-o", "--out", help="输出路径，默认 output/<slug>.html")
    parser.add_argument("--no-open", action="store_true", help="生成后不自动打开浏览器")


def build_quick_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="map-gen",
        description="学习路线生成器：不带参数进入交互模式，带主题参数直接生成。",
        epilog="其他命令：validate / render / prompt / generate，详见 python main.py <命令> -h",
    )
    add_generate_options(parser, positional=True)
    return parser


def build_cli() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="map-gen", description="学习路线生成器")
    sub = parser.add_subparsers(dest="command")

    p_generate = sub.add_parser("generate", help="直接生成一条学习路线")
    add_generate_options(p_generate, positional=False)
    p_generate.set_defaults(func=run_quick)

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


def configure_stdio() -> None:
    for stream in (sys.stdout, sys.stdin):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")


def main() -> None:
    configure_stdio()
    argv = sys.argv[1:]
    try:
        if argv and argv[0] in SUBCOMMANDS:
            args = build_cli().parse_args(argv)
            if getattr(args, "func", None):
                args.func(args)
            else:
                build_cli().print_help()
            return

        args = build_quick_parser().parse_args(argv)
        if args.topic:
            run_quick(args)
        else:
            run_interactive(args)
    except (ConfigError, LLMError, AgentError) as exc:
        raise SystemExit(f"出错了：{exc}")
    except KeyboardInterrupt:
        raise SystemExit("\n已取消。")


if __name__ == "__main__":
    main()
