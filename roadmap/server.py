"""本地小服务：托管生成的页面，并提供进度 / 知识池读写接口。

页面在 http://127.0.0.1:端口 下打开时，勾选会直接写入 data/mapgen.db；
以 file:// 双击打开时页面会退化为浏览器本地存储。
"""

import json
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from . import store

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PORT = 8765

# 本地服务只托管生成的页面，这些目录和所有点文件一律不对外
BLOCKED_DIRS = {"data", "__pycache__", "build", "dist", ".venv", "venv", ".idea", ".vscode", ".screenshots"}


def is_blocked_path(raw_path: str) -> bool:
    parts = [part for part in unquote(raw_path).replace("\\", "/").split("/") if part]
    return any(part.startswith(".") or part in BLOCKED_DIRS for part in parts)


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, directory: str | None = None, **kwargs):
        super().__init__(*args, directory=directory or str(ROOT), **kwargs)

    def log_message(self, *args) -> None:  # 不打印访问日志
        pass

    def _send_json(self, payload: dict, status: int = 200) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return {}

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/state":
            slug = (parse_qs(parsed.query).get("slug") or [""])[0]
            conn = store.connect()
            try:
                self._send_json(
                    {
                        "slug": slug,
                        "done": store.done_names(conn, slug),
                        "pool": store.pool_names(conn),
                    }
                )
            finally:
                conn.close()
            return
        if parsed.path == "/api/pool":
            conn = store.connect()
            try:
                self._send_json({"pool": store.list_pool(conn)})
            finally:
                conn.close()
            return
        if is_blocked_path(parsed.path):
            self._send_json({"error": "禁止访问"}, 403)
            return
        super().do_GET()

    def do_POST(self) -> None:
        if urlparse(self.path).path != "/api/toggle":
            self._send_json({"error": "接口不存在"}, 404)
            return

        body = self._read_json()
        slug = str(body.get("slug") or "").strip()
        name = str(body.get("name") or "").strip()
        if not slug or not name:
            self._send_json({"error": "slug 和 name 不能为空"}, 400)
            return

        conn = store.connect()
        try:
            store.set_progress(conn, slug, name, bool(body.get("done")))
            self._send_json(
                {
                    "ok": True,
                    "done": store.done_names(conn, slug),
                    "pool": store.pool_names(conn),
                }
            )
        finally:
            conn.close()


def _make_handler(directory: Path):
    def factory(*args, **kwargs):
        return Handler(*args, directory=str(directory), **kwargs)

    return factory


def start_server(port: int = DEFAULT_PORT, directory: Path | None = None) -> tuple[ThreadingHTTPServer, int]:
    """启动本地服务（只监听 127.0.0.1），端口被占用时自动换一个。"""
    root = Path(directory or ROOT)
    httpd = None
    error: OSError | None = None
    for candidate in (port, 0):
        try:
            httpd = ThreadingHTTPServer(("127.0.0.1", candidate), _make_handler(root))
            break
        except OSError as exc:
            error = exc
    if httpd is None:
        raise error or OSError("无法启动本地服务")

    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, httpd.server_address[1]
