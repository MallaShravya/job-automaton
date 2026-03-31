import sqlite3
import hashlib
from dataclasses import dataclass, asdict
from datetime import datetime
from pathlib import Path
from typing import Optional

DB_PATH = Path(__file__).parent / "jobs.db"


@dataclass
class Job:
    source: str
    title: str
    company: str
    url: str
    description: str
    posted_at: Optional[str] = None
    discovered_at: Optional[str] = None
    notified: bool = False
    score: float = 0.0
    url_hash: Optional[str] = None

    def __post_init__(self):
        if not self.discovered_at:
            self.discovered_at = datetime.utcnow().isoformat()
        if not self.url_hash:
            self.url_hash = hashlib.sha256(self.url.encode()).hexdigest()[:16]


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            url_hash TEXT UNIQUE,
            source TEXT NOT NULL,
            title TEXT NOT NULL,
            company TEXT DEFAULT '',
            url TEXT NOT NULL,
            description TEXT DEFAULT '',
            posted_at TEXT,
            discovered_at TEXT,
            notified INTEGER DEFAULT 0,
            score REAL DEFAULT 0.0
        )
    """)
    conn.commit()
    return conn


def insert_job(conn: sqlite3.Connection, job: Job) -> bool:
    """Insert a job if not already present. Returns True if inserted (new job)."""
    try:
        conn.execute(
            """INSERT INTO jobs (url_hash, source, title, company, url, description,
               posted_at, discovered_at, notified, score)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (job.url_hash, job.source, job.title, job.company, job.url,
             job.description, job.posted_at, job.discovered_at, 0, job.score),
        )
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False


def mark_notified(conn: sqlite3.Connection, url_hash: str):
    conn.execute("UPDATE jobs SET notified = 1 WHERE url_hash = ?", (url_hash,))
    conn.commit()


def get_unnotified(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM jobs WHERE notified = 0 ORDER BY score DESC"
    ).fetchall()
    return [dict(r) for r in rows]
