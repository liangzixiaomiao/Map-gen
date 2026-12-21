"""pywebview 图形界面：把生成、知识池、索引、导出串进一个窗口。

前端在 roadmap/webui 下，通过 window.pywebview.api 调用本文件的 Api 方法；
所有方法都返回 JSON 可序列化的 dict，出错时返回 {"ok": False, "error": ...}。
"""

import json
import os
import re
import subprocess
import threading
import webbrowser
from datetime import datetime, timedelta
from pathlib import Path

import webview
from pydantic import ValidationError

from . import store
from .agent import AgentError, RoadmapAgent, format_validation_errors
from .config import (
    DEFAULT_BASE_URL,
    DEFAULT_MAX_TOKENS,
    DEFAULT_MODEL,
    ENV_FILE,
    ConfigError,
    load_settings,
    parse_env_file,
    save_api_key,
    save_settings as save_env_settings,
)
from .llm import ChatClient, LLMError
from .pool import apply_pool, find_match
from .render import (
    PdfError,
    collect_stats,
    index_entries,
    render_index,
    render_markdown_file,
    render_pdf,
    render_roadmap,
    save_roadmap_json,
)
from .schema import Roadmap
from .schedule import build_schedule, parse_start
from .server import start_server

ROOT = Path(__file__).resolve().parent.parent
WEBUI = Path(__file__).resolve().parent / "webui"
OUTPUT_DIR = ROOT / "output"
SUFFIX = {"html": ".html", "markdown": ".md", "pdf": ".pdf", "mobile": ".html"}
HISTORY_SUFFIXES = {".html", ".md", ".pdf", ".json"}
HISTORY_FORMATS = ("html", "pdf", "md", "json")
SKIP_STEMS = {"index"}

# 本地服务按文档根目录缓存，和 CLI 的行为保持一致
_servers: dict[Path, tuple] = {}


def html_title(path: Path) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    match = re.search(r"<title>(.*?)</title>", text, re.S)
    return match.group(1).replace(" · 学习路线", "").strip() if match else ""


def history_items(folder: Path) -> list[dict]:
    """按同名文件分组，列出 output/ 里已生成的路线。"""
    groups: dict[str, dict] = {}
    for path in folder.glob("*"):
        if not path.is_file() or path.stem in SKIP_STEMS or path.stem.startswith("prompt-"):
            continue
        suffix = path.suffix.lower()
        if suffix not in HISTORY_SUFFIXES:
            continue
        item = groups.setdefault(path.stem, {"paths": {}, "mtime": 0.0})
        item["paths"][suffix.lstrip(".")] = str(path)
        item["mtime"] = max(item["mtime"], path.stat().st_mtime)

    items: list[dict] = []
    for slug, item in groups.items():
        title = ""
        total = 0
        data_path = item["paths"].get("json")
        if data_path:
            try:
                raw = json.loads(Path(data_path).read_text(encoding="utf-8"))
                title = str(raw.get("meta", {}).get("title") or "")
                total = sum(len(stage.get("knowledge_points") or []) for stage in raw.get("stages") or [])
            except (OSError, ValueError, AttributeError, TypeError):
                title = ""
        if not title and item["paths"].get("html"):
            title = html_title(Path(item["paths"]["html"]))
        if not total and item["paths"].get("html"):
            # 老产物没有 JSON 时，用页面里的勾选框数量估知识点总数
            try:
                text = Path(item["paths"]["html"]).read_text(encoding="utf-8", errors="replace")
                total = text.count('class="kp-check"')
            except OSError:
                total = 0
        items.append(
            {
                "slug": slug,
                "title": title or slug,
                "total": total,
                "formats": [name for name in HISTORY_FORMATS if name in item["paths"]],
                "paths": item["paths"],
                "updated": datetime.fromtimestamp(item["mtime"]).strftime("%Y-%m-%d %H:%M"),
                "mtime": item["mtime"],
            }
        )
    items.sort(key=lambda entry: entry["mtime"], reverse=True)
    for entry in items:
        entry.pop("mtime")
    return items


def safe_slug(slug: str) -> str:
    """只接受 output/ 下的文件名主干，挡掉路径拼接。"""
    slug = (slug or "").strip()
    if not slug or slug in SKIP_STEMS or any(sep in slug for sep in ("/", "\\", ":")):
        return ""
    return slug


