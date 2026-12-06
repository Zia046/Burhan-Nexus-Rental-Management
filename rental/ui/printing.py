"""Make a document PDF and print it (chosen printer) or open it in the PDF viewer."""
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from PySide6.QtWidgets import QFileDialog

from ..services import documents, export, settings
from . import widgets as W


def docs_folder(db) -> Path:
    p = db.data_dir / "exports" / "documents"
    p.mkdir(parents=True, exist_ok=True)
    return p


def open_file(path):
    if sys.platform.startswith("win"):
        os.startfile(str(path))  # noqa: S606
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


def deliver(parent, db, path, action="auto"):
    """action: 'print' (to the printer from Settings, else the Windows default), 'open' (PDF viewer),
    'auto' (print when a printer is chosen in Settings, otherwise open)."""
    if os.environ.get("BN_NO_OPEN"):          # automatic tests
        return path
    printer = settings.get(db, "printer_name")
    if action == "print" or (action == "auto" and printer):
        try:
            from .direct_print import direct_print
            direct_print(path, printer or None)
            return path
        except Exception as exc:
            W.error(parent, f"Could not print ({exc}). The document will open so you can print it from the viewer.")
    open_file(path)
    return path


def _size(db, size=None):
    return size or settings.get(db, "receipt_size") or "A4"


def rental_agreement(parent, db, rental_id, action="auto"):
    no = db.value("SELECT rental_no FROM rentals WHERE id=?", (rental_id,))
    path = documents.rental_agreement(db, rental_id, docs_folder(db) / f"{no}-agreement.pdf")
    return deliver(parent, db, path, action)


def rental_receipt(parent, db, rental_id, size=None, action="auto"):
    size = _size(db, size)
    no = db.value("SELECT rental_no FROM rentals WHERE id=?", (rental_id,))
    path = documents.rental_receipt(db, rental_id, docs_folder(db) / f"{no}-receipt-{size}.pdf", size)
    return deliver(parent, db, path, action)


def return_receipt(parent, db, return_id, size=None, action="auto"):
    size = _size(db, size)
    no = db.value("SELECT return_no FROM rental_returns WHERE id=?", (return_id,))
    path = documents.return_receipt(db, return_id, docs_folder(db) / f"{no}-{size}.pdf", size)
    return deliver(parent, db, path, action)


def sale_invoice(parent, db, sale_id, size=None, action="auto"):
    size = _size(db, size)
    no = db.value("SELECT sale_no FROM sales WHERE id=?", (sale_id,))
    path = documents.sale_invoice(db, sale_id, docs_folder(db) / f"{no}-{size}.pdf", size)
    return deliver(parent, db, path, action)


def payment_receipt(parent, db, payment_id, size=None, action="auto"):
    size = _size(db, size)
    no = db.value("SELECT payment_no FROM payments WHERE id=?", (payment_id,))
    path = documents.payment_receipt(db, payment_id, docs_folder(db) / f"{no}-{size}.pdf", size)
    return deliver(parent, db, path, action)


def customer_statement(parent, db, customer_id, action="open"):
    code = db.value("SELECT code FROM customers WHERE id=?", (customer_id,))
    path = documents.customer_statement(db, customer_id,
                                        docs_folder(db) / f"{code}-statement-{datetime.now():%Y%m%d-%H%M}.pdf")
    return deliver(parent, db, path, action)


def export_report(parent, db, report, fmt):
    """fmt: 'pdf' | 'xlsx' | 'print'. Asks where to save for pdf/xlsx."""
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    base = f"{report.title.replace(' ', '_')}-{stamp}"
    if fmt == "print":
        path = export.to_pdf(db, report, db.data_dir / "exports" / f"{base}.pdf")
        return deliver(parent, db, path, "print")
    ext = "PDF files (*.pdf)" if fmt == "pdf" else "Excel files (*.xlsx)"
    default = str(db.data_dir / "exports" / f"{base}.{fmt}")
    if os.environ.get("BN_NO_OPEN"):
        target = default
    else:
        target, _ = QFileDialog.getSaveFileName(parent, "Save report", default, ext)
        if not target:
            return None
    path = export.to_pdf(db, report, target) if fmt == "pdf" else export.to_excel(db, report, target)
    if not os.environ.get("BN_NO_OPEN"):
        if W.confirm(parent, f"Saved:\n{path}\n\nOpen it now?", "Report saved"):
            open_file(path)
    return path


def list_printers():
    from .direct_print import list_printers as lp
    return lp()
