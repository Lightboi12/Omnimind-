import os
import sqlite3
from pathlib import Path

DB_PATH = os.getenv("DB_PATH", "omnimind.db")

def connect():
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True) if "/" in DB_PATH else None
    return sqlite3.connect(DB_PATH)

async def init_db():
    with connect() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                telegram_id INTEGER PRIMARY KEY,
                username TEXT,
                joined_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)
        db.commit()

async def register_user(telegram_id: int, username: str):
    with connect() as db:
        db.execute(
            "INSERT OR IGNORE INTO users (telegram_id, username) VALUES (?, ?)",
            (telegram_id, username),
        )
        db.commit()

async def get_user_count() -> int:
    with connect() as db:
        row = db.execute("SELECT COUNT(*) FROM users").fetchone()
        return int(row[0]) if row else 0
      
