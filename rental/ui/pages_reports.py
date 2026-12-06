"""Reports: choose a report and dates, view it, print or export to PDF / Excel."""
from datetime import date

from PySide6.QtWidgets import QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QVBoxLayout

from ..services import reports
from ..services.common import can
from . import printing
from . import widgets as W

FINANCIAL = {"sales", "payments", "outstanding", "expenses", "profit_loss", "cash_flow", "deposits"}


class ReportsPage(W.Page):
    def __init__(self, main):
        super().__init__(main, "Reports", "Choose a report on the left")
        self.add_action("Print", lambda: self.export("print"), "secondary")
        self.add_action("Export PDF", lambda: self.export("pdf"), "secondary")
        self.add_action("Export Excel", lambda: self.export("xlsx"), "secondary")
        body = QHBoxLayout()
        self.list = QListWidget()
        self.list.setFixedWidth(260)
        for key, (title, _, _) in reports.REPORTS.items():
            if key in FINANCIAL and not can(self.db, "reports") and key != "outstanding":
                continue
            it = QListWidgetItem(title)
            it.setData(256, key)
            self.list.addItem(it)
        body.addWidget(self.list)
        right = QVBoxLayout()
        self.d1, self.d2 = W.date_edit(date.today().replace(day=1)), W.date_edit()
        self.l1, self.l2 = QLabel("From"), QLabel("To")
        right.addLayout(W.hbox(self.l1, self.d1, self.l2, self.d2, W.button("Show", self.run), None))
        self.head = W.label("", "section")
        self.period = W.label("", "subtitle")
        right.addWidget(self.head)
        right.addWidget(self.period)
        self.table = W.Table([("", "text")])
        right.addWidget(self.table, 1)
        self.notes = W.label("", "subtitle", wrap=True)
        right.addWidget(self.notes)
        body.addLayout(right, 1)
        self.outer.addLayout(body, 1)
        self.report = None
        self.list.setCurrentRow(0)
        self.list.currentRowChanged.connect(lambda _: self.run())

    def key(self):
        it = self.list.currentItem()
        return it.data(256) if it else None

    @W.safe
    def run(self):
        key = self.key()
        if not key:
            return
        _, dates, _ = reports.REPORTS[key]
        self.d2.setVisible(dates == "range")
        self.l2.setVisible(dates == "range")
        self.d1.setVisible(dates != "none")
        self.l1.setVisible(dates != "none")
        self.l1.setText("From" if dates == "range" else "Date")
        self.report = r = reports.run(self.db, key, W.d_value(self.d1), W.d_value(self.d2))
        self.head.setText(r.title)
        self.period.setText(r.period)
        self.table.columns = r.columns
        self.table.setColumnCount(len(r.columns))
        self.table.setHorizontalHeaderLabels([c[0] for c in r.columns])
        rows = list(r.rows) + ([r.totals] if r.totals else [])
        colors = [None] * len(r.rows) + ([("#14213D", "#E8EDF4")] if r.totals else [])
        self.table.fill(rows, None, colors)
        self.table.setSortingEnabled(False)
        self.notes.setText(r.notes)

    def refresh(self):
        if self.report is None:
            self.run()

    @W.safe
    def export(self, fmt):
        if not self.report:
            self.run()
        if self.report:
            printing.export_report(self, self.db, self.report, fmt)
