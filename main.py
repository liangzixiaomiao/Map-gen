#!/usr/bin/env python3
"""学习路线生成器。

    map-gen                            打开图形界面（双击 map-gen.bat 同效）
    map-gen cli                        命令行交互模式
    map-gen "Python 后端开发"           快速生成一条路线
    map-gen "Rust" --timeline           生成含具体日期的时间表
    map-gen schedule -d x.json          给已有 JSON 补时间表
    map-gen pool [-add/-rm/-gui]        查看 / 编辑知识池
    map-gen index a.html b.html         生成入口合集页
"""

import argparse
import json
import sys
import threading
import webbrowser
from pathlib import Path

from pydantic import ValidationError

from roadmap import linkcheck, store
from roadmap.agent import AgentError, RoadmapAgent
from roadmap.config import ConfigError, Settings, load_settings, save_api_key
from roadmap.gui import launch_pool_gui, pick_html_files
from roadmap.llm import ChatClient, LLMError
from roadmap.pool import apply_pool
from roadmap.prompts import build_prompts
from roadmap.render import (
    PdfError,
    collect_stats,
    index_entries,
    render_index,
    render_markdown_file,
    render_pdf,
    render_roadmap,
    save_roadmap_json,
)
from roadmap.schema import Roadmap
from roadmap.schedule import build_schedule, parse_start
from roadmap.server import DEFAULT_PORT, start_server

ROOT = Path(__file__).resolve().parent
SUBCOMMANDS = {
    "validate",
    "render",
    "prompt",
    "generate",
    "pool",
    "glossary",
    "check",
    "index",
    "serve",
    "gui",
    "cli",
    "schedule",
}
# 允许 map-gen -pool 这种写法，等价于 map-gen pool
ALIASES = {f"-{name}": name for name in SUBCOMMANDS}

# 输出格式 → 默认文件后缀
FORMATS = {"html": ".html", "markdown": ".md", "pdf": ".pdf"}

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


def picked_format(args: argparse.Namespace) -> str:
    """--pdf / --mk 优先，都没有时输出 HTML。"""
    if getattr(args, "pdf", False):
        return "pdf"
    if getattr(args, "mk", False):
        return "markdown"
    return "html"


def write_roadmap(roadmap: Roadmap, out_path: Path, fmt: str = "html", mobile: bool = False) -> Path:
    if fmt == "pdf":
        return render_pdf(roadmap, out_path)
    if fmt == "markdown":
        return render_markdown_file(roadmap, out_path)
    return render_roadmap(roadmap, out_path, mobile=mobile)


def save_roadmap(
    roadmap: Roadmap,
    out: str | None,
    open_after: bool,
    serve: bool = True,
    fmt: str = "html",
    mobile: bool = False,
) -> Path:
    out_path = Path(out) if out else Path.cwd() / f"{roadmap.meta.slug or 'roadmap'}{FORMATS[fmt]}"
    write_roadmap(roadmap, out_path, fmt, mobile=mobile)
    data_path = save_roadmap_json(roadmap, out_path)
    print(f"\n已生成：{out_path.resolve()}")
    print(f"  数据文件：{data_path.resolve()}")
    print(f"  {describe(roadmap)}")
    if open_after:
        if fmt == "html":
            if open_page(out_path, use_server=serve):
                print("  勾选进度会写入 data/mapgen.db")
        elif fmt == "pdf":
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


