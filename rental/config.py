"""Application-wide constants and the data-folder rules."""
import os
from pathlib import Path

APP_NAME = "Burhan Nexus Rental Management"
APP_SHORT = "BN Rental"
APP_VERSION = "1.0.0"
EXE_NAME = "BNRentalManagement"
DATA_FOLDER_NAME = "BurhanNexusRentalData"
DB_FILE = "rental.db"

# Fixed developer contact (printed on documents and shown in About; not editable in the program)
DEVELOPER_NAME = "Burhan Nexus"
DEVELOPER_PHONE = "+92 347 5093446"
DEVELOPER_EMAIL = "ziaullah.046@gmail.com"
DEVELOPED_BY = "Developed by Burhan Nexus"

MAX_LOGIN_ATTEMPTS = 5
LOCKOUT_SECONDS = 300

SUBFOLDERS = ("", "backups", "images", "logo", "exports")


def resolve_data_dir(override: str | os.PathLike | None = None) -> tuple[Path, bool]:
    """Return (data_dir, used_fallback).

    Windows: D:\\BurhanNexusRentalData, or C:\\BurhanNexusRentalData when there is no drive D:.
    The folder is outside the program folder, so installing a new version never touches the data.
    `override` (or the BN_RENTAL_DATA environment variable) is used by tests and development.
    """
    override = override or os.environ.get("BN_RENTAL_DATA")
    if override:
        base, fallback = Path(override), False
    elif os.name == "nt" and Path("D:\\").exists():
        base, fallback = Path("D:\\") / DATA_FOLDER_NAME, False
    elif os.name == "nt":
        base, fallback = Path("C:\\") / DATA_FOLDER_NAME, True
    else:  # development on Linux / macOS
        base, fallback = Path.home() / DATA_FOLDER_NAME, True
    for sub in SUBFOLDERS:
        (base / sub).mkdir(parents=True, exist_ok=True)
    return base, fallback
