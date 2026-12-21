"""本地 SQLite 存储：知识池与学习进度。"""

import sqlite3
from datetime import datetime
from pathlib import Path

from .pool import find_match

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "mapgen.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS pool (
    name TEXT PRIMARY KEY,
    source TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS progress (
    slug TEXT NOT NULL,
    name TEXT NOT NULL,
    done INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (slug, name)
);
CREATE TABLE IF NOT EXISTS glossary (
    term TEXT PRIMARY KEY,
    brief TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);
"""


def connect(db_path: Path | None = None) -> sqlite3.Connection:
    path = Path(db_path) if db_path else DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    conn.commit()
    return conn


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def list_pool(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT name, source, created_at FROM pool ORDER BY created_at DESC, name"
    ).fetchall()
    return [dict(row) for row in rows]


def pool_names(conn: sqlite3.Connection) -> list[str]:
    return [row["name"] for row in conn.execute("SELECT name FROM pool ORDER BY name")]


def add_to_pool(conn: sqlite3.Connection, name: str, source: str = "") -> bool:
    name = name.strip()
    if not name:
        return False
    if find_match(name, [row["name"] for row in conn.execute("SELECT name FROM pool")]) is not None:
        return False
    conn.execute(
        "INSERT INTO pool (name, source, created_at) VALUES (?, ?, ?)",
        (name, source, _now()),
    )
    conn.commit()
    return True


def remove_from_pool(conn: sqlite3.Connection, name: str) -> bool:
    cursor = conn.execute("DELETE FROM pool WHERE name = ?", (name.strip(),))
    conn.commit()
    return cursor.rowcount > 0


def rename_in_pool(conn: sqlite3.Connection, old: str, new: str) -> bool:
    new = new.strip()
    old = old.strip()
    if not new:
        return False
    others = [row["name"] for row in conn.execute("SELECT name FROM pool WHERE name != ?", (old,))]
    if find_match(new, others) is not None:
        return False
    cursor = conn.execute("UPDATE pool SET name = ? WHERE name = ?", (new, old))
    conn.commit()
    return cursor.rowcount > 0


def dedupe_pool(conn: sqlite3.Connection) -> list[dict]:
    """把算同一个知识点的多条记录合并进最早那条，学习进度一并迁移。"""
    rows = conn.execute("SELECT name FROM pool ORDER BY created_at, name").fetchall()
    kept: list[str] = []
    merged: list[dict] = []
    for row in rows:
        name = row["name"]
        match = find_match(name, kept)
        if match is None:
            kept.append(name)
            continue
        for progress in conn.execute("SELECT slug, done, updated_at FROM progress WHERE name = ?", (name,)):
            conn.execute(
                "INSERT OR IGNORE INTO progress (slug, name, done, updated_at) VALUES (?, ?, ?, ?)",
                (progress["slug"], match, progress["done"], progress["updated_at"]),
            )
        conn.execute("DELETE FROM progress WHERE name = ?", (name,))
        conn.execute("DELETE FROM pool WHERE name = ?", (name,))
        merged.append({"name": name, "merged_into": match})
    conn.commit()
    return merged


def set_progress(conn: sqlite3.Connection, slug: str, name: str, done: bool) -> None:
    conn.execute(
        "INSERT INTO progress (slug, name, done, updated_at) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(slug, name) DO UPDATE SET done = excluded.done, updated_at = excluded.updated_at",
        (slug, name, 1 if done else 0, _now()),
    )
    conn.commit()
    if done:
        add_to_pool(conn, name, source=slug)
    else:
        # 只有这条路线自己带进池的记录才回收，避免误删别处加入的知识点
        conn.execute("DELETE FROM pool WHERE name = ? AND source = ?", (name, slug))
        conn.commit()


def done_names(conn: sqlite3.Connection, slug: str) -> list[str]:
    rows = conn.execute("SELECT name FROM progress WHERE slug = ? AND done = 1", (slug,)).fetchall()
    return [row["name"] for row in rows]


def list_progress(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT slug, name, done, updated_at FROM progress ORDER BY updated_at DESC"
    ).fetchall()
    return [dict(row) for row in rows]


def list_glossary(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT term, brief, source, updated_at FROM glossary ORDER BY term"
    ).fetchall()
    return [dict(row) for row in rows]


def save_glossary(conn: sqlite3.Connection, term: str, brief: str, source: str = "") -> bool:
    """写入 / 更新一条术语；解释没变就什么都不做，返回是否真的写入了。"""
    term = term.strip()
    brief = brief.strip()
    if not term or not brief:
        return False
    row = conn.execute("SELECT brief FROM glossary WHERE term = ?", (term,)).fetchone()
    if row and row["brief"] == brief:
        return False
    conn.execute(
        "INSERT INTO glossary (term, brief, source, updated_at) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(term) DO UPDATE SET brief = excluded.brief, "
        "source = CASE WHEN excluded.source != '' THEN excluded.source ELSE glossary.source END, "
        "updated_at = excluded.updated_at",
        (term, brief, source, _now()),
    )
    conn.commit()
    return True


def remove_glossary(conn: sqlite3.Connection, term: str) -> bool:
    cursor = conn.execute("DELETE FROM glossary WHERE term = ?", (term.strip(),))
    conn.commit()
    return cursor.rowcount > 0


def search_glossary(conn: sqlite3.Connection, keyword: str) -> list[dict]:
    pattern = f"%{keyword.strip()}%"
    rows = conn.execute(
        "SELECT term, brief, source, updated_at FROM glossary "
        "WHERE term LIKE ? OR brief LIKE ? ORDER BY term",
        (pattern, pattern),
    ).fetchall()
    return [dict(row) for row in rows]