class Api:
    def __init__(self) -> None:
        # 下划线开头：pywebview 会把公开的非可调用属性当对象递归导出，
        # 若暴露 window / Event，会去遍历 WebView2 的 COM 对象，导致启动卡死。
        self._window: webview.Window | None = None
        self._cancel_event = threading.Event()

    # ---------- 内部工具 ----------

    def emit(self, text: str) -> None:
        """把进度写进前端的运行日志。"""
        payload = json.dumps({"text": text}, ensure_ascii=False)
        try:
            self._window.evaluate_js(f"window.mapgenEvent && window.mapgenEvent({payload})")
        except Exception:
            pass

    @staticmethod
    def error(exc: Exception) -> dict:
        return {"ok": False, "error": str(exc), "needKey": isinstance(exc, ConfigError)}

    @staticmethod
    def pooled_names() -> list[str]:
        conn = store.connect()
        try:
            return store.pool_names(conn)
        finally:
            conn.close()

    def dialog(self, kind: int, **kwargs) -> str:
        if self._window is None:
            return ""
        try:
            picked = self._window.create_file_dialog(kind, **kwargs)
        except Exception:
            return ""
        if not picked:
            return ""
        first = picked[0] if not isinstance(picked, str) else picked
        return str(first)

    # ---------- 初始化 / 设置 ----------

    def bootstrap(self) -> dict:
        return {"ok": True, "settings": self.get_settings()["settings"]}

    def get_settings(self) -> dict:
        env = parse_env_file(ENV_FILE)
        key = (env.get("LLM_API_KEY") or os.environ.get("LLM_API_KEY") or "").strip()
        tokens = (env.get("LLM_MAX_TOKENS") or os.environ.get("LLM_MAX_TOKENS") or str(DEFAULT_MAX_TOKENS)).strip()
        return {
            "ok": True,
            "settings": {
                "base": (env.get("LLM_BASE_URL") or os.environ.get("LLM_BASE_URL") or DEFAULT_BASE_URL).strip(),
                "model": (env.get("LLM_MODEL") or os.environ.get("LLM_MODEL") or DEFAULT_MODEL).strip(),
                "max_tokens": tokens,
                "has_key": bool(key),
                "masked": f"{key[:4]}…{key[-4:]}" if len(key) > 8 else ("已配置" if key else ""),
            },
        }

    def save_model(self, base: str, model: str) -> dict:
        """把接口地址与模型名写回 .env。"""
        base = (base or "").strip()
        model = (model or "").strip()
        if not base and not model:
            return {"ok": False, "error": "接口地址和模型至少要填一个"}
        if base and not base.startswith(("http://", "https://")):
            return {"ok": False, "error": "接口地址必须以 http:// 或 https:// 开头"}
        try:
            save_env_settings(base, model)
        except OSError as exc:
            return self.error(exc)
        return self.get_settings()

    def save_key(self, api_key: str) -> dict:
        api_key = (api_key or "").strip()
        if not api_key:
            return {"ok": False, "error": "API Key 不能为空"}
        try:
            save_api_key(api_key)
        except OSError as exc:
            return self.error(exc)
        return self.get_settings()

    # ---------- 选择目录 / 文件 ----------

    def choose_folder(self, start: str = "") -> dict:
        path = self.dialog(webview.FOLDER_DIALOG, directory=start or str(Path.cwd()))
        return {"ok": True, "path": path}

    def choose_json(self, start: str = "") -> dict:
        path = self.dialog(
            webview.OPEN_DIALOG,
            directory=start or str(Path.cwd()),
            file_types=("JSON 文件 (*.json)", "所有文件 (*.*)"),
        )
        return {"ok": True, "path": path}

    # ---------- 知识池 ----------

    def pool_list(self) -> dict:
        conn = store.connect()
        try:
            return {"ok": True, "items": store.list_pool(conn)}
        finally:
            conn.close()

    def pool_add(self, name: str) -> dict:
        name = (name or "").strip()
        if not name:
            return {"ok": False, "error": "知识点名称不能为空"}
        conn = store.connect()
        try:
            matched = find_match(name, store.pool_names(conn))
            if matched is not None:
                return {"ok": False, "error": f"知识池里已有相近的「{matched}」"}
            store.add_to_pool(conn, name, source="GUI")
        finally:
            conn.close()
        return {"ok": True}

    def pool_rename(self, old: str, new: str) -> dict:
        new = (new or "").strip()
        if not new:
            return {"ok": False, "error": "新名称不能为空"}
        conn = store.connect()
        try:
            renamed = store.rename_in_pool(conn, old, new)
        finally:
            conn.close()
        if not renamed:
            return {"ok": False, "error": "重命名失败，可能新名称已存在"}
        return {"ok": True}

    def pool_remove(self, names: list[str]) -> dict:
        conn = store.connect()
        try:
            for name in names or []:
                store.remove_from_pool(conn, name)
        finally:
            conn.close()
        return {"ok": True}

    def pool_dedupe(self) -> dict:
        conn = store.connect()
        try:
            merged = store.dedupe_pool(conn)
        finally:
            conn.close()
        for item in merged:
            self.emit(f"知识池合并：{item['name']} → {item['merged_into']}")
        return {"ok": True, "merged": merged}

    def pool_export(self, fmt: str = "json") -> dict:
        fmt = fmt if fmt in {"json", "markdown"} else "json"
        conn = store.connect()
        try:
            items = store.list_pool(conn)
        finally:
            conn.close()
        if not items:
            return {"ok": False, "error": "知识池是空的"}

        if fmt == "markdown":
            path = self.dialog(
                webview.SAVE_DIALOG, save_filename="知识池.md", file_types=("Markdown 文件 (*.md)",)
            )
        else:
            path = self.dialog(webview.SAVE_DIALOG, save_filename="知识池.json", file_types=("JSON 文件 (*.json)",))
        if not path:
            return {"ok": False, "error": "已取消导出"}

        exported_at = datetime.now().strftime("%Y-%m-%d %H:%M")
        target = Path(path)
        try:
            if fmt == "markdown":
                lines = ["# 知识池", "", f"导出于 {exported_at}，共 {len(items)} 条。", ""]
                for item in items:
                    suffix = f"（{item['source']}）" if item["source"] else ""
                    lines.append(f"- {item['name']}{suffix}")
                target.write_text("\n".join(lines) + "\n", encoding="utf-8")
            else:
                payload = {
                    "exported_at": exported_at,
                    "items": [
                        {"name": item["name"], "source": item["source"], "created_at": item["created_at"]}
                        for item in items
                    ],
                }
                target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        except OSError as exc:
            return self.error(exc)
        self.emit(f"知识池已导出：{target}")
        return {"ok": True, "path": str(target), "count": len(items)}

    def pool_import(self) -> dict:
        path = self.dialog(webview.OPEN_DIALOG, file_types=("JSON 文件 (*.json)", "所有文件 (*.*)"))
        if not path:
            return {"ok": False, "error": "已取消导入"}
        try:
            raw = json.loads(Path(path).read_text(encoding="utf-8"))
        except OSError as exc:
            return self.error(exc)
        except json.JSONDecodeError as exc:
            return {"ok": False, "error": f"JSON 解析失败（第 {exc.lineno} 行第 {exc.colno} 列）：{exc.msg}"}

        if isinstance(raw, dict):
            entries = raw.get("items") or []
        elif isinstance(raw, list):
            entries = raw
        else:
            entries = []
        names: list[str] = []
        for entry in entries:
            if isinstance(entry, str) and entry.strip():
                names.append(entry.strip())
            elif isinstance(entry, dict):
                name = str(entry.get("name") or "").strip()
                if name:
                    names.append(name)
        if not names:
            return {"ok": False, "error": "文件里没有可导入的知识点"}

        conn = store.connect()
        added = 0
        try:
            for name in names:
                if store.add_to_pool(conn, name, source="导入"):
                    added += 1
        finally:
            conn.close()
        skipped = len(names) - added
        self.emit(f"知识池导入：新增 {added} 条，跳过 {skipped} 条（已存在或过于相近）")
        return {"ok": True, "added": added, "skipped": skipped}

    # ---------- 生成 ----------

    def clarify(self, topic: str) -> dict:
        topic = (topic or "").strip()
        if not topic:
            return {"ok": False, "error": "先填写学习主题"}
        try:
            settings = load_settings()
            questions = RoadmapAgent(ChatClient(settings, on_notice=self.emit)).clarify(topic)
            return {"ok": True, "questions": questions}
        except (ConfigError, LLMError, AgentError, OSError) as exc:
            return self.error(exc)

    def generate(
        self,
        topic: str,
        audience: str = "",
        duration: str = "",
        notes: str = "",
        fmt: str = "html",
        out_dir: str = "",
        kind: str = "plan",
        start: str = "",
    ) -> dict:
        topic = (topic or "").strip()
        if not topic:
            return {"ok": False, "error": "先填写学习主题"}
        fmt = fmt if fmt in SUFFIX else "html"
        try:
            settings = load_settings()
            pooled = self.pooled_names()
            self.emit(f"模型：{settings.model} @ {settings.base_url}")
            if pooled:
                self.emit(f"知识池：{len(pooled)} 条已掌握知识，本次会跳过并归入前置知识")
            self.emit("正在请求模型生成路线，内容较多请稍等…")
            self._cancel_event.clear()
            roadmap = RoadmapAgent(
                ChatClient(settings, on_notice=self.emit),
                on_progress=self.emit,
                cancelled=self._cancel_event.is_set,
            ).generate(
                topic,
                audience=audience.strip() or None,
                duration=duration.strip() or None,
                notes=notes.strip(),
                pooled=pooled,
            )
            if self._cancel_event.is_set():
                return {"ok": False, "error": "已取消"}
            roadmap = apply_pool(roadmap, pooled)
            if kind == "timeline":
                try:
                    begin = parse_start(start)
                except ValueError as exc:
                    return {"ok": False, "error": str(exc)}
                roadmap = build_schedule(roadmap, begin)
                self.emit(f"时间表：{roadmap.schedule.start} → {roadmap.schedule.end}")
            out_path = self.out_path(roadmap, fmt, out_dir)
            self.write(roadmap, out_path, fmt)
            data_path = save_roadmap_json(roadmap, out_path)
            self.emit(f"已生成：{out_path}")
            self.emit(f"数据文件：{data_path}")
            return {
                "ok": True,
                "path": str(out_path),
                "title": roadmap.meta.title,
                "format": fmt,
                "stats": collect_stats(roadmap),
            }
        except (ConfigError, LLMError, AgentError, PdfError, OSError) as exc:
            return self.error(exc)

    def cancel_generate(self) -> dict:
        """给生成线程发取消信号（正在请求模型的那一次无法中断，返回后会放弃）。"""
        self._cancel_event.set()
        self.emit("正在取消…")
        return {"ok": True}

    @staticmethod
    def out_path(roadmap: Roadmap, fmt: str, out_dir: str) -> Path:
        base = Path(out_dir).expanduser() if out_dir else OUTPUT_DIR
        return base / f"{roadmap.meta.slug or 'roadmap'}{SUFFIX[fmt]}"

    @staticmethod
    def write(roadmap: Roadmap, out_path: Path, fmt: str) -> Path:
        if fmt == "pdf":
            return render_pdf(roadmap, out_path)
        if fmt == "markdown":
            return render_markdown_file(roadmap, out_path)
        return render_roadmap(roadmap, out_path, mobile=(fmt == "mobile"))

    # ---------- 入口索引 ----------

    def scan_html(self, folder: str) -> dict:
        if not folder:
            return {"ok": False, "error": "先选择目录"}
        base = Path(folder)
        if not base.is_dir():
            return {"ok": False, "error": "目录不存在"}
        items = []
        for path in sorted(base.rglob("*.html")):
            parts = path.relative_to(base).parts
            if any(part.startswith(".") or part == "__pycache__" for part in parts):
                continue
            items.append({"path": str(path), "title": html_title(path) or path.name})
        return {"ok": True, "items": items, "folder": str(base)}

    def build_index(self, paths: list[str], out_dir: str = "", title: str = "") -> dict:
        if not paths:
            return {"ok": False, "error": "先勾选要收录的 HTML"}
        out_path = (Path(out_dir) if out_dir else Path.cwd()) / "index.html"
        entries = index_entries([Path(raw) for raw in paths], out_path)
        if not entries:
            return {"ok": False, "error": "没有可用的 HTML 文件"}
        try:
            render_index(entries, out_path, title.strip() or "学习路线合集")
        except OSError as exc:
            return self.error(exc)
        self.emit(f"入口页已生成：{out_path}（{len(entries)} 个入口）")
        return {"ok": True, "path": str(out_path), "count": len(entries)}

    # ---------- 导出 / 校验 ----------

    def validate_json(self, path: str) -> dict:
        if not path:
            return {"ok": False, "error": "先选择 JSON 文件"}
        try:
            raw = json.loads(Path(path).read_text(encoding="utf-8"))
        except OSError as exc:
            return self.error(exc)
        except json.JSONDecodeError as exc:
            return {"ok": False, "error": f"JSON 解析失败（第 {exc.lineno} 行第 {exc.colno} 列）：{exc.msg}"}
        try:
            roadmap = Roadmap.model_validate(raw)
        except ValidationError as exc:
            return {"ok": False, "error": "数据校验失败：\n" + format_validation_errors(exc)}
        return {
            "ok": True,
            "title": roadmap.meta.title,
            "stats": collect_stats(roadmap),
        }

    def render_json(self, path: str, fmt: str = "html", out_dir: str = "") -> dict:
        if not path:
            return {"ok": False, "error": "先选择 JSON 文件"}
        fmt = fmt if fmt in SUFFIX else "html"
        try:
            raw = json.loads(Path(path).read_text(encoding="utf-8"))
            roadmap = Roadmap.model_validate(raw)
        except OSError as exc:
            return self.error(exc)
        except json.JSONDecodeError as exc:
            return {"ok": False, "error": f"JSON 解析失败（第 {exc.lineno} 行第 {exc.colno} 列）：{exc.msg}"}
        except ValidationError as exc:
            return {"ok": False, "error": "数据校验失败：\n" + format_validation_errors(exc)}

        return self._render_loaded(roadmap, self.out_path(roadmap, fmt, out_dir), fmt)

    def _render_loaded(self, roadmap: Roadmap, out_path: Path, fmt: str) -> dict:
        """把已校验的路线写到指定路径，供导出页和「我的路线」复用。"""
        pooled = self.pooled_names()
        if pooled:
            roadmap = apply_pool(roadmap, pooled)
        try:
            self.write(roadmap, out_path, fmt)
        except (PdfError, OSError) as exc:
            return self.error(exc)
        self.emit(f"已生成：{out_path}")
        return {
            "ok": True,
            "path": str(out_path),
            "title": roadmap.meta.title,
            "format": fmt,
            "stats": collect_stats(roadmap),
        }

    # ---------- 我的路线 ----------

    def history_list(self) -> dict:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        return {"ok": True, "folder": str(OUTPUT_DIR), "items": history_items(OUTPUT_DIR)}

    def history_render(self, slug: str, fmt: str = "html") -> dict:
        slug = safe_slug(slug)
        if not slug:
            return {"ok": False, "error": "路线名称不合法"}
        data_path = OUTPUT_DIR / f"{slug}.json"
        if not data_path.is_file():
            return {"ok": False, "error": "这条路线没有 JSON 数据，无法重新渲染；请重新生成一次"}
        fmt = fmt if fmt in SUFFIX else "html"
        try:
            roadmap = Roadmap.model_validate(json.loads(data_path.read_text(encoding="utf-8")))
        except OSError as exc:
            return self.error(exc)
        except json.JSONDecodeError as exc:
            return {"ok": False, "error": f"JSON 解析失败（第 {exc.lineno} 行第 {exc.colno} 列）：{exc.msg}"}
        except ValidationError as exc:
            return {"ok": False, "error": "数据校验失败：\n" + format_validation_errors(exc)}
        # 用列表里的文件名，避免路线内部 slug 与文件名不一致时写到别处
        return self._render_loaded(roadmap, OUTPUT_DIR / f"{slug}{SUFFIX[fmt]}", fmt)

    def history_delete(self, slug: str) -> dict:
        slug = safe_slug(slug)
        if not slug:
            return {"ok": False, "error": "路线名称不合法"}
        removed = []
        for path in OUTPUT_DIR.glob(f"{slug}.*"):
            if path.is_file() and path.suffix.lower() in HISTORY_SUFFIXES:
                path.unlink()
                removed.append(path.name)
        if not removed:
            return {"ok": False, "error": "没有找到可删除的文件"}
        self.emit(f"已删除：{'、'.join(removed)}")
        return {"ok": True, "removed": removed}

    # ---------- 学习总览 ----------

    def overview(self) -> dict:
        conn = store.connect()
        try:
            progress = store.list_progress(conn)
            pool_count = len(store.pool_names(conn))
        finally:
            conn.close()

        routes: dict[str, dict] = {}
        for entry in history_items(OUTPUT_DIR):
            routes[entry["slug"]] = {
                "slug": entry["slug"],
                "title": entry["title"],
                "total": entry.get("total", 0),
                "updated": entry["updated"],
                "done": 0,
            }

        week_ago = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d %H:%M")
        total_done = 0
        week_done = 0
        for row in progress:
            item = routes.setdefault(
                row["slug"],
                {"slug": row["slug"], "title": row["slug"], "total": 0, "updated": "", "done": 0},
            )
            if row["done"]:
                item["done"] += 1
                total_done += 1
                if row["updated_at"] >= week_ago:
                    week_done += 1
            if row["updated_at"] > item["updated"]:
                item["updated"] = row["updated_at"]

        items = list(routes.values())
        for item in items:
            item["percent"] = round(item["done"] * 100 / item["total"]) if item["total"] else None
        items.sort(key=lambda entry: (entry["done"] > 0, entry["updated"]), reverse=True)
        return {
            "ok": True,
            "summary": {
                "routes": len(items),
                "done": total_done,
                "week": week_done,
                "pool": pool_count,
            },
            "items": items,
        }

    def overview_export(self) -> dict:
        data = self.overview()
        lines = ["路线,文件名,已掌握,知识点总数,完成率,最近更新"]
        for item in data["items"]:
            title = str(item["title"]).replace('"', '""')
            lines.append(
                f'"{title}","{item["slug"]}",{item["done"]},{item["total"]},{item["percent"]}%,"{item["updated"]}"'
            )
        path = self.dialog(
            webview.SAVE_DIALOG,
            save_filename="学习总览.csv",
            file_types=("CSV 文件 (*.csv)",),
        )
        if not path:
            return {"ok": False, "error": "已取消导出"}
        try:
            Path(path).write_text("\r\n".join(lines) + "\r\n", encoding="utf-8-sig")
        except OSError as exc:
            return self.error(exc)
        self.emit(f"总览已导出：{path}")
        return {"ok": True, "path": path}

    # ---------- 打开产物 ----------

    def open_path(self, path: str) -> dict:
        target = Path(path)
        if not target.exists():
            return {"ok": False, "error": "文件不存在"}
        target = target.resolve()
        if target.suffix.lower() == ".html":
            return self.serve_and_open(target)
        try:
            os.startfile(str(target))
        except AttributeError:
            webbrowser.open(target.as_uri())
        except OSError as exc:
            return self.error(exc)
        return {"ok": True, "url": ""}

    def reveal(self, path: str) -> dict:
        target = Path(path)
        if not target.exists():
            return {"ok": False, "error": "文件不存在"}
        target = target.resolve()
        try:
            if os.name == "nt":
                subprocess.run(["explorer", "/select,", str(target)], check=False)
            else:
                webbrowser.open(target.parent.as_uri())
        except OSError as exc:
            return self.error(exc)
        return {"ok": True}

    def serve_and_open(self, target: Path) -> dict:
        """用本地服务打开，勾选进度才能真正写进 data/mapgen.db。"""
        docroot = ROOT if target.is_relative_to(ROOT) else target.parent
        server = _servers.get(docroot)
        if server is None:
            try:
                server = start_server(directory=docroot)
            except OSError:
                webbrowser.open(target.as_uri())
                return {"ok": True, "url": ""}
            _servers[docroot] = server
        port = server[1]
        url = f"http://127.0.0.1:{port}/{target.relative_to(docroot).as_posix()}"
        webbrowser.open(url)
        return {"ok": True, "url": url}


def launch_gui() -> None:
    api = Api()
    window = webview.create_window(
        "Map-gen · 学习路线生成器",
        url=str(WEBUI / "index.html"),
        js_api=api,
        width=1120,
        height=800,
        min_size=(980, 660),
        background_color="#f5f6fa",
    )
    api._window = window
    webview.start(private_mode=False)
