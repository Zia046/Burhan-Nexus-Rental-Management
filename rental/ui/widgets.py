"""Reusable widgets and helpers for every screen."""
import functools
import traceback
from datetime import date, datetime

from PySide6.QtCore import QDate, QDateTime, QRegularExpression, Qt, QTime, QTimer, Signal
from PySide6.QtGui import QColor, QKeySequence, QRegularExpressionValidator, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QComboBox, QDateEdit, QDateTimeEdit, QDialog,
                               QDialogButtonBox, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox,
                               QPushButton, QSizePolicy, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ..money import MoneyError, plain, to_paisa
from ..services.common import ServiceError, show_d, show_dt
from . import theme

DT_DISPLAY = "dd-MM-yyyy hh:mm AP"
D_DISPLAY = "dd-MM-yyyy"


# ---------------- messages ----------------
def info(parent, text, title="Information"):
    QMessageBox.information(parent, title, text)


def error(parent, text, title="Please check"):
    QMessageBox.warning(parent, title, text)


def confirm(parent, text, title="Please confirm") -> bool:
    return QMessageBox.question(parent, title, text, QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes


def safe(fn):
    """Decorator for button handlers: a ServiceError is shown as a message, anything else as an error box."""
    @functools.wraps(fn)
    def wrapper(self, *a, **kw):
        try:
            return fn(self, *a, **kw)
        except (ServiceError, MoneyError) as exc:
            error(self if isinstance(self, QWidget) else None, str(exc))
        except Exception as exc:  # pragma: no cover - unexpected
            traceback.print_exc()
            QMessageBox.critical(self if isinstance(self, QWidget) else None, "Error", f"Something went wrong:\n{exc}")
        return None
    return wrapper


def busy(fn):
    """Show the wait cursor while a slow action runs."""
    @functools.wraps(fn)
    def wrapper(*a, **kw):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            return fn(*a, **kw)
        finally:
            QApplication.restoreOverrideCursor()
    return wrapper


# ---------------- inputs ----------------
class MoneyEdit(QLineEdit):
    """Amount in rupees, returns paisa from .paisa()."""
    changed = Signal()

    def __init__(self, paisa=0, parent=None, allow_empty=False):
        super().__init__(parent)
        self.allow_empty = allow_empty
        self.setValidator(QRegularExpressionValidator(QRegularExpression(r"^\d{0,10}(\.\d{0,2})?$"), self))
        self.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.setPlaceholderText("0.00")
        if paisa is not None and not (allow_empty and paisa == 0):
            self.set_paisa(paisa)
        self.textChanged.connect(lambda _: self.changed.emit())

    def paisa(self):
        text = self.text().strip()
        if text == "" and self.allow_empty:
            return None
        return to_paisa(text or "0")

    def set_paisa(self, paisa):
        if paisa is None:
            self.setText("")
        else:
            v = plain(paisa).replace(",", "")
            self.setText(v[:-3] if v.endswith(".00") else v)


class NumberEdit(QLineEdit):
    def __init__(self, value=None, decimals=True, parent=None):
        super().__init__(parent)
        pattern = r"^\d{0,7}(\.\d{0,2})?$" if decimals else r"^\d{0,7}$"
        self.setValidator(QRegularExpressionValidator(QRegularExpression(pattern), self))
        self.setAlignment(Qt.AlignmentFlag.AlignRight)
        if value is not None:
            self.setText(f"{value:g}" if isinstance(value, float) else str(value))

    def value(self, default=0):
        t = self.text().strip()
        try:
            return float(t) if t else default
        except ValueError:
            return default

    def int_value(self, default=0):
        return int(self.value(default))


def datetime_edit(value=None, parent=None) -> QDateTimeEdit:
    w = QDateTimeEdit(parent)
    w.setCalendarPopup(True)
    w.setDisplayFormat(DT_DISPLAY)
    w.setDateTime(to_qdatetime(value or datetime.now()))
    return w


def date_edit(value=None, parent=None) -> QDateEdit:
    w = QDateEdit(parent)
    w.setCalendarPopup(True)
    w.setDisplayFormat(D_DISPLAY)
    v = value or date.today()
    w.setDate(QDate(v.year, v.month, v.day))
    return w


def to_qdatetime(v) -> QDateTime:
    if isinstance(v, str):
        from ..services.common import parse_dt
        v = parse_dt(v)
    return QDateTime(QDate(v.year, v.month, v.day), QTime(v.hour, v.minute))


def dt_value(w: QDateTimeEdit) -> datetime:
    d, t = w.date(), w.time()
    return datetime(d.year(), d.month(), d.day(), t.hour(), t.minute())


def d_value(w: QDateEdit) -> date:
    d = w.date()
    return date(d.year(), d.month(), d.day())


def combo(items, current=None, parent=None) -> QComboBox:
    """items: list of (label, data) or plain strings."""
    c = QComboBox(parent)
    for it in items:
        if isinstance(it, (tuple, list)):
            c.addItem(str(it[0]), it[1])
        else:
            c.addItem(str(it), it)
    if current is not None:
        set_combo(c, current)
    return c


def set_combo(c: QComboBox, data):
    i = c.findData(data)
    if i >= 0:
        c.setCurrentIndex(i)


def button(text, slot=None, kind="", parent=None, tip="") -> QPushButton:
    b = QPushButton(text, parent)
    if kind:
        b.setObjectName(kind)
    if slot:
        b.clicked.connect(slot)
    if tip:
        b.setToolTip(tip)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


def label(text="", name="", wrap=False) -> QLabel:
    lab = QLabel(text)
    if name:
        lab.setObjectName(name)
    lab.setWordWrap(wrap)
    return lab


def hline() -> QFrame:
    f = QFrame()
    f.setFrameShape(QFrame.Shape.HLine)
    f.setStyleSheet(f"color: {theme.LINE};")
    return f


def hbox(*widgets, stretch_first=False, margins=0, spacing=8) -> QHBoxLayout:
    lay = QHBoxLayout()
    lay.setContentsMargins(margins, margins, margins, margins)
    lay.setSpacing(spacing)
    if stretch_first:
        lay.addStretch(1)
    for w in widgets:
        if w is None:
            lay.addStretch(1)
        elif isinstance(w, int):
            lay.addSpacing(w)
        elif hasattr(w, "addWidget") and not isinstance(w, QWidget):
            lay.addLayout(w)
        else:
            lay.addWidget(w)
    return lay


# ---------------- tables ----------------
class SortItem(QTableWidgetItem):
    def __lt__(self, other):
        a, b = self.data(Qt.ItemDataRole.UserRole + 1), other.data(Qt.ItemDataRole.UserRole + 1)
        if a is not None and b is not None:
            try:
                return a < b
            except TypeError:
                pass
        return self.text().lower() < other.text().lower()


class Table(QTableWidget):
    """Read-only table. columns: [(label, kind)] kind in text|money|int|num|dt|d|status.
    Each row may carry a data value (e.g. the record id) returned by current_data()."""
    activated_row = Signal(object)

    def __init__(self, columns, parent=None, stretch=None):
        super().__init__(0, len(columns), parent)
        self.columns = columns
        self.setHorizontalHeaderLabels([c[0] for c in columns])
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setAlternatingRowColors(True)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(32)
        self.setSortingEnabled(True)
        self.setWordWrap(False)
        h = self.horizontalHeader()
        h.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        h.setStretchLastSection(True)
        h.setSortIndicator(-1, Qt.SortOrder.AscendingOrder)     # keep the order given until the user clicks a header
        self._stretch = stretch
        self.doubleClicked.connect(lambda _: self.activated_row.emit(self.current_data()))
        sc = QShortcut(QKeySequence(Qt.Key.Key_Return), self)
        sc.setContext(Qt.ShortcutContext.WidgetShortcut)
        sc.activated.connect(lambda: self.activated_row.emit(self.current_data()))

    def fill(self, rows, data=None, colors=None):
        """rows: list of lists of raw values; data: per-row value; colors: per-row (fg, bg) or None."""
        self.setSortingEnabled(False)
        self.setRowCount(0)
        self.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, value in enumerate(row):
                kind = self.columns[c][1] if c < len(self.columns) else "text"
                item = SortItem(self._text(value, kind))
                if kind in ("money", "int", "num"):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    item.setData(Qt.ItemDataRole.UserRole + 1, value if isinstance(value, (int, float)) else 0)
                elif kind in ("dt", "d"):
                    item.setData(Qt.ItemDataRole.UserRole + 1, value or "")
                if kind == "money" and isinstance(value, int) and value < 0:
                    item.setForeground(QColor(theme.ERROR))
                if kind == "status" and value in theme.STATUS_COLORS:
                    fg, bg = theme.STATUS_COLORS[value]
                    item.setForeground(QColor(fg))
                    item.setBackground(QColor(bg))
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if c == 0 and data is not None:
                    item.setData(Qt.ItemDataRole.UserRole, data[r])
                if colors and colors[r]:
                    fg, bg = colors[r]
                    if fg:
                        item.setForeground(QColor(fg))
                    if bg:
                        item.setBackground(QColor(bg))
                self.setItem(r, c, item)
        self.setSortingEnabled(True)
        self.resizeColumnsToContents()
        for c in range(self.columnCount()):
            if self.columnWidth(c) > 320:
                self.setColumnWidth(c, 320)
            elif self.columnWidth(c) < 70:
                self.setColumnWidth(c, 70)

    @staticmethod
    def _text(value, kind):
        if value is None:
            return ""
        if kind == "money":
            return plain(value) if isinstance(value, int) else str(value)
        if kind == "dt":
            return show_dt(value) if value else ""
        if kind == "d":
            return show_d(value) if value else ""
        if kind == "num" and isinstance(value, float):
            return f"{value:,.1f}"
        return str(value)

    def current_data(self):
        r = self.currentRow()
        if r < 0:
            return None
        item = self.item(r, 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None


class SearchBox(QLineEdit):
    """Search field that waits for typing to pause before searching."""
    search = Signal(str)

    def __init__(self, placeholder="Search...", parent=None):
        super().__init__(parent)
        self.setPlaceholderText(placeholder)
        self.setClearButtonEnabled(True)
        self.setMinimumWidth(260)
        self._t = QTimer(self)
        self._t.setSingleShot(True)
        self._t.setInterval(250)
        self._t.timeout.connect(lambda: self.search.emit(self.text()))
        self.textChanged.connect(lambda _: self._t.start())
        self.returnPressed.connect(lambda: self.search.emit(self.text()))


# ---------------- cards & pages ----------------
class StatCard(QFrame):
    def __init__(self, title, color=theme.C_NAVY, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        self.setMinimumWidth(170)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(2)
        bar = QFrame()
        bar.setFixedHeight(4)
        bar.setStyleSheet(f"background: {color}; border-radius: 2px;")
        self.value = QLabel("0")
        self.value.setObjectName("cardValue")
        self.value.setStyleSheet(f"color: {color};")
        self.title = QLabel(title)
        self.title.setObjectName("cardLabel")
        lay.addWidget(bar)
        lay.addWidget(self.value)
        lay.addWidget(self.title)

    def set(self, text):
        self.value.setText(str(text))


class Page(QWidget):
    """A main-window page: title row + content. Subclasses implement refresh()."""

    def __init__(self, main, title, subtitle=""):
        super().__init__()
        self.main = main
        self.db = main.db
        self.outer = QVBoxLayout(self)
        self.outer.setContentsMargins(22, 16, 22, 16)
        self.outer.setSpacing(10)
        head = QHBoxLayout()
        box = QVBoxLayout()
        box.setSpacing(0)
        t = QLabel(title)
        t.setObjectName("title")
        box.addWidget(t)
        if subtitle:
            s = QLabel(subtitle)
            s.setObjectName("subtitle")
            box.addWidget(s)
        head.addLayout(box)
        head.addStretch(1)
        self.actions = QHBoxLayout()
        self.actions.setSpacing(8)
        head.addLayout(self.actions)
        self.outer.addLayout(head)

    def add_action(self, text, slot, kind="", tip=""):
        b = button(text, slot, kind, tip=tip)
        self.actions.addWidget(b)
        return b

    def refresh(self):
        pass

    def showEvent(self, ev):
        super().showEvent(ev)
        try:
            self.refresh()
        except ServiceError as exc:
            error(self, str(exc))


class Dialog(QDialog):
    """Dialog with a scroll-free vertical layout and Save/Cancel buttons."""

    def __init__(self, parent, title, width=560, height=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(width, height or 300)
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(18, 16, 18, 14)
        self.layout_.setSpacing(10)
        self.result_value = None

    def add_buttons(self, ok_text="Save", ok_slot=None, cancel_text="Cancel"):
        box = QDialogButtonBox()
        ok = box.addButton(ok_text, QDialogButtonBox.ButtonRole.AcceptRole)
        ok.setDefault(True)
        cancel = box.addButton(cancel_text, QDialogButtonBox.ButtonRole.RejectRole)
        cancel.setObjectName("secondary")
        ok.clicked.connect(ok_slot or self.accept)
        cancel.clicked.connect(self.reject)
        self.layout_.addWidget(box)
        self.ok_button = ok
        return ok


class AmountPanel(QWidget):
    """Label / amount rows that are updated in place (no widgets created or destroyed on every change)."""

    BOLD = "font-weight: 800;"

    def __init__(self, parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QGridLayout
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(4, 4, 4, 4)
        self.grid.setVerticalSpacing(6)
        self.grid.setColumnStretch(0, 1)
        self.rows = []

    def set_rows(self, rows, bold=()):
        """rows: [(label, paisa or text)]; labels listed in `bold` are emphasised."""
        while len(self.rows) < len(rows):
            a, b = QLabel(), QLabel()
            b.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            n = len(self.rows)
            self.grid.addWidget(a, n, 0)
            self.grid.addWidget(b, n, 1)
            self.rows.append((a, b))
        for i, (a, b) in enumerate(self.rows):
            if i < len(rows):
                text, value = rows[i]
                a.setText(text)
                b.setText(plain(value) if isinstance(value, int) else str(value))
                style = self.BOLD if text in bold else ""
                a.setStyleSheet(style)
                b.setStyleSheet(style)
                a.show()
                b.show()
            else:
                a.hide()
                b.hide()


def money_text(db, paisa) -> str:
    from ..services import settings
    return f"{settings.currency(db)} {plain(paisa)}"
