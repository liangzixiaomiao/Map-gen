"""全局术语库：把各条路线里的 glossary 汇总起来，下次生成时直接复用。

每条路线渲染时先把自带的术语写进 data/mapgen.db 的 glossary 表，
再把库里「确实出现在这条路线正文里」的旧术语一并注入页面，
这样不同路线之间的术语解释保持一致，也不会给页面塞无关提示。
"""

import sqlite3

from . import store
from .schema import GlossaryTerm, Roadmap

# 注入页面的术语上限，防止术语库变大后页面脚本无限膨胀
MAX_TERMS = 80


def _walk_strings(node) -> list[str]:
    if isinstance(node, str):
        return [node]
    if isinstance(node, dict):
        return [text for value in node.values() for text in _walk_strings(value)]
    if isinstance(node, (list, tuple)):
        return [text for item in node for text in _walk_strings(item)]
    return []


def page_text(roadmap: Roadmap) -> str:
    return "\n".join(_walk_strings(roadmap.model_dump(mode="json")))


def harvest(roadmap: Roadmap, conn: sqlite3.Connection | None = None) -> int:
    """把本条路线的术语收进全局库，返回新增或更新的条数。"""
    terms = [(item.term.strip(), item.brief.strip()) for item in roadmap.glossary]
    terms = [(term, brief) for term, brief in terms if term and brief]
    if not terms:
        return 0
    close = conn is None
    conn = conn if conn is not None else store.connect()
    try:
        source = roadmap.meta.slug or roadmap.meta.title
        return sum(1 for term, brief in terms if store.save_glossary(conn, term, brief, source))
    finally:
        if close:
            conn.close()


def merge(roadmap: Roadmap, conn: sqlite3.Connection | None = None) -> Roadmap:
    """收录本条路线的术语，并补上库里出现在正文里的旧术语（返回副本，不改原数据）。"""
    close = conn is None
    conn = conn if conn is not None else store.connect()
    try:
        harvest(roadmap, conn)
        merged = roadmap.model_copy(deep=True)
        known = {item.term.strip().casefold() for item in merged.glossary}
        text = page_text(roadmap).casefold()
        for row in store.list_glossary(conn):
            if len(merged.glossary) >= MAX_TERMS:
                break
            term = row["term"].strip()
            if not term or term.casefold() in known:
                continue
            if term.casefold() not in text:
                continue
            merged.glossary.append(GlossaryTerm(term=term, brief=row["brief"]))
            known.add(term.casefold())
    finally:
        if close:
            conn.close()
    return merged
