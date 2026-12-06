"""Key/value settings with defaults."""
import json

from .common import ServiceError, audit, require

DEFAULT_TERMS = """1. The equipment remains the property of the company at all times.
2. The customer is responsible for the safe use, custody and return of the equipment in the same condition.
3. Rental charges are calculated from the issue date and time until the actual return date and time.
4. Late returns are charged according to the company's late-return rules.
5. Any damage, loss or missing accessories will be charged to the customer at repair or replacement cost.
6. The security deposit is refundable on return of the equipment in good condition, after adjusting any dues.
7. The equipment must not be sub-let, sold, pledged or taken outside the agreed area without written permission.
8. The customer has checked the equipment and received it in good working condition."""

LATE_FEE_MODES = {
    "none": "No late charges",
    "same_rate": "Charge extra periods at the item's rental rate",
    "per_hour": "Fixed amount per late hour (per unit)",
    "per_day": "Fixed amount per late day (per unit)",
}

DEFAULTS = {
    "currency_symbol": "Rs.",
    "currency_code": "PKR",
    "late_fee_mode": "same_rate",
    "late_fee_amount": "0",          # paisa, used by per_hour / per_day
    "late_grace_minutes": "30",
    "terms": DEFAULT_TERMS,
    "invoice_footer": "Thank you for your business.",
    "receipt_size": "A4",            # A4 | Thermal
    "thermal_width_mm": "80",
    "print_agreement_after_rental": "1",
    "printer_name": "",
    "date_format": "dd-MM-yyyy",
    "time_format": "hh:mm AP",
    "auto_backup": "1",
    "backup_dir": "",
    "backup_keep": "30",
    "last_auto_backup": "",
    "low_stock_default": "1",
    "opening_cash": "0",           # paisa: cash in the box when the software was started
    "invoice_title": "",
}

INT_KEYS = {"opening_cash", "late_fee_amount", "late_grace_minutes", "thermal_width_mm", "backup_keep", "low_stock_default"}


def get(db, key: str, default=None) -> str:
    row = db.one("SELECT value FROM settings WHERE key=?", (key,))
    if row is not None:
        return row["value"]
    return DEFAULTS.get(key, "") if default is None else default


def get_int(db, key: str) -> int:
    try:
        return int(float(get(db, key) or 0))
    except ValueError:
        return int(float(DEFAULTS.get(key, "0") or 0))


def get_bool(db, key: str) -> bool:
    return str(get(db, key)).strip() in ("1", "true", "True", "yes")


def set_many(db, values: dict, check=True):
    if check:
        require(db, "settings")
    for k, v in values.items():
        if k == "late_fee_mode" and v not in LATE_FEE_MODES:
            raise ServiceError("Unknown late fee rule.")
        if k in INT_KEYS:
            try:
                v = str(int(float(v)))
            except (TypeError, ValueError):
                raise ServiceError(f"{k.replace('_', ' ').title()} must be a number.") from None
            if int(v) < 0:
                raise ServiceError(f"{k.replace('_', ' ').title()} cannot be negative.")
    with db.transaction():
        for k, v in values.items():
            db.execute("INSERT INTO settings (key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                       (k, str(v)))
        changed = [k for k in values if not k.startswith("last_")]
        if changed:
            audit(db, "Settings changed", "settings", None, json.dumps(changed))


def set_value(db, key, value, check=True):
    set_many(db, {key: value}, check=check)


def currency(db) -> str:
    return get(db, "currency_symbol") or "Rs."
