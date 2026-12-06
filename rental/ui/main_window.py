"""Main window: Burhan Nexus sidebar navigation + pages."""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QButtonGroup, QFrame, QHBoxLayout, QLabel, QMainWindow, QPushButton, QStackedWidget,
                               QVBoxLayout, QWidget)

from ..config import APP_NAME, APP_VERSION, DEVELOPED_BY
from ..services import auth, backup, licensing
from ..services.common import ROLE_LABELS, can
from . import widgets as W

NAV = [
    # key, label, permission (None = everyone), shortcut
    ("dashboard", "Dashboard", None, "F1"),
    ("new_rental", "New Rental", "rentals", "F2"),
    ("active", "Active Rentals", "rentals", "F3"),
    ("returns", "Rental Returns", "rentals", "F4"),
    ("customers", "Customers", None, "F5"),
    ("inventory", "Inventory", None, "F6"),
    ("maintenance", "Maintenance", None, "F7"),
    ("sales", "Sales && POS", "sales", "F8"),
    ("payments", "Payments", "payments", "F9"),
    ("expenses", "Expenses", "expenses", None),
    ("accounts", "Accounts", "reports", None),
    ("reports", "Reports", None, "F10"),
    ("settings", "Settings", None, None),
]


class MainWindow(QMainWindow):
    def __init__(self, db, data_dir=None):
        super().__init__()
        self.db = db
        self.data_dir = data_dir or db.data_dir
        self.setWindowTitle(APP_NAME)
        self.resize(1360, 820)
        self.pages = {}
        root = QWidget()
        lay = QHBoxLayout(root)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self._sidebar())
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        right.addWidget(self._topbar())
        self.stack = QStackedWidget()
        right.addWidget(self.stack, 1)
        lay.addLayout(right, 1)
        self.setCentralWidget(root)
        self.open_page("dashboard")
        self._clock = QTimer(self)
        self._clock.timeout.connect(self._tick)
        self._clock.start(60_000)

    # ---------------- layout ----------------
    def _sidebar(self):
        side = QFrame()
        side.setObjectName("sidebar")
        side.setFixedWidth(220)
        lay = QVBoxLayout(side)
        lay.setContentsMargins(12, 16, 12, 12)
        lay.setSpacing(3)
        brand = QHBoxLayout()
        brand.setSpacing(4)
        a, b = QLabel("BURHAN"), QLabel("NEXUS")
        a.setObjectName("brand")
        b.setObjectName("brandRed")
        brand.addWidget(a)
        brand.addWidget(b)
        brand.addStretch(1)
        lay.addLayout(brand)
        sub = QLabel("Rental Management")
        sub.setObjectName("sidebarSmall")
        lay.addWidget(sub)
        lay.addSpacing(12)
        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_buttons = {}
        for key, text, perm, sc in NAV:
            if perm and not can(self.db, perm):
                continue
            btn = QPushButton(text + (f"   ({sc})" if sc else ""))
            btn.setObjectName("nav")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, k=key: self.open_page(k))
            self.nav_group.addButton(btn)
            self.nav_buttons[key] = btn
            lay.addWidget(btn)
            if sc:
                s = QShortcut(QKeySequence(sc), self)
                s.activated.connect(lambda k=key: self.open_page(k))
        lay.addStretch(1)
        lab = QLabel(f"{DEVELOPED_BY}\nVersion {APP_VERSION}")
        lab.setObjectName("sidebarSmall")
        lay.addWidget(lab)
        return side

    def _topbar(self):
        bar = QFrame()
        bar.setObjectName("topbar")
        bar.setFixedHeight(52)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(22, 6, 16, 6)
        self.company_label = QLabel()
        self.company_label.setObjectName("big")
        lay.addWidget(self.company_label)
        lay.addStretch(1)
        self.licence_label = QLabel()
        self.licence_label.setObjectName("subtitle")
        lay.addWidget(self.licence_label)
        lay.addSpacing(16)
        self.user_label = QLabel()
        lay.addWidget(self.user_label)
        lay.addWidget(W.button("Logout", self.logout, "secondary"))
        self.refresh_header()
        return bar

    def refresh_header(self):
        c = auth.company(self.db)
        self.company_label.setText(c["name"] if c else "")
        u = self.db.user or {}
        self.user_label.setText(f"{u.get('full_name', '')} ({ROLE_LABELS.get(u.get('role'), '')})")
        try:
            self.licence_label.setText(licensing.overall(self.data_dir)["label"])
        except Exception:
            self.licence_label.setText("")

    def _tick(self):
        page = self.stack.currentWidget()
        if page is not None and getattr(page, "auto_refresh", False):
            page.refresh()

    # ---------------- pages ----------------
    def _make(self, key):
        from . import (pages_customers, pages_dashboard, pages_inventory, pages_maintenance, pages_money,
                       pages_rentals, pages_reports, pages_sales, pages_settings)
        return {
            "dashboard": pages_dashboard.DashboardPage, "new_rental": pages_rentals.NewRentalPage,
            "active": pages_rentals.ActiveRentalsPage, "returns": pages_rentals.ReturnsPage,
            "customers": pages_customers.CustomersPage, "inventory": pages_inventory.InventoryPage,
            "maintenance": pages_maintenance.MaintenancePage, "sales": pages_sales.SalesPage,
            "payments": pages_money.PaymentsPage, "expenses": pages_money.ExpensesPage,
            "accounts": pages_money.AccountsPage, "reports": pages_reports.ReportsPage,
            "settings": pages_settings.SettingsPage,
        }[key](self)

    def open_page(self, key, **kw):
        if key not in self.nav_buttons:
            return None
        page = self.pages.get(key)
        if page is None:
            page = self._make(key)
            self.pages[key] = page
            self.stack.addWidget(page)
        self.nav_buttons[key].setChecked(True)
        if kw and hasattr(page, "prepare"):
            page.prepare(**kw)
        if self.stack.currentWidget() is page:
            page.refresh()
        else:
            self.stack.setCurrentWidget(page)
        return page

    def logout(self):
        if W.confirm(self, "Log out now?"):
            self._logout = True
            self.close()

    def closeEvent(self, ev):
        if not getattr(self, "_restored", False):
            try:
                backup.auto_backup(self.db)
            except Exception:
                pass
        super().closeEvent(ev)
