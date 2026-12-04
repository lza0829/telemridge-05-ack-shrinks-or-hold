from __future__ import annotations
import sqlite3
from contextlib import contextmanager
from app.config import DB_PATH


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextmanager
def db():
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS devices(
          id INTEGER PRIMARY KEY,
          name TEXT NOT NULL UNIQUE,
          online TEXT NOT NULL DEFAULT '是',
          last_seen TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS policy(
          id INTEGER PRIMARY KEY CHECK(id=1),
          buffer_cap INTEGER NOT NULL,
          soft_water INTEGER NOT NULL,
          hard_water INTEGER NOT NULL,
          backpressure TEXT NOT NULL,
          downsample_n INTEGER NOT NULL,
          replay_window_sec INTEGER NOT NULL,
          frozen TEXT NOT NULL DEFAULT '否',
          ack_depth_mode TEXT NOT NULL DEFAULT '立刻释放',
          current_device_id INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS buffer_rows(
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          device_id INTEGER NOT NULL,
          seq INTEGER NOT NULL,
          payload TEXT NOT NULL,
          status TEXT NOT NULL,
          at TEXT NOT NULL,
          ack_state TEXT NOT NULL DEFAULT '未回执',
          ack_ref TEXT,
          UNIQUE(device_id, seq)
        );
        CREATE TABLE IF NOT EXISTS disconnects(
          device_id INTEGER PRIMARY KEY,
          since TEXT,
          pending INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS acks(
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          device_id INTEGER NOT NULL,
          seq INTEGER NOT NULL,
          cloud_ref TEXT NOT NULL,
          at TEXT NOT NULL,
          source TEXT NOT NULL DEFAULT '在缓',
          mode TEXT NOT NULL DEFAULT '立刻释放',
          depth_before INTEGER,
          depth_after INTEGER
        );
        CREATE TABLE IF NOT EXISTS half_ack(
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          device_id INTEGER NOT NULL,
          seq INTEGER NOT NULL,
          cloud_ref TEXT NOT NULL,
          status TEXT NOT NULL DEFAULT '进行中',
          at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS half_ingest(
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          device_id INTEGER NOT NULL,
          payload TEXT NOT NULL,
          status TEXT NOT NULL,
          at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS events(
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          device_id INTEGER,
          kind TEXT NOT NULL,
          detail TEXT NOT NULL,
          at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS verify_proj(
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          kind TEXT NOT NULL,
          projection TEXT NOT NULL,
          at TEXT NOT NULL
        );
        """
    )
    migrate(conn)


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def migrate(conn: sqlite3.Connection) -> None:
    """把早于回执深度分叉的库就地补列，保留原有数据。"""
    adds = {
        "policy": {
            "ack_depth_mode": "TEXT NOT NULL DEFAULT '立刻释放'",
            "current_device_id": "INTEGER NOT NULL DEFAULT 1",
        },
        "buffer_rows": {
            "ack_state": "TEXT NOT NULL DEFAULT '未回执'",
            "ack_ref": "TEXT",
        },
        "acks": {
            "source": "TEXT NOT NULL DEFAULT '在缓'",
            "mode": "TEXT NOT NULL DEFAULT '立刻释放'",
            "depth_before": "INTEGER",
            "depth_after": "INTEGER",
        },
    }
    for table, cols in adds.items():
        existing = _columns(conn, table)
        for name, decl in cols.items():
            if name not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
    conn.execute("CREATE TABLE IF NOT EXISTS half_ack("
                 "id INTEGER PRIMARY KEY AUTOINCREMENT,"
                 "device_id INTEGER NOT NULL,"
                 "seq INTEGER NOT NULL,"
                 "cloud_ref TEXT NOT NULL,"
                 "status TEXT NOT NULL DEFAULT '进行中',"
                 "at TEXT NOT NULL)")
