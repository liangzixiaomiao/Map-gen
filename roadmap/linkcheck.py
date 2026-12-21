"""检查路线里的书籍 / 课程链接是否还能打开。

只做轻量探活：带常见浏览器 UA 发一次 GET（顺带 Range 只取开头），
按状态码分成「可用 / 失效 / 未知」三类。403、429 这类是站点拒绝自动探测，
不代表链接真的坏了，归到「未知」里，由人自己点一次确认。
"""

import concurrent.futures
import urllib.error
import urllib.request
from socket import gaierror, timeout as SocketTimeout

from .schema import Roadmap

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0 Safari/537.36"
)

OK = "ok"
BAD = "bad"
UNKNOWN = "unknown"

STATUS_TEXT = {OK: "可用", BAD: "失效", UNKNOWN: "未知"}

# 站点主动拒绝自动访问（防盗链、限流、需要登录），不能据此判定链接失效
REFUSED = {401, 403, 405, 406, 409, 412, 418, 429, 451}


def collect(roadmap: Roadmap) -> list[dict]:
    """取出所有带链接的书和课，同一个 URL 只查一次。"""
    links: list[dict] = []
    seen: set[str] = set()

    def add(url: str | None, title: str, kind: str, where: str) -> None:
        if not url or url in seen:
            return
        seen.add(url)
        links.append({"url": url, "title": title, "kind": kind, "where": where})

    for stage in roadmap.stages:
        for kp in stage.knowledge_points:
            where = f"{stage.title} / {kp.name}"
            for book in kp.books:
                add(book.url, book.title, "书", where)
            for video in kp.videos:
                add(video.url, video.title, "课", where)
    return links


def probe(url: str, timeout: float = 8) -> tuple[str, str]:
    """返回 (状态, 说明)。"""
    request = urllib.request.Request(
        url,
        method="GET",
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
            "Range": "bytes=0-2047",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            response.read(1024)
            return OK, f"HTTP {response.status}"
    except urllib.error.HTTPError as exc:
        if exc.code in REFUSED:
            return UNKNOWN, f"HTTP {exc.code}（站点拒绝自动访问）"
        return BAD, f"HTTP {exc.code} {exc.reason}"
    except (urllib.error.URLError, SocketTimeout, TimeoutError) as exc:
        reason = getattr(exc, "reason", exc)
        if isinstance(reason, SocketTimeout):
            return UNKNOWN, "连接超时"
        if isinstance(reason, gaierror):
            return BAD, "域名解析失败（链接可能写错）"
        return UNKNOWN, str(reason)[:80] or "无法连接"
    except (OSError, ValueError) as exc:
        return UNKNOWN, str(exc)[:80] or "无法连接"


def run(roadmap: Roadmap, timeout: float = 8, workers: int = 8) -> list[dict]:
    """并发探活，结果按 失效 → 未知 → 可用 排序，方便先看有问题的。"""
    links = collect(roadmap)
    if not links:
        return []
    workers = max(1, min(workers, len(links)))
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(lambda item: probe(item["url"], timeout), links))
    for link, (status, detail) in zip(links, results):
        link["status"] = status
        link["detail"] = detail
    order = {BAD: 0, UNKNOWN: 1, OK: 2}
    return sorted(links, key=lambda link: (order[link["status"]], link["kind"], link["title"]))
