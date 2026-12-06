"""Local SQLite database: opening, migrations and transactions."""
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from ..config import DB_FILE
from .migrations import LATEST_VERSION, MIGRATIONS


class DatabaseError(Exception):
    pass


def _dict_factory(cursor, row):
    return {col[0]: row[i] for i, col in enumerate(cursor.description)}


class Database:
    """Thin wrapper around one sqlite3 connection.

    Every operation that changes several records runs inside `with db.transaction():` which takes the write
    lock first (BEGIN IMMEDIATE), so two windows can never issue the same stock twice, and either everything
    is saved or nothing is.
    """

    def __init__(self, path: Path, data_dir: Path):
        self.path = Path(path)
        self.data_dir = Path(data_dir)
        self.conn = sqlite3.connect(str(self.path), isolation_level=None, timeout=15, check_same_thread=False)
        self.conn.row_factory = _dict_factory
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("PRAGMA journal_mode = WAL")
        self.conn.execute("PRAGMA synchronous = FULL")
        self._depth = 0
        self._lock = threading.RLock()
        self.user = None          # the logged-in user (dict) - set by auth.login

    # ---------------- queries ----------------
    def one(self, sql, params=()):
        return self.conn.execute(sql, params).fetchone()

    def all(self, sql, params=()):
        return self.conn.execute(sql, params).fetchall()

    def value(self, sql, params=(), default=None):
        row = self.conn.execute(sql, params).fetchone()
        if not row:
            return default
        v = next(iter(row.values()))
        return default if v is None else v

    def execute(self, sql, params=()):
        return self.conn.execute(sql, params)

    def insert(self, sql, params=()) -> int:
        return self.conn.execute(sql, params).lastrowid

    @contextmanager
    def transaction(self):
        with self._lock:
            outer = self._depth == 0
            if outer:
                self.conn.execute("BEGIN IMMEDIATE")
            else:
                self.conn.execute(f"SAVEPOINT sp{self._depth}")
            self._depth += 1
            try:
                yield self
            except BaseException:
                self._depth -= 1
                if outer:
                    self.conn.execute("ROLLBACK")
                else:
                    self.conn.execute(f"ROLLBACK TO sp{self._depth}")
                    self.conn.execute(f"RELEASE sp{self._depth}")
                raise
            else:
                self._depth -= 1
                if outer:
                    self.conn.execute("COMMIT")
                else:
                    self.conn.execute(f"RELEASE sp{self._depth}")

    @property
    def username(self) -> str:
        return (self.user or {}).get("username", "")

    def schema_version(self) -> int:
        return int(self.value("SELECT MAX(version) FROM schema_migrations", default=0))

    def checkpoint(self):
        try:
            self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except sqlite3.Error:
            pass

    def close(self):
        try:
            self.checkpoint()
            self.conn.close()
        except sqlite3.Error:
            pass


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def migrate(db: Database, backup_before: bool = True) -> list[int]:
    """Apply every migration not applied yet. Returns the versions applied."""
    db.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, name TEXT NOT NULL, "
               "applied_at TEXT NOT NULL)")
    done = {r["version"] for r in db.all("SELECT version FROM schema_migrations")}
    if done and max(done) > LATEST_VERSION:
        raise DatabaseError("This database was made by a newer version of the software. "
                            "Please install the latest version.")
    pending = [m for m in MIGRATIONS if m[0] not in done]
    if pending and done and backup_before:
        _pre_update_copy(db)
    applied = []
    for version, name, sql in pending:
        # executescript() commits on its own, so run the statements one by one inside our transaction
        with db.transaction():
            for stmt in _split_sql(sql):
                db.execute(stmt)
            db.execute("INSERT INTO schema_migrations (version, name, applied_at) VALUES (?,?,?)",
                       (version, name, _now()))
        applied.append(version)
    return applied


def _split_sql(script: str) -> list[str]:
    """Split a script into statements (aware of CREATE TRIGGER ... BEGIN ... END;)."""
    out, buf = [], ""
    for line in script.splitlines(keepends=True):
        if line.strip().startswith("--") and not buf.strip():
            continue
        buf += line
        if sqlite3.complete_statement(buf):
            if buf.strip():
                out.append(buf.strip())
            buf = ""
    if buf.strip():
        out.append(buf.strip())
    return out


def _pre_update_copy(db: Database):
    folder = db.data_dir / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"pre-update-v{db.schema_version()}-{datetime.now():%Y%m%d-%H%M%S}.db"
    dest = sqlite3.connect(str(target))
    try:
        db.conn.backup(dest)
    finally:
        dest.close()


def db_path(data_dir) -> Path:
    return Path(data_dir) / DB_FILE


def open_db(data_dir) -> Database:
    """Open (and create / update) the database in the data folder."""
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    db = Database(db_path(data_dir), data_dir)
    migrate(db)
    return db
