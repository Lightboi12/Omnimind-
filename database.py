import os
import sqlite3
from pathlib import Path

DB_PATH = os.getenv("DB_PATH", "omnimind.db")


def connect():
    db_file = Path(DB_PATH)
    if str(db_file.parent) not in ("", "."):
        db_file.parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(DB_PATH, timeout=30)
    connection.row_factory = sqlite3.Row
    return connection


async def init_db():
    # CREATE TABLE IF NOT EXISTS preserves existing users and existing data.
    with connect() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                telegram_id INTEGER PRIMARY KEY,
                username TEXT,
                joined_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS user_sessions (
                telegram_id INTEGER PRIMARY KEY,
                active_tool TEXT DEFAULT 'main',
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS chat_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                telegram_id INTEGER NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)
        db.execute("""
            CREATE INDEX IF NOT EXISTS idx_chat_history_user
            ON chat_history (telegram_id, id)
        """)
        db.commit()


async def register_user(telegram_id: int, username: str):
    with connect() as db:
        # INSERT OR IGNORE keeps existing user records intact.
        db.execute(
            "INSERT OR IGNORE INTO users (telegram_id, username) VALUES (?, ?)",
            (telegram_id, username),
        )
        db.execute(
            """INSERT OR IGNORE INTO user_sessions (telegram_id, active_tool)
               VALUES (?, 'main')""",
            (telegram_id,),
        )
        db.commit()


async def get_user_count() -> int:
    with connect() as db:
        row = db.execute("SELECT COUNT(*) FROM users").fetchone()
        return int(row[0]) if row else 0


async def set_active_tool(telegram_id: int, tool: str):
    with connect() as db:
        db.execute(
            """INSERT INTO user_sessions (telegram_id, active_tool)
               VALUES (?, ?)
               ON CONFLICT(telegram_id) DO UPDATE SET
               active_tool=excluded.active_tool,
               updated_at=CURRENT_TIMESTAMP""",
            (telegram_id, tool),
        )
        db.commit()


async def get_active_tool(telegram_id: int) -> str:
    with connect() as db:
        row = db.execute(
            "SELECT active_tool FROM user_sessions WHERE telegram_id=?",
            (telegram_id,),
        ).fetchone()
        return row["active_tool"] if row else "main"


async def add_chat_message(telegram_id: int, role: str, content: str):
    with connect() as db:
        db.execute(
            "INSERT INTO chat_history (telegram_id, role, content) VALUES (?, ?, ?)",
            (telegram_id, role, content),
        )
        # Retain only the latest 20 messages for each user.
        db.execute(
            """DELETE FROM chat_history
               WHERE telegram_id=? AND id NOT IN (
                   SELECT id FROM chat_history
                   WHERE telegram_id=?
                   ORDER BY id DESC LIMIT 20
               )""",
            (telegram_id, telegram_id),
        )
        db.commit()


async def get_chat_history(telegram_id: int, limit: int = 12):
    with connect() as db:
        rows = db.execute(
            """SELECT role, content FROM (
                   SELECT id, role, content FROM chat_history
                   WHERE telegram_id=?
                   ORDER BY id DESC LIMIT ?
               ) ORDER BY id ASC""",
            (telegram_id, limit),
        ).fetchall()
        return [
            {"role": row["role"], "content": row["content"]}
            for row in rows
        ]


async def clear_chat_history(telegram_id: int):
    with connect() as db:
        db.execute("DELETE FROM chat_history WHERE telegram_id=?", (telegram_id,))
        db.commit()
        
