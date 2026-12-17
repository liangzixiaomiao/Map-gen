#!/usr/bin/env python3
"""学习路线生成器 CLI。

    map-gen                            交互模式
    map-gen "Python 后端开发"           快速生成一条路线
    map-gen pool [-add/-rm/-gui]        查看 / 编辑知识池
    map-gen index a.html b.html         生成入口合集页
"""

import argparse
import html
import json
import os
import re
import sys
import threading
import webbrowser
from pathlib import Path

from pydantic import ValidationError

from roadmap import store
from roadmap.agent import AgentError, RoadmapAgent
from roadmap.config import ConfigError, Settings, load_settings, save_api_key
from roadmap.gui import launch_pool_gui, pick_html_files
from roadmap.llm import ChatClient, LLMError
from roadmap.pool import apply_pool
from roadmap.prompts import build_prompts
from roadmap.render import collect_stats, render_index, render_roadmap
from roadmap.schema import Roadmap
from roadmap.server import DEFAULT_PORT, start_server

ROOT = Path(__file__).resolve().parent
SUBCOMMANDS = {"validate", "render", "prompt", "generate", "pool", "index", "serve"}
# 允许 map-gen -pool 这种写法，等价于 map-gen pool
ALIASES = {f"-{name}": name for name in SUBCOMMANDS}

_SERVERS: dict[Path, tuple] = {}


# ---------- 通用 ----------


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


def load_pooled() -> list[str]:
    conn = store.connect()
    try:
        return store.pool_names(conn)
    finally:
        conn.close()


def resolve_settings(api_key: str | None, base: str | None) -> Settings:
    """读取模型配置；没有可用 Key 时当场询问并写入 .env。"""
    try:
        return load_settings(api_key, base)
    except ConfigError as exc:
        print("未检测到可用的 API Key。")
        try:
            entered = input("请输入 API Key（回车取消）：").strip()
        except (EOFError, KeyboardInterrupt):
            raise exc
        if not entered:
            raise exc
        saved = save_api_key(entered)
        print(f"已保存到 {saved}，下次启动会自动使用。")
        return load_settings(entered, base)


def ensure_server(docroot: Path) -> tuple | None:
    """按需启动本地服务（按文档根目录缓存）；失败时返回 None，页面退化为浏览器本地存储。"""
    docroot = docroot.resolve()
    if docroot not in _SERVERS:
        try:
            _SERVERS[docroot] = start_server(directory=docroot)
        except OSError as exc:
            print(f"  ! 本地服务启动失败（{exc}），进度只保存在浏览器里")
            return None
    return _SERVERS[docroot]


def open_page(path: Path, use_server: bool = True) -> bool:
    """打开页面，返回是否走了本地服务。"""
    target = path.resolve()
    if use_server:
        docroot = ROOT if target.is_relative_to(ROOT) else target.parent
        started = ensure_server(docroot)
        if started is not None:
            port = started[1]
            rel = target.relative_to(docroot).as_posix()
            url = f"http://127.0.0.1:{port}/{rel}"
            webbrowser.open(url)
            print(f"  页面地址：{url}")
            return True
    webbrowser.open(target.as_uri())
    return False


def save_roadmap(roadmap: Roadmap, out: str | None, open_after: bool, serve: bool = True) -> Path:
    out_path = Path(out) if out else Path.cwd() / f"{roadmap.meta.slug or 'roadmap'}.html"
    render_roadmap(roadmap, out_path)
    print(f"\n已生成：{out_path.resolve()}")
    print(f"  {describe(roadmap)}")
    if open_after:
        if open_page(out_path, use_server=serve):
            print("  勾选进度会写入 data/mapgen.db")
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


def generate_once(
    settings: Settings,
    topic: str,
    audience: str | None = None,
    duration: str | None = None,
    notes: str = "",
    out: str | None = None,
    open_after: bool = True,
    serve: bool = True,
) -> Roadmap:
    pooled = load_pooled()
    if pooled:
        print(f"知识池里有 {len(pooled)} 条已掌握知识，本次生成会跳过它们。")
    print(f"正在生成「{topic}」的学习路线（模型：{settings.model}），内容较多请稍等…")
    agent = RoadmapAgent(ChatClient(settings))
    roadmap = agent.generate(topic, audience=audience, duration=duration, notes=notes, pooled=pooled)
    roadmap = apply_pool(roadmap, pooled)
    save_roadmap(roadmap, out, open_after=open_after, serve=serve)
    return roadmap


