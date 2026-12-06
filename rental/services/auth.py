"""First-time company registration, the permanent Company ID, users and login."""
import hashlib
import hmac
import os
import re
import shutil
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from ..config import LOCKOUT_SECONDS, MAX_LOGIN_ATTEMPTS
from ..db import db_path, open_db
from .common import (DT_FMT, ROLES, ServiceError, audit, clean, now, now_text, require, required)

PBKDF2_ROUNDS = 200_000
MOBILE_RE = re.compile(r"^\+?[0-9][0-9 \-]{8,16}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# ---------------- passwords ----------------
def _hash(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), PBKDF2_ROUNDS).hex()


def check_password_strength(password: str):
    if len(password or "") < 6:
        raise ServiceError("Password must be at least 6 characters long.")


def _new_hash(password: str) -> tuple[str, str]:
    salt = os.urandom(16).hex()
    return _hash(password, salt), salt


# ---------------- company ----------------
def validate_mobile(mobile: str) -> str:
    m = clean(mobile)
    if not MOBILE_RE.match(m):
        raise ServiceError("Mobile Number is not valid (example: 03001234567).")
    return m


def _company_values(name, owner, mobile, address, email):
    email = clean(email)
    if email and not EMAIL_RE.match(email):
        raise ServiceError("Email is not valid.")
    return (required(name, "Company Name"), required(owner, "Owner Name"), validate_mobile(mobile),
            required(address, "Address"), email)


def is_registered(data_dir) -> bool:
    p = db_path(data_dir)
    if not p.exists():
        return False
    db = open_db(data_dir)
    try:
        return company(db) is not None and db.value("SELECT COUNT(*) FROM users") > 0
    finally:
        db.close()


def company(db):
    return db.one("SELECT * FROM company WHERE id=1")


def _store_logo(db, logo_source) -> str:
    if not logo_source:
        return ""
    src = Path(logo_source)
    if not src.exists():
        raise ServiceError("The selected logo file was not found.")
    if src.suffix.lower() not in (".png", ".jpg", ".jpeg", ".bmp"):
        raise ServiceError("Logo must be a PNG, JPG or BMP picture.")
    folder = db.data_dir / "logo"
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / f"company_logo{src.suffix.lower()}"
    if src.resolve() != dest.resolve():
        for old in folder.glob("company_logo.*"):
            old.unlink(missing_ok=True)
        shutil.copyfile(src, dest)
    return str(dest.relative_to(db.data_dir)).replace("\\", "/")


def logo_file(db) -> Path | None:
    c = company(db)
    if c and c["logo_path"]:
        p = db.data_dir / c["logo_path"]
        if p.exists():
            return p
    return None


def register(data_dir, name, owner, mobile, address, email="", logo=None,
             admin_username="admin", admin_password="", admin_password2=None):
    """First launch: saves the company (with a permanent UUID Company ID) and the administrator login.

    Returns the open database. Refuses to run twice: the Company ID is created only once, ever.
    """
    values = _company_values(name, owner, mobile, address, email)
    username = required(admin_username, "Admin Username")
    if admin_password2 is not None and admin_password != admin_password2:
        raise ServiceError("The two passwords do not match.")
    check_password_strength(admin_password)
    db = open_db(data_dir)
    try:
        if company(db) is not None:
            raise ServiceError("This software is already registered.")
        with db.transaction():
            ts = now_text()
            db.execute("INSERT INTO company (id, company_uid, name, owner_name, mobile, address, email, logo_path, "
                       "registered_at, updated_at) VALUES (1,?,?,?,?,?,?,?,?,?)",
                       (str(uuid.uuid4()).upper(), *values, "", ts, ts))
            if logo:
                db.execute("UPDATE company SET logo_path=? WHERE id=1", (_store_logo(db, logo),))
            h, s = _new_hash(admin_password)
            db.execute("INSERT INTO users (username, full_name, role, password_hash, salt, created_at) "
                       "VALUES (?,?,?,?,?,?)", (username, values[1], "admin", h, s, ts))
            audit(db, "Company registered", "company", 1, values[0])
    except Exception:
        db.close()
        raise
    return db


def update_company(db, name, owner, mobile, address, email="", logo=None, remove_logo=False):
    """Edit company details. The Company ID never changes."""
    require(db, "settings")
    values = _company_values(name, owner, mobile, address, email)
    with db.transaction():
        db.execute("UPDATE company SET name=?, owner_name=?, mobile=?, address=?, email=?, updated_at=? WHERE id=1",
                   (*values, now_text()))
        if remove_logo:
            db.execute("UPDATE company SET logo_path='' WHERE id=1")
        elif logo:
            db.execute("UPDATE company SET logo_path=? WHERE id=1", (_store_logo(db, logo),))
        audit(db, "Company details changed", "company", 1, values[0])


