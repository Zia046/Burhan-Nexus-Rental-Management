"""Backup and restore.

A backup is one .bnrbak file (a zip) holding a consistent copy of the database (SQLite online backup), the
company logo and item pictures, and a manifest with a SHA-256 checksum. Every backup is validated after it is
written, and again before it is restored. Restoring first saves a safety copy of the current data."""
import hashlib
import json
import shutil
import sqlite3
import tempfile
import zipfile
from datetime import date, datetime
from pathlib import Path

from ..config import APP_NAME, APP_VERSION, DB_FILE
from ..db.migrations import LATEST_VERSION
from . import settings
from .common import ServiceError, audit, require

EXT = ".bnrbak"


def default_folder(db) -> Path:
    custom = settings.get(db, "backup_dir")
    folder = Path(custom) if custom else db.data_dir / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def create_backup(db, folder=None, kind="manual") -> Path:
    if kind == "manual":
        require(db, "backup")
    folder = Path(folder) if folder else default_folder(db)
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = folder / f"BNRental-{kind}-{stamp}{EXT}"
    n = 1
    while target.exists():
        target = folder / f"BNRental-{kind}-{stamp}-{n}{EXT}"
        n += 1
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / DB_FILE
        dest = sqlite3.connect(str(copy))
        try:
            db.conn.backup(dest)
        finally:
            dest.close()
        company = db.one("SELECT company_uid, name FROM company WHERE id=1") or {}
        manifest = {"app": APP_NAME, "app_version": APP_VERSION, "schema_version": db.schema_version(),
                    "company_uid": company.get("company_uid", ""), "company_name": company.get("name", ""),
                    "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "kind": kind,
                    "db_sha256": _sha256(copy)}
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(copy, DB_FILE)
            for sub in ("logo", "images"):
                for f in (db.data_dir / sub).glob("*") if (db.data_dir / sub).exists() else []:
                    if f.is_file():
                        z.write(f, f"{sub}/{f.name}")
            z.writestr("manifest.json", json.dumps(manifest, indent=2))
    validate_backup(target)                      # never leave a broken backup unnoticed
    with db.transaction():
        audit(db, "Backup created", "backup", None, str(target))
    return target


def validate_backup(path) -> dict:
    """Checks the file completely. Returns the manifest, or raises ServiceError with the reason."""
    path = Path(path)
    if not path.exists():
        raise ServiceError("Backup file not found.")
    try:
        with zipfile.ZipFile(path) as z:
            if z.testzip() is not None:
                raise ServiceError("The backup file is damaged.")
            names = set(z.namelist())
            if "manifest.json" not in names or DB_FILE not in names:
                raise ServiceError("This is not a Burhan Nexus Rental Management backup.")
            manifest = json.loads(z.read("manifest.json"))
            with tempfile.TemporaryDirectory() as tmp:
                z.extract(DB_FILE, tmp)
                copy = Path(tmp) / DB_FILE
                if _sha256(copy) != manifest.get("db_sha256"):
                    raise ServiceError("The backup file is damaged (checksum does not match).")
                con = sqlite3.connect(str(copy))
                try:
                    if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                        raise ServiceError("The database inside the backup is damaged.")
                    ver = con.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] or 0
                    if ver > LATEST_VERSION:
                        raise ServiceError("This backup was made by a newer version. Install the latest version first.")
                    if not con.execute("SELECT COUNT(*) FROM company").fetchone()[0]:
                        raise ServiceError("The backup does not contain company registration.")
                    manifest["counts"] = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                                          for t in ("customers", "inventory_items", "rentals", "sales", "payments")}
                finally:
                    con.close()
    except zipfile.BadZipFile:
        raise ServiceError("The backup file is damaged or is not a backup.") from None
    except (json.JSONDecodeError, sqlite3.DatabaseError) as exc:
        raise ServiceError(f"The backup file is damaged ({exc}).") from None
    return manifest


def restore_backup(data_dir, path, confirmed=False) -> dict:
    """Replace the current data with the backup. The caller must close every open database connection first
    and must have asked the user to confirm (confirmed=True). A safety copy of the current data is kept."""
    if not confirmed:
        raise ServiceError("Restoring replaces all current data. Please confirm first.")
    data_dir = Path(data_dir)
    manifest = validate_backup(path)
    safety = None
    current = data_dir / DB_FILE
    if current.exists():
        folder = data_dir / "backups"
        from ..db import open_db
        cur = open_db(data_dir)
        try:
            cur.user = {"username": "system", "role": "admin"}
            safety = create_backup(cur, folder, kind="before-restore")
        finally:
            cur.close()
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(path) as z:
        z.extractall(tmp)
        for suffix in ("-wal", "-shm"):
            Path(str(current) + suffix).unlink(missing_ok=True)
        shutil.copyfile(Path(tmp) / DB_FILE, current)
        for sub in ("logo", "images"):
            src = Path(tmp) / sub
            if src.exists():
                (data_dir / sub).mkdir(parents=True, exist_ok=True)
                for f in src.iterdir():
                    shutil.copyfile(f, data_dir / sub / f.name)
    from ..db import open_db
    db = open_db(data_dir)               # runs migrations if the backup is from an older version
    try:
        with db.transaction():
            audit(db, "Backup restored", "backup", None, f"{Path(path).name} (safety copy: {safety})")
    finally:
        db.close()
    manifest["safety_copy"] = str(safety) if safety else ""
    return manifest


def list_backups(db, folder=None) -> list[dict]:
    folder = Path(folder) if folder else default_folder(db)
    out = []
    for f in sorted(folder.glob(f"*{EXT}"), key=lambda p: p.stat().st_mtime, reverse=True):
        out.append({"path": str(f), "name": f.name, "size": f.stat().st_size,
                    "modified": datetime.fromtimestamp(f.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")})
    return out


def auto_backup(db, today=None) -> Path | None:
    """Once a day (on start / exit), if Automatic Backup is on. Keeps the newest N automatic backups."""
    if not settings.get_bool(db, "auto_backup"):
        return None
    today = (today or date.today()).isoformat()
    if settings.get(db, "last_auto_backup") == today:
        return None
    path = create_backup(db, kind="auto")
    settings.set_value(db, "last_auto_backup", today, check=False)
    keep = max(1, settings.get_int(db, "backup_keep") or 30)
    autos = sorted(default_folder(db).glob(f"BNRental-auto-*{EXT}"), key=lambda p: p.name, reverse=True)
    for old in autos[keep:]:
        old.unlink(missing_ok=True)
    return path
