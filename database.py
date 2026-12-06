import os
import sqlite3
from pathlib import Path

DB_PATH = os.getenv("DB_PATH", "omnimind.db")


def connect():
    path = Path(DB_PATH)
    if str(path.parent) not in ("", "."):
        path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_PATH, timeout=30)
    db.row_factory = sqlite3.Row
    return db


async def init_db():
    with connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            telegram_id INTEGER PRIMARY KEY, username TEXT,
            joined_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS user_sessions (
            telegram_id INTEGER PRIMARY KEY, active_tool TEXT DEFAULT 'main',
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS chat_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT, telegram_id INTEGER NOT NULL,
            role TEXT NOT NULL, content TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_chat_history_user ON chat_history(telegram_id, id);
        CREATE TABLE IF NOT EXISTS admins (telegram_id INTEGER PRIMARY KEY, added_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS subscriptions (
            telegram_id INTEGER PRIMARY KEY, plan TEXT NOT NULL,
            expires_at TEXT NOT NULL, activated_by INTEGER,
            activated_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS usage (
            telegram_id INTEGER NOT NULL, tool TEXT NOT NULL, usage_date TEXT NOT NULL,
            count INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(telegram_id, tool, usage_date)
        );
        CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS force_join (
            chat_id TEXT PRIMARY KEY, title TEXT NOT NULL, invite_url TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT, telegram_id INTEGER NOT NULL,
            plan TEXT, status TEXT DEFAULT 'pending', created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        """)
        db.commit()


async def register_user(uid, username):
    with connect() as db:
        db.execute("INSERT OR IGNORE INTO users(telegram_id,username) VALUES(?,?)", (uid, username))
        db.execute("INSERT OR IGNORE INTO user_sessions(telegram_id,active_tool) VALUES(?,'main')", (uid,))
        db.commit()

async def get_user_count():
    with connect() as db:
        return db.execute("SELECT COUNT(*) FROM users").fetchone()[0]

async def get_all_users():
    with connect() as db:
        return [r[0] for r in db.execute("SELECT telegram_id FROM users").fetchall()]

async def set_active_tool(uid, tool):
    with connect() as db:
        db.execute("INSERT INTO user_sessions(telegram_id,active_tool) VALUES(?,?) ON CONFLICT(telegram_id) DO UPDATE SET active_tool=excluded.active_tool,updated_at=CURRENT_TIMESTAMP", (uid, tool))
        db.commit()

async def get_active_tool(uid):
    with connect() as db:
        r = db.execute("SELECT active_tool FROM user_sessions WHERE telegram_id=?", (uid,)).fetchone()
        return r[0] if r else "main"

async def add_chat_message(uid, role, content):
    with connect() as db:
        db.execute("INSERT INTO chat_history(telegram_id,role,content) VALUES(?,?,?)", (uid, role, content))
        db.execute("DELETE FROM chat_history WHERE telegram_id=? AND id NOT IN (SELECT id FROM chat_history WHERE telegram_id=? ORDER BY id DESC LIMIT 20)", (uid, uid))
        db.commit()

async def get_chat_history(uid, limit=12):
    with connect() as db:
        rows = db.execute("SELECT role,content FROM (SELECT id,role,content FROM chat_history WHERE telegram_id=? ORDER BY id DESC LIMIT ?) ORDER BY id ASC", (uid, limit)).fetchall()
        return [{"role": r[0], "content": r[1]} for r in rows]

async def clear_chat_history(uid):
    with connect() as db:
        db.execute("DELETE FROM chat_history WHERE telegram_id=?", (uid,))
        db.commit()

async def is_admin(uid, owner_id):
    if uid == owner_id:
        return True
    with connect() as db:
        return db.execute("SELECT 1 FROM admins WHERE telegram_id=?", (uid,)).fetchone() is not None

async def add_admin(uid):
    with connect() as db:
        db.execute("INSERT OR IGNORE INTO admins(telegram_id) VALUES(?)", (uid,)); db.commit()

async def remove_admin(uid):
    with connect() as db:
        db.execute("DELETE FROM admins WHERE telegram_id=?", (uid,)); db.commit()

async def list_admins():
    with connect() as db:
        return [r[0] for r in db.execute("SELECT telegram_id FROM admins ORDER BY added_at").fetchall()]

async def set_subscription(uid, plan, days, admin_id):
    from datetime import datetime, timedelta, timezone
    expiry = (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()
    with connect() as db:
        db.execute("INSERT INTO subscriptions(telegram_id,plan,expires_at,activated_by) VALUES(?,?,?,?) ON CONFLICT(telegram_id) DO UPDATE SET plan=excluded.plan,expires_at=excluded.expires_at,activated_by=excluded.activated_by,activated_at=CURRENT_TIMESTAMP", (uid, plan.upper(), expiry, admin_id)); db.commit()

async def delete_subscription(uid):
    with connect() as db:
        db.execute("DELETE FROM subscriptions WHERE telegram_id=?", (uid,)); db.commit()

async def get_subscription(uid):
    from datetime import datetime, timezone
    with connect() as db:
        r = db.execute("SELECT plan,expires_at FROM subscriptions WHERE telegram_id=?", (uid,)).fetchone()
    if not r:
        return None
    try:
        expiry = datetime.fromisoformat(r[1])
        if expiry <= datetime.now(timezone.utc):
            await delete_subscription(uid)
            return None
    except ValueError:
        return None
    return {"plan": r[0], "expires_at": r[1]}

async def list_subscriptions():
    with connect() as db:
        return [dict(r) for r in db.execute("SELECT telegram_id,plan,expires_at FROM subscriptions ORDER BY expires_at").fetchall()]

async def get_usage(uid, tool):
    from datetime import date
    with connect() as db:
        r = db.execute("SELECT count FROM usage WHERE telegram_id=? AND tool=? AND usage_date=?", (uid, tool, date.today().isoformat())).fetchone()
        return int(r[0]) if r else 0

async def increment_usage(uid, tool):
    from datetime import date
    with connect() as db:
        db.execute("INSERT INTO usage(telegram_id,tool,usage_date,count) VALUES(?,?,?,1) ON CONFLICT(telegram_id,tool,usage_date) DO UPDATE SET count=count+1", (uid, tool, date.today().isoformat())); db.commit()

async def set_setting(key, value):
    with connect() as db:
        db.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value)); db.commit()

async def get_setting(key, default=""):
    with connect() as db:
        r = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return r[0] if r else default

async def add_force_join(chat_id, title, url):
    with connect() as db:
        db.execute("INSERT OR REPLACE INTO force_join(chat_id,title,invite_url) VALUES(?,?,?)", (chat_id, title, url)); db.commit()

async def remove_force_join(chat_id):
    with connect() as db:
        db.execute("DELETE FROM force_join WHERE chat_id=?", (chat_id,)); db.commit()

async def list_force_join():
    with connect() as db:
        return [dict(r) for r in db.execute("SELECT chat_id,title,invite_url FROM force_join").fetchall()]

async def create_payment(uid, plan):
    with connect() as db:
        cur = db.execute("INSERT INTO payments(telegram_id,plan) VALUES(?,?)", (uid, plan)); db.commit(); return cur.lastrowid


async def get_payment(payment_id):
    with connect() as db:
        row = db.execute("SELECT id,telegram_id,plan,status,created_at FROM payments WHERE id=?", (payment_id,)).fetchone()
        return dict(row) if row else None

async def set_payment_status(payment_id, status, reviewer_id, approved_plan=None):
    with connect() as db:
        cur = db.execute(
            "UPDATE payments SET status=? WHERE id=? AND status='pending'",
            (status, payment_id)
        )
        db.commit()
        return cur.rowcount == 1

async def list_pending_payments():
    with connect() as db:
        return [dict(r) for r in db.execute(
            "SELECT id,telegram_id,plan,status,created_at FROM payments WHERE status='pending' ORDER BY id DESC"
        ).fetchall()]
        
