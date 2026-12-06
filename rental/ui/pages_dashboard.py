"""Dashboard: summary cards, alerts, recent rentals and sales."""
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from ..money import plain
from ..services import dashboard
from . import theme
from . import widgets as W

CARDS = [
    ("total_items", "Total Inventory Items", theme.C_NAVY, False),
    ("available", "Available Quantity", theme.C_GREEN, False),
    ("rented", "Currently Rented", theme.C_CYAN, False),
    ("under_repair", "Under Repair", theme.C_PURPLE, False),
    ("damaged", "Damaged Items", theme.C_ORANGE, False),
    ("active_rentals", "Active Rentals", theme.C_TEAL, False),
    ("overdue_rentals", "Overdue Rentals", theme.C_RED, False),
    ("today_rentals", "Today's New Rentals", theme.C_NAVY, False),
    ("today_returns", "Today's Returns", theme.C_TEAL, False),
    ("today_rental_income", "Today's Rental Income", theme.C_GREEN, True),
    ("today_sales", "Today's Sales", theme.C_GOLD, True),
    ("pending_payments", "Pending Customer Payments", theme.C_RED, True),
    ("total_customers", "Total Customers", theme.C_PURPLE, False),
]


class DashboardPage(W.Page):
    auto_refresh = True

    def __init__(self, main):
        super().__init__(main, "Dashboard", "Live figures from your records")
        self.add_action("New Rental (F2)", lambda: main.open_page("new_rental"))
        self.add_action("Return (F4)", lambda: main.open_page("returns"), "secondary")
        self.add_action("Refresh", self.refresh, "secondary")
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 0, 6, 0)
        lay.setSpacing(12)
        grid = QGridLayout()
        grid.setSpacing(10)
        self.cards = {}
        for i, (key, title, color, _) in enumerate(CARDS):
            card = W.StatCard(title, color)
            self.cards[key] = card
            grid.addWidget(card, i // 5, i % 5)
        lay.addLayout(grid)
        self.alerts_box = QVBoxLayout()
        self.alerts_box.setSpacing(5)
        self.alert_labels = []
        lay.addWidget(W.label("Alerts", "section"))
        lay.addLayout(self.alerts_box)
        tables = QHBoxLayout()
        left, right = QVBoxLayout(), QVBoxLayout()
        left.addWidget(W.label("Recent Rentals", "section"))
        self.rentals = W.Table([("Rental ID", "text"), ("Customer", "text"), ("Items", "text"), ("Status", "status"),
                                ("Balance", "money")])
        self.rentals.setMinimumHeight(260)
        self.rentals.activated_row.connect(self.open_rental)
        left.addWidget(self.rentals)
        right.addWidget(W.label("Recent Sales", "section"))
        self.sales = W.Table([("Sale ID", "text"), ("Date", "dt"), ("Customer", "text"), ("Total", "money")])
        self.sales.setMinimumHeight(260)
        right.addWidget(self.sales)
        tables.addLayout(left, 3)
        tables.addLayout(right, 2)
        lay.addLayout(tables)
        lay.addStretch(1)
        scroll.setWidget(body)
        self.outer.addWidget(scroll, 1)

    def refresh(self):
        f = dashboard.figures(self.db)
        for key, _, _, money in CARDS:
            v = f[key]
            self.cards[key].set(plain(v) if money else f"{v:,}")
        alerts = dashboard.alerts(self.db)
        items = [("alertInfo", "No alerts. Everything is in order.")] if not alerts else [
            ({"danger": "alertDanger", "warning": "alertWarning"}.get(a["level"], "alertInfo"),
             f"{a['kind']}:  {a['text']}") for a in alerts[:12]]
        if len(alerts) > 12:
            items.append(("subtitle", f"... and {len(alerts) - 12} more (see Reports)"))
        while len(self.alert_labels) < len(items):
            lab = QLabel()
            lab.setWordWrap(True)
            self.alerts_box.addWidget(lab)
            self.alert_labels.append(lab)
        for i, lab in enumerate(self.alert_labels):
            if i < len(items):
                name, text = items[i]
                lab.setObjectName(name)
                lab.setText(text)
                lab.style().unpolish(lab)
                lab.style().polish(lab)
                lab.show()
            else:
                lab.hide()
        rs = dashboard.recent_rentals(self.db)
        self.rentals.fill([[r["rental_no"], r["customer"], r["items"], r["display_status"], r["balance"]] for r in rs],
                          [r["id"] for r in rs])
        ss = dashboard.recent_sales(self.db)
        self.sales.fill([[s["sale_no"], s["sold_at"], s["customer"] or "Walk-in", s["total"]] for s in ss],
                        [s["id"] for s in ss])

    def open_rental(self, rid):
        if rid:
            from .pages_rentals import RentalDetailsDialog
            RentalDetailsDialog(self, self.db, rid).exec()
            self.refresh()