def generate_once(
    settings: Settings,
    topic: str,
    audience: str | None = None,
    duration: str | None = None,
    notes: str = "",
    out: str | None = None,
    open_after: bool = True,
    serve: bool = True,
    fmt: str = "html",
    timeline: bool = False,
    start: str | None = None,
    weekly_hours: str | None = None,
    mobile: bool = False,
) -> Roadmap:
    pooled = load_pooled()
    if pooled:
        print(f"知识池里有 {len(pooled)} 条已掌握知识，本次生成会跳过它们。")
    print(f"正在生成「{topic}」的学习路线（模型：{settings.model}），内容较多请稍等…")
    agent = RoadmapAgent(ChatClient(settings))
    roadmap = agent.generate(topic, audience=audience, duration=duration, notes=notes, pooled=pooled)
    roadmap = apply_pool(roadmap, pooled)
    if timeline:
        try:
            begin = parse_start(start)
        except ValueError as exc:
            raise SystemExit(str(exc))
        roadmap = build_schedule(roadmap, begin, weekly_hours=weekly_hours)
        print(f"时间表：{roadmap.schedule.start} → {roadmap.schedule.end}")
    save_roadmap(roadmap, out, open_after=open_after, serve=serve, fmt=fmt, mobile=mobile)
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
        fmt=picked_format(args),
        timeline=args.timeline,
        start=args.start,
        weekly_hours=args.weekly_hours,
        mobile=getattr(args, "mobile", False),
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
                fmt=picked_format(args),
                timeline=args.timeline,
                start=args.start,
                weekly_hours=args.weekly_hours,
                mobile=getattr(args, "mobile", False),
            )
        except (LLMError, AgentError, ConfigError, PdfError) as exc:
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
    fmt = picked_format(args)
    default_name = f"{roadmap.meta.slug or 'roadmap'}{FORMATS[fmt]}"
    out_path = Path(args.out) if args.out else Path.cwd() / default_name
    write_roadmap(roadmap, out_path, fmt, mobile=getattr(args, "mobile", False))
    print(f"已生成：{out_path.resolve()}")
    if args.open:
        if fmt == "html":
            open_page(out_path, use_server=True)
        elif fmt == "pdf":
            webbrowser.open(out_path.resolve().as_uri())