def run_quick(args: argparse.Namespace) -> None:
    settings = resolve_settings(args.api_key, args.base)
    generate_once(
        settings=settings,
        topic=args.topic,
        audience=args.audience,
        duration=args.duration,
        notes=args.notes or "",
        out=args.out,
        open_after=not args.no_open,
        serve=not args.no_serve,
    )
    if _SERVERS:
        print("\n本地服务运行中（进度与知识池会写入 data/mapgen.db）；按 Ctrl+C 结束。")
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            print("\n已退出。")


def run_interactive(args: argparse.Namespace) -> None:
    settings = resolve_settings(args.api_key, args.base)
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
            generate_once(
                settings=settings,
                topic=topic,
                notes=notes,
                out=args.out,
                open_after=not args.no_open,
                serve=not args.no_serve,
            )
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


# ---------- 已有数据 ----------


def cmd_validate(args: argparse.Namespace) -> None:
    roadmap = load_roadmap(Path(args.data))
    print(f"校验通过：{describe(roadmap)}")


def cmd_render(args: argparse.Namespace) -> None:
    roadmap = load_roadmap(Path(args.data))
    pooled = load_pooled()
    if pooled:
        roadmap = apply_pool(roadmap, pooled)
    default_name = f"{roadmap.meta.slug or 'roadmap'}.html"
    out_path = Path(args.out) if args.out else Path.cwd() / default_name
    render_roadmap(roadmap, out_path)
    print(f"已生成：{out_path.resolve()}")
    if args.open:
        open_page(out_path, use_server=True)


def cmd_prompt(args: argparse.Namespace) -> None:
    system, user = build_prompts(
        topic=args.topic,
        audience=args.audience,
        duration=args.duration,
        notes=args.notes,
        pooled=load_pooled() if args.with_pool else None,
    )
    text = f"===== system =====\n\n{system}\n===== user =====\n\n{user}\n"
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"prompt 已写入：{Path(args.out).resolve()}")
    else:
        print(text)


# ---------- 知识池 ----------


def cmd_pool(args: argparse.Namespace) -> None:
    conn = store.connect()
    try:
        if args.add or args.rm:
            for name in args.add or []:
                if store.add_to_pool(conn, name, source="CLI"):
                    print(f"已加入知识池：{name}")
                else:
                    print(f"已存在，跳过：{name}")
            for name in args.rm or []:
                if store.remove_from_pool(conn, name):
                    print(f"已从知识池删除：{name}")
                else:
                    print(f"知识池中没有：{name}")
            if not args.gui:
                return

        if not args.gui:
            items = store.list_pool(conn)
            if not items:
                print("知识池是空的。用 map-gen pool -add \"知识点\" 添加。")
                return
            print(f"知识池共 {len(items)} 条：")
            for index, item in enumerate(items, start=1):
                print(f"  {index:>2}. {item['name']}（来源：{item['source'] or '-'}，{item['created_at']}）")
    finally:
        conn.close()

    if args.gui:
        launch_pool_gui()


# ---------- 入口页 ----------


def _pick(html_text: str, pattern: str) -> str:
    match = re.search(pattern, html_text, re.S)
    return html.unescape(match.group(1)).strip() if match else ""


def cmd_index(args: argparse.Namespace) -> None:
    paths = [Path(raw) for raw in args.paths]
    if args.gui:
        picked = pick_html_files(Path.cwd())
        if not picked:
            print("未选择任何文件，已取消。")
            return
        paths.extend(picked)
    if not paths:
        raise SystemExit("请至少给一个 HTML 路径，或用 -gui 选择文件")

    out_path = Path(args.out) if args.out else Path.cwd() / "index.html"
    entries = []
    seen: set[Path] = set()
    for path in paths:
        resolved = path.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        if not path.exists():
            print(f"  ! 跳过不存在的文件：{path}")
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        title = _pick(text, r"<title>(.*?)</title>").replace(" · 学习路线", "") or path.stem
        summary = _pick(text, r'<p class="summary">(.*?)</p>')
        try:
            href = Path(os.path.relpath(resolved, out_path.resolve().parent)).as_posix()
        except ValueError:
            href = resolved.as_uri()
        entries.append({"title": title, "summary": summary, "href": href})

    if not entries:
        raise SystemExit("没有可用的 HTML 文件")

    render_index(entries, out_path, args.title)
    print(f"已生成：{out_path.resolve()}（{len(entries)} 个入口）")
    if not args.no_open:
        open_page(out_path, use_server=not args.no_serve)


