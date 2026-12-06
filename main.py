"""Burhan Nexus Rental Management - entry point:  python main.py"""
import sys
import traceback
from datetime import datetime
from pathlib import Path

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from rental.config import APP_NAME, resolve_data_dir
from rental.services import auth, backup, licensing


def _resource(name) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / "assets" / name


def _install_crash_logger(data_dir):
    """The exe has no console: an unexpected error is written to error_log.txt and shown in a message box."""
    def hook(exc_type, exc, tb):
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        log = Path(data_dir) / "error_log.txt"
        try:
            with open(log, "a", encoding="utf-8") as f:
                f.write(f"\n--- {datetime.now():%Y-%m-%d %H:%M:%S} ---\n{text}")
        except OSError:
            pass
        try:
            QMessageBox.critical(None, APP_NAME, f"Something went wrong:\n\n{exc}\n\nDetails saved in:\n{log}")
        except Exception:
            pass
    sys.excepthook = hook


def run() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    icon = _resource("app.ico")
    if icon.exists():
        app.setWindowIcon(QIcon(str(icon)))
    from rental.ui.fit_screen import FitToScreen
    from rental.ui.theme import STYLESHEET
    app.setStyleSheet(STYLESHEET)
    fit = FitToScreen(app)
    app.installEventFilter(fit)

    data_dir, used_fallback = resolve_data_dir()
    _install_crash_logger(data_dir)
    if used_fallback and not auth.is_registered(data_dir):
        QMessageBox.information(None, APP_NAME, f"Drive D: was not found. Your data will be saved in:\n{data_dir}")

    # 7-day free trial starts by itself; the License Key is asked only after it ends
    from rental.ui.activation import ActivationDialog
    lic = licensing.overall(data_dir)
    if not lic["can_run"]:
        if ActivationDialog(data_dir, lic["reason"]).exec() != QDialog.DialogCode.Accepted:
            return 0
        if not licensing.overall(data_dir)["can_run"]:
            return 0
    elif lic["state"] == "licensed" and lic["days_left"] is not None and lic["days_left"] <= licensing.WARN_DAYS:
        QMessageBox.information(None, APP_NAME, f"Your license ends in {lic['days_left']} day(s). "
                                                "Contact Burhan Nexus to renew.")
    elif lic["state"] == "trial":
        QMessageBox.information(None, APP_NAME, f"Free trial: {lic['days_left']} day(s) left.\n"
                                                "Contact Burhan Nexus for a License Key: +92 347 5093446")

    from rental.ui.start_dialogs import LoginDialog, RegistrationDialog
    if not auth.is_registered(data_dir):
        reg = RegistrationDialog(data_dir)
        if reg.exec() != QDialog.DialogCode.Accepted:
            return 0
        reg.db.close()

    from rental.ui.main_window import MainWindow
    while True:
        login = LoginDialog(data_dir)
        if login.exec() != QDialog.DialogCode.Accepted:
            return 0
        db = login.db
        try:
            backup.auto_backup(db)
        except Exception:
            pass
        window = MainWindow(db, data_dir)
        window.showMaximized()
        app.exec()
        restored = getattr(window, "_restored", False)
        if not restored:
            db.close()
        if restored or not getattr(window, "_logout", False):
            return 0


if __name__ == "__main__":
    sys.exit(run())
