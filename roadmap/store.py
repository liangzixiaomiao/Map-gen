"""本地 SQLite 存储：知识池与学习进度。"""

import sqlite3
from datetime import datetime
from pathlib import Path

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
    if conn.execute("SELECT 1 FROM pool WHERE name = ?", (name,)).fetchone():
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
    if not new:
        return False
    cursor = conn.execute("UPDATE pool SET name = ? WHERE name = ?", (new, old.strip()))
    conn.commit()
    return cursor.rowcount > 0


def set_progress(conn: sqlite3.Connection, slug: str, name: str, done: bool) -> None:
    conn.execute(
        "INSERT INTO progress (slug, name, done, updated_at) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(slug, name) DO UPDATE SET done = excluded.done, updated_at = excluded.updated_at",
        (slug, name, 1 if done else 0, _now()),
    )
    conn.commit()
    if done:
        add_to_pool(conn, name, source=slug)


def done_names(conn: sqlite3.Connection, slug: str) -> list[str]:
    rows = conn.execute("SELECT name FROM progress WHERE slug = ? AND done = 1", (slug,)).fetchall()
    return [row["name"] for row in rows]