def cmd_schedule(args: argparse.Namespace) -> None:
    """给已有路线 JSON 补上时间表，默认顺手渲染一份页面。"""
    roadmap = load_roadmap(Path(args.data))
    try:
        begin = parse_start(args.start)
    except ValueError as exc:
        raise SystemExit(str(exc))
    build_schedule(roadmap, begin, weekly_hours=args.weekly_hours)

    out = Path(args.out) if args.out else Path(args.data).with_suffix(".timeline.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(roadmap.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"已排期：{roadmap.schedule.start} → {roadmap.schedule.end}")
    print(f"  数据文件：{out.resolve()}")
    if args.no_render:
        return

    fmt = picked_format(args)
    target = out.with_suffix(FORMATS[fmt])
    write_roadmap(roadmap, target, fmt, mobile=getattr(args, "mobile", False))
    print(f"已生成：{target.resolve()}")
    if args.open:
        if fmt == "html":
            open_page(target, use_server=True)
        elif fmt == "pdf":
            webbrowser.open(target.resolve().as_uri())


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
        if args.dedupe:
            merged = store.dedupe_pool(conn)
            if merged:
                for item in merged:
                    print(f"已合并：{item['name']} → {item['merged_into']}")
            else:
                print("知识池没有可合并的重复项。")
            if not args.gui:
                return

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


# ---------- 链接体检 ----------


def cmd_check(args: argparse.Namespace) -> None:
    roadmap = load_roadmap(Path(args.data))
    links = linkcheck.collect(roadmap)
    if not links:
        print("这条路线里没有可检查的链接：书籍可以不填链接，网课必须有链接。")
        return

    print(f"检查 {len(links)} 个链接（单个超时 {args.timeout:g} 秒，并发 {args.workers}）…")
    results = linkcheck.run(roadmap, timeout=args.timeout, workers=args.workers)
    counts = {status: 0 for status in linkcheck.STATUS_TEXT}
    for item in results:
        counts[item["status"]] += 1
        print(f"  [{linkcheck.STATUS_TEXT[item['status']]}] {item['kind']}《{item['title']}》")
        print(f"         {item['url']}（{item['detail']}）")
        if item["status"] != linkcheck.OK:
            print(f"         位置：{item['where']}")

    print(
        f"\n汇总：可用 {counts[linkcheck.OK]} / 未知 {counts[linkcheck.UNKNOWN]} / "
        f"失效 {counts[linkcheck.BAD]}"
    )
    if counts[linkcheck.UNKNOWN]:
        print("「未知」通常是站点拒绝自动访问或网络问题，建议自己点一次确认。")
    if counts[linkcheck.BAD]:
        raise SystemExit(1)


# ---------- 术语库 ----------


def cmd_glossary(args: argparse.Namespace) -> None:
    conn = store.connect()
    try:
        if args.add:
            for raw in args.add:
                term, _, brief = raw.partition("=")
                if not term.strip() or not brief.strip():
                    print(f"格式应为 术语=一句话解释，已跳过：{raw}")
                    continue
                if store.save_glossary(conn, term, brief, source="CLI"):
                    print(f"已写入术语库：{term.strip()}")
                else:
                    print(f"没有变化，跳过：{term.strip()}")
            if not args.rm and not args.search:
                return

        if args.rm:
            for term in args.rm:
                if store.remove_glossary(conn, term):
                    print(f"已从术语库删除：{term}")
                else:
                    print(f"术语库中没有：{term}")
            if not args.search:
                return

        items = store.search_glossary(conn, args.search) if args.search else store.list_glossary(conn)
        if not items:
            hint = f"没有匹配「{args.search}」的术语。" if args.search else "术语库是空的。"
            print(hint)
            print("生成路线时会自动收录 glossary；也可以用 map-gen glossary -add \"ORM=对象关系映射\" 手动加。")
            return
        label = f"匹配「{args.search}」的术语" if args.search else "术语库"
        print(f"{label}共 {len(items)} 条：")
        for index, item in enumerate(items, start=1):
            print(f"  {index:>2}. {item['term']}：{item['brief']}（来源：{item['source'] or '-'}）")
    finally:
        conn.close()


# ---------- 入口页 ----------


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
    existing = []
    for path in paths:
        if path.exists():
            existing.append(path)
        else:
            print(f"  ! 跳过不存在的文件：{path}")
    entries = index_entries(existing, out_path)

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


# ---------- 图形界面 ----------


def cmd_gui(args: argparse.Namespace) -> None:
    try:
        from roadmap.gui_app import launch_gui
    except ImportError as exc:
        raise SystemExit(
            "图形界面依赖 pywebview，先执行：python -m pip install -r requirements.txt\n"
            f"（原始错误：{exc}）"
        )
    try:
        launch_gui()
    except Exception as exc:  # WebView2 未安装等情况由 pywebview 直接抛出
        raise SystemExit(f"图形界面启动失败：{exc}")


# ---------- 参数 ----------


def add_generate_options(parser: argparse.ArgumentParser, positional: bool, with_topic: bool = True) -> None:
    if positional:
        parser.add_argument("topic", nargs="?", help="想学习的主题，例如“Python 后端开发”；留空进入交互模式")
    elif with_topic:
        parser.add_argument("-t", "--topic", required=True, help="想学习的主题")
    parser.add_argument("--audience", help="目标人群，例如“零基础”")
    parser.add_argument("--duration", help="可投入时间，例如“每周 10 小时”")
    parser.add_argument("--notes", help="额外要求")
    parser.add_argument("--api-key", help="本次使用的 API Key，缺省读取 .env 或环境变量")
    parser.add_argument("--base", "-base", dest="base", help="本次使用的模型接口地址，如 https://api.deepseek.com/v1")
    parser.add_argument("-o", "--out", help="输出路径，默认当前目录 <slug>.html（--mk 为 .md，--pdf 为 .pdf）")
    parser.add_argument("--no-open", action="store_true", help="生成后不自动打开浏览器")
    parser.add_argument("--no-serve", action="store_true", help="不启动本地服务，直接以文件方式打开")
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--pdf", action="store_true", help="渲染为 PDF（调用本机 Edge / Chrome 打印）")
    output.add_argument("--mk", action="store_true", help="渲染为 Markdown")
    parser.add_argument("--timeline", action="store_true", help="按时间表生成：各阶段排到具体日期（默认只排顺序）")
    parser.add_argument("--start", help="时间表开始日期 YYYY-MM-DD，默认今天（配合 --timeline）")
    parser.add_argument("--weekly-hours", dest="weekly_hours", help="时间表里显示的每周投入，如“10 小时”")
    parser.add_argument("--mobile", action="store_true", help="输出固定移动版式：手机打开更顺手（仅对 HTML 生效）")


def build_quick_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="map-gen",
        description="学习路线生成器：不带参数进入交互模式，带主题参数直接生成。",
        epilog="子命令：gui / cli / pool / glossary / check / index / serve / render / schedule / prompt / validate / generate，例如 map-gen gui、map-gen pool -gui",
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

    p_render = sub.add_parser("render", help="渲染成单文件 HTML / Markdown / PDF")
    p_render.add_argument("-d", "--data", required=True, help="JSON 数据文件路径")
    p_render.add_argument("-o", "--out", help="输出路径，默认当前目录 <slug>.html（--mk 为 .md，--pdf 为 .pdf）")
    p_render.add_argument("--open", action="store_true", help="生成后用浏览器打开（Markdown 不打开）")
    p_render_output = p_render.add_mutually_exclusive_group()
    p_render_output.add_argument("--pdf", action="store_true", help="渲染为 PDF（调用本机 Edge / Chrome 打印）")
    p_render_output.add_argument("--mk", action="store_true", help="渲染为 Markdown")
    p_render.add_argument("--mobile", action="store_true", help="输出固定移动版式（仅对 HTML 生效）")
    p_render.set_defaults(func=cmd_render)

    p_schedule = sub.add_parser("schedule", help="给已有 JSON 补上时间表（具体日期）")
    p_schedule.add_argument("-d", "--data", required=True, help="JSON 数据文件路径")
    p_schedule.add_argument("-o", "--out", help="排期后的 JSON 路径，默认 <原名>.timeline.json")
    p_schedule.add_argument("--start", help="开始日期 YYYY-MM-DD，默认今天")
    p_schedule.add_argument("--weekly-hours", dest="weekly_hours", help="每周投入，如“10 小时”")
    p_schedule.add_argument("--open", action="store_true", help="生成后用浏览器打开")
    p_schedule.add_argument("--no-render", action="store_true", help="只写 JSON，不渲染页面")
    p_schedule_output = p_schedule.add_mutually_exclusive_group()
    p_schedule_output.add_argument("--pdf", action="store_true", help="渲染为 PDF")
    p_schedule_output.add_argument("--mk", action="store_true", help="渲染为 Markdown")
    p_schedule.add_argument("--mobile", action="store_true", help="输出固定移动版式（仅对 HTML 生效）")
    p_schedule.set_defaults(func=cmd_schedule)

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
    p_pool.add_argument("--dedupe", action="store_true", help="合并算同一个知识点的重复条目")
    p_pool.set_defaults(func=cmd_pool)

    p_glossary = sub.add_parser("glossary", help="查看 / 编辑全局术语库（跨路线复用专业名词简介）")
    p_glossary.add_argument("-add", "--add", action="append", metavar="术语=解释", help="写入或修改一条术语，可重复")
    p_glossary.add_argument("-rm", "--rm", action="append", metavar="术语", help="从术语库删除，可重复")
    p_glossary.add_argument("-s", "--search", metavar="关键词", help="按术语或解释搜索")
    p_glossary.set_defaults(func=cmd_glossary)

    p_check = sub.add_parser("check", help="检查路线里的书籍 / 课程链接是否还能打开")
    p_check.add_argument("-d", "--data", required=True, help="JSON 数据文件路径")
    p_check.add_argument("--timeout", type=float, default=8, help="单个链接超时秒数，默认 8")
    p_check.add_argument("--workers", type=int, default=8, help="并发数，默认 8")
    p_check.set_defaults(func=cmd_check)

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

    p_gui = sub.add_parser("gui", help="打开图形界面（生成 / 知识池 / 索引 / 导出）")
    p_gui.set_defaults(func=cmd_gui)

    p_cli = sub.add_parser("cli", help="命令行交互模式（不带参数运行 map-gen 时默认开图形界面）")
    add_generate_options(p_cli, positional=False, with_topic=False)
    p_cli.set_defaults(func=run_interactive)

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
    except (ConfigError, LLMError, AgentError, PdfError) as exc:
        raise SystemExit(f"出错了：{exc}")
    except KeyboardInterrupt:
        raise SystemExit("\n已取消。")


if __name__ == "__main__":
    main()