def cmd_serve(args: argparse.Namespace) -> None:
    try:
        server = start_server(args.port)
    except OSError as exc:
        raise SystemExit(f"本地服务启动失败：{exc}")
    _SERVERS[ROOT] = server
    print(f"本地服务已启动：http://127.0.0.1:{server[1]}")
    print("按 Ctrl+C 结束。")
    if args.path:
        path = Path(args.path)
        if not path.exists():
            raise SystemExit(f"找不到文件：{args.path}")
        open_page(path, use_server=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        print("\n已退出。")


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
    parser.add_argument("-o", "--out", help="输出路径，默认当前目录 <slug>.html")
    parser.add_argument("--no-open", action="store_true", help="生成后不自动打开浏览器")
    parser.add_argument("--no-serve", action="store_true", help="不启动本地服务，直接以文件方式打开")


def build_quick_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="map-gen",
        description="学习路线生成器：不带参数进入交互模式，带主题参数直接生成。",
        epilog="子命令：pool / index / serve / render / prompt / validate / generate，例如 map-gen pool -gui、map-gen index -gui",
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
    p_render.add_argument("-o", "--out", help="输出路径，默认当前目录 <slug>.html")
    p_render.add_argument("--open", action="store_true", help="生成后用浏览器打开")
    p_render.set_defaults(func=cmd_render)

    p_prompt = sub.add_parser("prompt", help="生成交给 AI 的 system/user prompt")
    p_prompt.add_argument("-t", "--topic", required=True, help="学习主题")
    p_prompt.add_argument("--audience", default="未指定（按零基础设计）", help="目标人群")
    p_prompt.add_argument("--duration", default="未指定（按每周 10-15 小时设计）", help="可投入时间")
    p_prompt.add_argument("--notes", default="", help="额外要求")
    p_prompt.add_argument("--with-pool", action="store_true", help="把知识池里的已掌握知识一起带上")
    p_prompt.add_argument("-o", "--out", help="写入文件，默认打印到终端")
    p_prompt.set_defaults(func=cmd_prompt)

    p_pool = sub.add_parser("pool", help="查看 / 编辑知识池")
    p_pool.add_argument("-add", "--add", action="append", metavar="知识点", help="加入知识池，可重复")
    p_pool.add_argument("-rm", "--rm", action="append", metavar="知识点", help="从知识池删除，可重复")
    p_pool.add_argument("-gui", "--gui", action="store_true", help="打开可视化编辑窗口")
    p_pool.set_defaults(func=cmd_pool)

    p_index = sub.add_parser("index", help="根据若干 HTML 生成入口合集页")
    p_index.add_argument("paths", nargs="*", help="HTML 文件路径，可写多个")
    p_index.add_argument("-gui", "--gui", action="store_true", help="弹窗浏览并勾选 HTML 文件")
    p_index.add_argument("-o", "--out", help="输出路径，默认当前目录 index.html")
    p_index.add_argument("--title", default="学习路线合集", help="页面标题")
    p_index.add_argument("--no-open", action="store_true", help="生成后不打开浏览器")
    p_index.add_argument("--no-serve", action="store_true", help="不启动本地服务")
    p_index.set_defaults(func=cmd_index)

    p_serve = sub.add_parser("serve", help="启动本地服务（进度 / 知识池需要它才能写库）")
    p_serve.add_argument("path", nargs="?", help="启动后顺便打开的页面，例如 output/python-backend.html")
    p_serve.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"端口，默认 {DEFAULT_PORT}")
    p_serve.set_defaults(func=cmd_serve)

    return parser


def configure_stdio() -> None:
    for stream in (sys.stdout, sys.stdin):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")


def main() -> None:
    configure_stdio()
    argv = sys.argv[1:]
    if argv:
        command = ALIASES.get(argv[0], argv[0])
        if command in SUBCOMMANDS:
            argv = [command] + argv[1:]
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