# ---------------- login ----------------
def login(data_dir, username, password):
    """Returns the open database with db.user set, or raises ServiceError."""
    db = open_db(data_dir)
    try:
        user = db.one("SELECT * FROM users WHERE username=?", (clean(username),))
        if not user or not user["active"]:
            raise ServiceError("Wrong username or password.")
        if user["locked_until"] and datetime.strptime(user["locked_until"], DT_FMT) > now():
            raise ServiceError("Too many wrong attempts. Try again in a few minutes.")
        if not hmac.compare_digest(_hash(password or "", user["salt"]), user["password_hash"]):
            fails = user["failed_attempts"] + 1
            locked = ""
            if fails >= MAX_LOGIN_ATTEMPTS:
                locked = (now() + timedelta(seconds=LOCKOUT_SECONDS)).strftime(DT_FMT)
                fails = 0
            db.execute("UPDATE users SET failed_attempts=?, locked_until=? WHERE id=?", (fails, locked, user["id"]))
            raise ServiceError("Wrong username or password.")
        db.execute("UPDATE users SET failed_attempts=0, locked_until='' WHERE id=?", (user["id"],))
        db.user = {k: user[k] for k in ("id", "username", "full_name", "role")}
        with db.transaction():
            audit(db, "Login", "users", user["id"])
        return db
    except Exception:
        db.close()
        raise


# ---------------- users ----------------
def list_users(db):
    return db.all("SELECT id, username, full_name, role, active, created_at FROM users ORDER BY username")


def add_user(db, username, full_name, role, password):
    require(db, "users")
    if role not in ROLES:
        raise ServiceError("Choose a role.")
    username, full_name = required(username, "Username"), required(full_name, "Full Name")
    check_password_strength(password)
    if db.one("SELECT 1 FROM users WHERE username=?", (username,)):
        raise ServiceError("This username is already taken.")
    h, s = _new_hash(password)
    with db.transaction():
        uid = db.insert("INSERT INTO users (username, full_name, role, password_hash, salt, created_at) "
                        "VALUES (?,?,?,?,?,?)", (username, full_name, role, h, s, now_text()))
        audit(db, "User added", "users", uid, f"{username} ({role})")
    return uid


def _active_admins(db, except_id=None):
    return db.value("SELECT COUNT(*) FROM users WHERE role='admin' AND active=1 AND id<>?", (except_id or 0,))


def update_user(db, user_id, full_name, role, active):
    require(db, "users")
    if role not in ROLES:
        raise ServiceError("Choose a role.")
    user = db.one("SELECT * FROM users WHERE id=?", (user_id,))
    if not user:
        raise ServiceError("User not found.")
    if user["role"] == "admin" and (role != "admin" or not active) and _active_admins(db, user_id) == 0:
        raise ServiceError("At least one active Administrator is needed.")
    with db.transaction():
        db.execute("UPDATE users SET full_name=?, role=?, active=? WHERE id=?",
                   (required(full_name, "Full Name"), role, 1 if active else 0, user_id))
        audit(db, "User changed", "users", user_id, f"{user['username']}: {role}, active={bool(active)}")


def reset_password(db, user_id, new_password):
    require(db, "users")
    check_password_strength(new_password)
    h, s = _new_hash(new_password)
    with db.transaction():
        db.execute("UPDATE users SET password_hash=?, salt=?, failed_attempts=0, locked_until='' WHERE id=?",
                   (h, s, user_id))
        audit(db, "Password reset", "users", user_id)


def change_password(db, old_password, new_password, new_password2=None):
    if not db.user:
        raise ServiceError("Not logged in.")
    user = db.one("SELECT * FROM users WHERE id=?", (db.user["id"],))
    if not hmac.compare_digest(_hash(old_password or "", user["salt"]), user["password_hash"]):
        raise ServiceError("The current password is wrong.")
    if new_password2 is not None and new_password != new_password2:
        raise ServiceError("The two new passwords do not match.")
    check_password_strength(new_password)
    h, s = _new_hash(new_password)
    with db.transaction():
        db.execute("UPDATE users SET password_hash=?, salt=? WHERE id=?", (h, s, user["id"]))
        audit(db, "Password changed", "users", user["id"])
