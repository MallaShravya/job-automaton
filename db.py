import sqlite3
import hashlib
from dataclasses import dataclass, asdict
from datetime import datetime, timedelta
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


def update_description(conn: sqlite3.Connection, url_hash: str, description: str):
    """Persist posting text fetched after the row was first inserted.

    Worth storing rather than holding in memory: a job deferred by a CLI error is
    re-screened next run, and without this it would be re-fetched from the source
    every time.
    """
    conn.execute(
        "UPDATE jobs SET description = ? WHERE url_hash = ?",
        (description, url_hash),
    )
    conn.commit()


def _age_cutoff(max_age_days: int) -> str:
    """ISO timestamp for the oldest discovery time still considered fresh."""
    return (datetime.utcnow() - timedelta(days=max_age_days)).isoformat()


def expire_stale(conn: sqlite3.Connection, max_age_days: int) -> int:
    """Retire unsent jobs older than the freshness window. Returns how many.

    A digest is only worth reading if it is current. Each run screens at most
    MAX_SCREENED_PER_RUN and sends at most max_notifications, so on a busy day
    the surplus would otherwise sit in the queue and dribble out days later.
    Retiring is marking notified, NOT deleting: the row is what stops the same
    URL being rediscovered as new tomorrow.
    """
    cur = conn.execute(
        "UPDATE jobs SET notified = 1 WHERE notified = 0 AND discovered_at < ?",
        (_age_cutoff(max_age_days),),
    )
    conn.commit()
    return cur.rowcount


def get_unnotified(conn: sqlite3.Connection,
                   max_age_days: int | None = None) -> list[dict]:
    """Unsent jobs, freshest day first and best-scoring within each day.

    Ordering by whole day rather than raw timestamp keeps score meaningful as a
    tiebreak — every job in a run has a distinct discovered_at, so ordering by
    the bare timestamp would sort by scrape order and ignore score entirely.
    """
    sql = "SELECT * FROM jobs WHERE notified = 0"
    params: list = []

    if max_age_days is not None:
        sql += " AND discovered_at >= ?"
        params.append(_age_cutoff(max_age_days))

    sql += " ORDER BY date(discovered_at) DESC, score DESC"
    rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]
