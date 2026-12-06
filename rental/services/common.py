"""Small helpers shared by every service: errors, dates, numbering, audit log, permissions."""
from datetime import date, datetime, timedelta

DT_FMT = "%Y-%m-%d %H:%M:%S"
D_FMT = "%Y-%m-%d"
SHOW_DT = "%d-%m-%Y %I:%M %p"
SHOW_D = "%d-%m-%Y"

PAYMENT_METHODS = ("Cash", "Bank Transfer", "JazzCash", "EasyPaisa", "Cheque", "Card", "Other")
CASH_METHOD = "Cash"
DEPOSIT_METHOD = "Security Deposit"          # used when part of a deposit settles charges (no money moves)


class ServiceError(Exception):
    """A rule was broken; the message is shown to the user as it is."""


class PermissionDenied(ServiceError):
    pass


# ---------------- dates ----------------
def now() -> datetime:
    return datetime.now().replace(microsecond=0)


def now_text() -> str:
    return now().strftime(DT_FMT)


def to_text(value) -> str:
    """datetime/date/text -> 'YYYY-MM-DD HH:MM:SS'."""
    if value is None or value == "":
        return now_text()
    if isinstance(value, datetime):
        return value.replace(microsecond=0).strftime(DT_FMT)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day).strftime(DT_FMT)
    return parse_dt(value).strftime(DT_FMT)


def parse_dt(value) -> datetime:
    if isinstance(value, datetime):
        return value.replace(microsecond=0)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    text = str(value).strip()
    for fmt in (DT_FMT, "%Y-%m-%d %H:%M", D_FMT, "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise ServiceError(f"'{value}' is not a valid date/time")


def parse_d(value) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return parse_dt(value).date()


def day_range(d1, d2=None) -> tuple[str, str]:
    """Inclusive date range -> ('YYYY-MM-DD 00:00:00', 'YYYY-MM-DD 23:59:59') for SQL BETWEEN."""
    a = parse_d(d1)
    b = parse_d(d2) if d2 is not None else a
    if b < a:
        a, b = b, a
    return a.strftime(D_FMT) + " 00:00:00", b.strftime(D_FMT) + " 23:59:59"


def show_dt(text) -> str:
    if not text:
        return ""
    return parse_dt(text).strftime(SHOW_DT)


def show_d(text) -> str:
    if not text:
        return ""
    return parse_dt(text).strftime(SHOW_D)


def add_minutes(start, minutes) -> datetime:
    return parse_dt(start) + timedelta(minutes=float(minutes))


def minutes_between(a, b) -> int:
    return int((parse_dt(b) - parse_dt(a)).total_seconds() // 60)


# ---------------- numbering ----------------
PREFIXES = {
    "item": ("ITM-", 4), "customer": ("CUS-", 5), "rental": ("RNT-", 6), "return": ("RET-", 6),
    "payment": ("PAY-", 6), "sale": ("SAL-", 6), "expense": ("EXP-", 5),
}


def next_number(db, kind: str) -> str:
    """Gap-free running numbers, taken inside the caller's transaction."""
    prefix, width = PREFIXES[kind]
    row = db.one("SELECT value FROM counters WHERE name=?", (kind,))
    value = (row["value"] if row else 0) + 1
    if row:
        db.execute("UPDATE counters SET value=? WHERE name=?", (value, kind))
    else:
        db.execute("INSERT INTO counters (name, value) VALUES (?,?)", (kind, value))
    return f"{prefix}{value:0{width}d}"


# ---------------- audit ----------------
def audit(db, action: str, entity: str = "", entity_id=None, details: str = ""):
    db.execute("INSERT INTO audit_logs (logged_at, username, action, entity, entity_id, details) VALUES (?,?,?,?,?,?)",
               (now_text(), db.username, action, entity, entity_id, details[:2000]))


# ---------------- permissions ----------------
ROLES = ("admin", "manager", "operator")
ROLE_LABELS = {"admin": "Administrator", "manager": "Manager", "operator": "Operator"}

PERMISSIONS = {
    "rentals": "Issue rentals, returns and extensions",
    "sales": "Make sales",
    "payments": "Receive payments",
    "refunds": "Refunds and payment reversals",
    "customers": "Add and edit customers",
    "inventory": "Add and edit inventory and prices",
    "stock_adjust": "Stock adjustments, write-offs",
    "delete": "Delete records",
    "edit_datetime": "Correct date and time of transactions",
    "cancel": "Cancel rentals and sales",
    "expenses": "Record expenses",
    "reports": "Financial reports and accounts",
    "settings": "Change settings",
    "users": "Manage users",
    "backup": "Backup and restore",
}

ROLE_PERMISSIONS = {
    "admin": set(PERMISSIONS),
    "manager": set(PERMISSIONS) - {"users", "settings"},
    "operator": {"rentals", "sales", "payments", "customers"},
}


def can(db_or_user, perm: str) -> bool:
    user = getattr(db_or_user, "user", db_or_user)
    if not user:              # services used without a login (tests, first registration) act as admin
        return True
    return perm in ROLE_PERMISSIONS.get(user.get("role", ""), set())


def require(db, perm: str):
    if not can(db, perm):
        raise PermissionDenied(f"You do not have permission: {PERMISSIONS.get(perm, perm)}.")


# ---------------- validation ----------------
def clean(text) -> str:
    return " ".join(str(text or "").split())


def required(value, label: str) -> str:
    v = clean(value)
    if not v:
        raise ServiceError(f"{label} is required.")
    return v


def positive_int(value, label: str, allow_zero: bool = False) -> int:
    try:
        v = int(value)
    except (TypeError, ValueError):
        raise ServiceError(f"{label} must be a whole number.") from None
    if v < 0 or (v == 0 and not allow_zero):
        raise ServiceError(f"{label} must be {'zero or more' if allow_zero else 'more than zero'}.")
    return v


def non_negative_money(value, label: str) -> int:
    v = int(value or 0)
    if v < 0:
        raise ServiceError(f"{label} cannot be negative.")
    return v
