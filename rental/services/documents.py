"""Printable documents as PDF (A4 or thermal roll): rental agreement, rental receipt, return receipt, sale invoice,
payment receipt and customer statement. Company name, logo and ID come from the registration."""
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle)

from ..config import DEVELOPED_BY, DEVELOPER_PHONE
from ..money import plain
from . import auth, payments, rentals, sales, settings
from .common import show_dt

NAVY = colors.HexColor("#14213D")
BLUE = colors.HexColor("#1F5FD6")
RED = colors.HexColor("#D32F3A")
LIGHT = colors.HexColor("#EEF2F8")
LINE = colors.HexColor("#C5CFDD")


class Doc:
    """Page set-up for A4 or a thermal roll (58 / 80 mm wide)."""

    def __init__(self, db, size="A4"):
        self.db = db
        self.thermal = size != "A4"
        if self.thermal:
            self.width_mm = settings.get_int(db, "thermal_width_mm") or 80
            self.margin = 3 * mm
            self.page_w = self.width_mm * mm
        else:
            self.margin = 14 * mm
            self.page_w = A4[0]
        self.w = self.page_w - 2 * self.margin
        base = 7.5 if self.thermal else 9.5
        self.s = {
            "n": ParagraphStyle("n", fontName="Helvetica", fontSize=base, leading=base * 1.3),
            "b": ParagraphStyle("b", fontName="Helvetica-Bold", fontSize=base, leading=base * 1.3),
            "small": ParagraphStyle("s", fontName="Helvetica", fontSize=base - 1.5, leading=(base - 1.5) * 1.3,
                                    textColor=colors.HexColor("#555555")),
            "c": ParagraphStyle("c", fontName="Helvetica", fontSize=base, leading=base * 1.3, alignment=TA_CENTER),
            "cb": ParagraphStyle("cb", fontName="Helvetica-Bold", fontSize=base + 1, leading=(base + 1) * 1.3,
                                 alignment=TA_CENTER),
            "r": ParagraphStyle("r", fontName="Helvetica", fontSize=base, leading=base * 1.3, alignment=TA_RIGHT),
            "rb": ParagraphStyle("rb", fontName="Helvetica-Bold", fontSize=base, leading=base * 1.3, alignment=TA_RIGHT),
            "h": ParagraphStyle("h", fontName="Helvetica-Bold", fontSize=base + 2.5, leading=(base + 2.5) * 1.25,
                                textColor=NAVY, spaceBefore=6, spaceAfter=3),
            "title": ParagraphStyle("t", fontName="Helvetica-Bold", fontSize=base + 8 if not self.thermal else base + 4,
                                    leading=(base + 8) * 1.2, textColor=NAVY),
        }
        self.cur = settings.currency(db)

    def p(self, text, style="n"):
        return Paragraph(str(text if text is not None else "").replace("\n", "<br/>"), self.s[style])

    # ---------------- blocks ----------------
    def header(self, title, number="", when=""):
        c = auth.company(self.db)
        logo = auth.logo_file(self.db)
        lines = [self.p(c["name"], "title")]
        lines.append(self.p(c["address"], "n" if not self.thermal else "c"))
        contact = f"Mobile: {c['mobile']}" + (f"   Email: {c['email']}" if c["email"] else "")
        lines.append(self.p(contact, "n" if not self.thermal else "c"))
        lines.append(self.p(f"Company ID: {c['company_uid']}", "small"))
        out = []
        if self.thermal:
            if logo:
                out.append(self._logo(logo, 18 * mm))
            lines[0] = self.p(c["name"], "cb")
            out += lines
            out.append(Spacer(1, 2 * mm))
            out.append(self.p(title, "cb"))
            if number:
                out.append(self.p(f"{number}    {show_dt(when)}", "c"))
            out.append(self._rule())
            return out
        right = [self.p(title, "h"), self.p(f"<b>No:</b> {number}", "r") if number else Spacer(1, 1),
                 self.p(f"<b>Date:</b> {show_dt(when)}", "r") if when else Spacer(1, 1)]
        right[0].style = ParagraphStyle("hr", parent=self.s["h"], alignment=TA_RIGHT)
        left_w = self.w * 0.62
        if logo:
            img = self._logo(logo, 20 * mm, max_w=40 * mm)
            lw = getattr(img, "drawWidth", 20 * mm) + 4 * mm
            inner = Table([[img, lines]], colWidths=[lw, left_w - lw])
            inner.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
            left = inner
        else:
            left = lines
        t = Table([[left, right]], colWidths=[left_w, self.w - left_w])
        t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                               ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                               ("LINEBELOW", (0, 0), (-1, 0), 1.5, BLUE), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
        return [t, Spacer(1, 4 * mm)]

    def _logo(self, path, size, max_w=None):
        try:
            img = Image(str(path))
            ratio = img.imageWidth / float(img.imageHeight or 1)
            img.drawHeight = size
            img.drawWidth = size * ratio
            max_w = max_w or size * 2.5
            if img.drawWidth > max_w:
                img.drawWidth, img.drawHeight = max_w, max_w / ratio
            return img
        except Exception:
            return Spacer(1, 1)

    def _rule(self):
        t = Table([[""]], colWidths=[self.w], rowHeights=[2])
        t.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.6, colors.black)]))
        return t

    def info_grid(self, pairs, cols=2):
        """[(label, value)] shown as label: value in a grid."""
        if self.thermal:
            cols = 1
        rows, row = [], []
        for label, value in pairs:
            row += [self.p(f"<b>{label}</b>"), self.p(value)]
            if len(row) == cols * 2:
                rows.append(row)
                row = []
        if row:
            rows.append(row + [""] * (cols * 2 - len(row)))
        lw = (self.w / cols) * (0.38 if cols > 1 else 0.36)
        widths = []
        for _ in range(cols):
            widths += [lw, self.w / cols - lw]
        t = Table(rows, colWidths=widths)
        t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 2),
                               ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]))
        return t

    def table(self, head, rows, widths=None, money_cols=(), total_row=None):
        """Grid table. widths are fractions of the page width."""
        data = [[self.p(h, "b") for h in head]]
        for r in rows:
            data.append([self.p(v, "r" if i in money_cols else "n") for i, v in enumerate(r)])
        if total_row:
            data.append([self.p(v, "rb" if i in money_cols else "b") for i, v in enumerate(total_row)])
        widths = [self.w * f for f in (widths or [1 / len(head)] * len(head))]
        t = Table(data, colWidths=widths, repeatRows=1)
        st = [("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 2),
              ("RIGHTPADDING", (0, 0), (-1, -1), 2)]
        if self.thermal:
            st += [("LINEBELOW", (0, 0), (-1, 0), 0.5, colors.black), ("TOPPADDING", (0, 0), (-1, -1), 1),
                   ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]
            if total_row:
                st.append(("LINEABOVE", (0, -1), (-1, -1), 0.5, colors.black))
        else:
            st += [("BACKGROUND", (0, 0), (-1, 0), LIGHT), ("GRID", (0, 0), (-1, -1), 0.4, LINE)]
            if total_row:
                st.append(("BACKGROUND", (0, -1), (-1, -1), LIGHT))
        t.setStyle(TableStyle(st))
        return t

    def amounts(self, pairs, bold_last=True):
        """Right-aligned money summary [(label, paisa or text)]."""
        rows = []
        for i, (label, value) in enumerate(pairs):
            bold = bold_last and i == len(pairs) - 1
            v = value if isinstance(value, str) else f"{self.cur} {plain(value)}"
            rows.append([self.p(label, "rb" if bold else "r"), self.p(v, "rb" if bold else "r")])
        vw = self.w * (0.40 if self.thermal else 0.25)
        t = Table(rows, colWidths=[self.w - vw, vw])
        st = [("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]
        if bold_last:
            st.append(("LINEABOVE", (0, -1), (-1, -1), 0.8, colors.black))
        t.setStyle(TableStyle(st))
        return t

    def footer_note(self):
        foot = settings.get(self.db, "invoice_footer")
        out = [Spacer(1, 3 * mm)]
        if foot:
            out.append(self.p(foot, "c"))
        out.append(self.p(f"{DEVELOPED_BY} - {DEVELOPER_PHONE}", "small" if not self.thermal else "c"))
        return out

    def build(self, path, story):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        if self.thermal:
            height = self.margin * 2 + 10 * mm
            for f in story:
                height += f.wrap(self.w, 10000)[1] + getattr(f, "spaceBefore", 0) + getattr(f, "spaceAfter", 0)
            size = (self.page_w, height)
            doc = SimpleDocTemplate(str(path), pagesize=size, leftMargin=self.margin, rightMargin=self.margin,
                                    topMargin=self.margin, bottomMargin=self.margin)
            doc.build(story)
        else:
            def on_page(canvas, d):
                canvas.saveState()
                canvas.setFont("Helvetica", 7.5)
                canvas.setFillColor(colors.HexColor("#666666"))
                canvas.drawString(self.margin, 9 * mm, DEVELOPED_BY)
                canvas.drawRightString(A4[0] - self.margin, 9 * mm, f"Page {d.page}")
                canvas.restoreState()
            doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=self.margin, rightMargin=self.margin,
                                    topMargin=self.margin, bottomMargin=16 * mm)
            doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
        return path


def _dur(line):
    if line["unit_minutes"] == 0:
        return f"{line['rate_type_name']}"
    v = f"{line['duration_value']:g}"
    x = f" + {line['extra_hours']:g} h" if line["extra_hours"] else ""
    return f"{line['rate_type_name']} x {v}{x}"


def _customer_pairs(r):
    return [("Customer", r["customer"]), ("Father Name", r["father_name"] or "-"), ("CNIC", r["cnic"]),
            ("Mobile", r["mobile"]), ("Address", r["address"]), ("Customer ID", r["customer_code"])]


# ---------------- rental agreement (A4) ----------------
def rental_agreement(db, rental_id, path):
    d = Doc(db, "A4")
    s = rentals.summary(db, rental_id)
    r = s["rental"]
    story = d.header("RENTAL AGREEMENT", r["rental_no"], r["issued_at"])
    story += [d.p("Customer Details", "h"), d.info_grid(_customer_pairs(r)),
              d.p("Rental Details", "h"),
              d.info_grid([("Rental ID", r["rental_no"]), ("Status", s["status"]),
                           ("Issue Date & Time", show_dt(r["issued_at"])),
                           ("Expected Return", show_dt(s["expected_return"]))]),
              d.p("Rented Items", "h")]
    rows = [[ln["item_code"], ln["item_name"], ln["qty"], _dur(ln), plain(ln["rate"]), show_dt(ln["start_at"]),
             show_dt(ln["expected_return_at"]), plain(ln["line_total"])] for ln in s["lines"]]
    story.append(d.table(["Code", "Item", "Qty", "Duration", "Rate", "Start", "Expected Return", "Total"], rows,
                         [0.09, 0.2, 0.05, 0.15, 0.1, 0.14, 0.14, 0.13], money_cols=(4, 7)))
    story.append(Spacer(1, 3 * mm))
    ch = s["charges"]
    pairs = [("Rental Charges", ch["rental"])]
    for k in ("extension", "additional", "late", "damage", "missing", "repair", "other"):
        if ch[k]:
            pairs.append((rentals.CHARGE_LABELS[k], ch[k]))
    if ch["discount"]:
        pairs.append(("Discount", ch["discount"]))
    pairs += [("Total Charges", s["total"]), ("Advance Payment", s["advance"]),
              ("Other Payments", s["paid"] - s["advance"]), ("Security Deposit (refundable)", s["deposit"]["held"]),
              ("Outstanding Amount", s["balance"])]
    story.append(d.amounts(pairs))
    story += [d.p("Terms and Conditions", "h"), d.p(settings.get(db, "terms"), "small")]
    sig = Table([[d.p("_______________________________"), d.p("_______________________________")],
                 [d.p(f"<b>Customer Signature</b><br/>{r['customer']}"),
                  d.p(f"<b>Authorized Person Signature</b><br/>{auth.company(db)['name']}")]],
                colWidths=[d.w / 2, d.w / 2])
    sig.setStyle(TableStyle([("TOPPADDING", (0, 0), (-1, 0), 18 * mm)]))
    story.append(KeepTogether([sig]))
    return d.build(path, story)


# ---------------- rental receipt (A4 or thermal) ----------------
def rental_receipt(db, rental_id, path, size="A4"):
    d = Doc(db, size)
    s = rentals.summary(db, rental_id)
    r = s["rental"]
    story = d.header("RENTAL RECEIPT", r["rental_no"], r["issued_at"])
    story.append(d.info_grid([("Customer", r["customer"]), ("CNIC", r["cnic"]), ("Mobile", r["mobile"]),
                              ("Return by", show_dt(s["expected_return"]))]))
    story.append(Spacer(1, 2 * mm))
    if d.thermal:
        rows = [[f"{ln['item_name']}\n{_dur(ln)} @ {plain(ln['rate'])}", ln["qty"], plain(ln["line_total"])]
                for ln in s["lines"]]
        story.append(d.table(["Item", "Qty", "Total"], rows, [0.58, 0.12, 0.30], money_cols=(2,)))
    else:
        rows = [[ln["item_code"], ln["item_name"], ln["qty"], _dur(ln), plain(ln["rate"]),
                 show_dt(ln["expected_return_at"]), plain(ln["line_total"])] for ln in s["lines"]]
        story.append(d.table(["Code", "Item", "Qty", "Duration", "Rate", "Return By", "Total"], rows,
                             [0.1, 0.26, 0.06, 0.18, 0.11, 0.16, 0.13], money_cols=(4, 6)))
    story.append(Spacer(1, 2 * mm))
    ch = s["charges"]
    pairs = [("Rental Charges", ch["rental"])]
    if ch["additional"]:
        pairs.append(("Additional Charges", ch["additional"]))
    if ch["discount"]:
        pairs.append(("Discount", ch["discount"]))
    pairs += [("Total", s["total"]), ("Advance Received", s["paid"]),
              ("Security Deposit", s["deposit"]["held"]), ("Remaining", s["balance"])]
    story.append(d.amounts(pairs))
    story += d.footer_note()
    return d.build(path, story)


# ---------------- return receipt ----------------
def return_receipt(db, return_id, path, size="A4"):
    d = Doc(db, size)
    info = rentals.return_details(db, return_id)
    ret, s = info["return"], info["summary"]
    r = s["rental"]
    story = d.header("RETURN RECEIPT", ret["return_no"], ret["returned_at"])
    story.append(d.info_grid([("Rental ID", r["rental_no"]), ("Customer", r["customer"]), ("CNIC", r["cnic"]),
                              ("Mobile", r["mobile"]), ("Issued", show_dt(r["issued_at"])),
                              ("Returned", show_dt(ret["returned_at"])), ("Rental Status", s["status"])]))
    story.append(Spacer(1, 2 * mm))
    rows = [[x["item_name"], x["qty"], x["condition"],
             f"{x['late_minutes'] // 60}h {x['late_minutes'] % 60}m" if x["late_minutes"] else "On time"]
            for x in info["items"]]
    story.append(d.table(["Item", "Qty", "Condition", "Late"], rows, [0.42, 0.1, 0.24, 0.24]))
    out = [ln for ln in s["lines"] if ln["outstanding"] > 0]
    if out:
        story.append(Spacer(1, 1 * mm))
        story.append(d.p("Still with customer: " + ", ".join(f"{ln['item_name']} x{ln['outstanding']}" for ln in out),
                         "b"))
    story.append(Spacer(1, 2 * mm))
    ch = s["charges"]
    pairs = [("Original Rental Charges", ch["rental"] + ch["additional"]), ("Additional Rental (extensions)", ch["extension"]),
             ("Late Charges", ch["late"]), ("Damage Charges", ch["damage"] + ch["repair"]),
             ("Missing Items", ch["missing"]), ("Other Charges", ch["other"]), ("Discount", ch["discount"] + ch["cancellation"]),
             ("Total Payable", s["total"]), ("Advance Received", s["advance"]),
             ("Other Payments", s["paid"] - s["advance"]),
             ("Security Deposit Collected", s["deposit"]["collected"]),
             ("Deposit Applied / Refunded", f"{d.cur} {plain(s['deposit']['applied'])} / {plain(s['deposit']['refunded'])}"),
             ("Deposit Still Held", s["deposit"]["held"]), ("Remaining Balance", s["balance"])]
    keep = {"Original Rental Charges", "Total Payable", "Advance Received", "Remaining Balance"}
    pairs = [x for x in pairs if x[0] in keep or (x[1] if isinstance(x[1], int) else not x[1].endswith(" 0.00 / 0.00"))]
    story.append(d.amounts(pairs))
    if s["payments"]:
        story.append(d.p("Payment History", "h"))
        rows = [[p["payment_no"], show_dt(p["paid_at"]), p["method"], p["payment_type"], plain(p["amount"])]
                for p in s["payments"]]
        if d.thermal:
            rows = [[f"{x[1]}\n{x[2]}", x[4]] for x in rows]
            story.append(d.table(["Date / Method", "Amount"], rows, [0.65, 0.35], money_cols=(1,)))
        else:
            story.append(d.table(["Payment ID", "Date", "Method", "Type", "Amount"], rows,
                                 [0.16, 0.24, 0.18, 0.24, 0.18], money_cols=(4,)))
    story += d.footer_note()
    return d.build(path, story)


# ---------------- sale invoice ----------------
def sale_invoice(db, sale_id, path, size="A4"):
    d = Doc(db, size)
    info = sales.details(db, sale_id)
    s = info["sale"]
    title = "SALE INVOICE" if s["status"] == "Completed" else "SALE INVOICE (CANCELLED)"
    story = d.header(title, s["sale_no"], s["sold_at"])
    story.append(d.info_grid([("Customer", s["customer"] or "Walk-in Customer"), ("Mobile", s["mobile"] or "-")]))
    story.append(Spacer(1, 2 * mm))
    if d.thermal:
        rows = [[f"{ln['item_name']}\n{ln['qty']} x {plain(ln['unit_price'])}", plain(ln["line_total"])]
                for ln in info["lines"]]
        story.append(d.table(["Item", "Total"], rows, [0.65, 0.35], money_cols=(1,)))
    else:
        rows = [[ln["item_code"], ln["item_name"], ln["qty"], plain(ln["unit_price"]), plain(ln["discount"]),
                 plain(ln["line_total"])] for ln in info["lines"]]
        story.append(d.table(["Code", "Product", "Qty", "Unit Price", "Discount", "Total"], rows,
                             [0.12, 0.38, 0.08, 0.14, 0.13, 0.15], money_cols=(3, 4, 5)))
    pairs = [("Subtotal", s["subtotal"]), ("Discount", -s["discount"]), ("Grand Total", s["total"]),
             ("Amount Paid", info["paid"]), ("Remaining Balance", info["balance"])]
    story += [Spacer(1, 2 * mm), d.amounts(pairs)]
    story += d.footer_note()
    return d.build(path, story)


# ---------------- payment receipt ----------------
def payment_receipt(db, payment_id, path, size="A4"):
    d = Doc(db, size)
    p = db.one("SELECT p.*, c.name AS customer, c.code AS customer_code, c.mobile FROM payments p "
               "LEFT JOIN customers c ON c.id=p.customer_id WHERE p.id=?", (payment_id,))
    title = "REFUND VOUCHER" if p["amount"] < 0 else "PAYMENT RECEIPT"
    story = d.header(title, p["payment_no"], p["paid_at"])
    story.append(d.info_grid([("Customer", p["customer"] or "Walk-in"), ("Customer ID", p["customer_code"] or "-"),
                              ("Method", p["method"]), ("Type", p["payment_type"])]))
    allocs = [a for a in payments.allocations_of(db, payment_id) if a["amount"]]
    if allocs:
        story.append(Spacer(1, 2 * mm))
        story.append(d.table(["For", "Amount"], [[a["number"], plain(a["amount"])] for a in allocs], [0.6, 0.4],
                             money_cols=(1,)))
    pairs = [("Amount", abs(p["amount"]))]
    if p["customer_id"]:
        pairs.append(("Customer Balance Now", payments.customer_balance(db, p["customer_id"])["net_due"]))
    story += [Spacer(1, 2 * mm), d.amounts(pairs, bold_last=False)]
    if p["notes"]:
        story.append(d.p(f"Notes: {p['notes']}", "small"))
    story += d.footer_note()
    return d.build(path, story)


# ---------------- customer statement ----------------
def statement_rows(db, customer_id):
    """Chronological ledger: charges (debit) and payments (credit) with running balance."""
    entries = []
    for c in db.all("SELECT rc.*, r.rental_no FROM rental_charges rc JOIN rentals r ON r.id=rc.rental_id "
                    "WHERE r.customer_id=? ORDER BY rc.charged_at, rc.id", (customer_id,)):
        entries.append((c["charged_at"], c["id"], c["rental_no"], c["description"] or c["kind"], c["amount"], 0))
    for s in db.all("SELECT * FROM sales WHERE customer_id=? ORDER BY sold_at", (customer_id,)):
        entries.append((s["sold_at"], s["id"], s["sale_no"], "Sale", s["total"], 0))
        if s["status"] == "Cancelled":
            entries.append((s["cancelled_at"], s["id"], s["sale_no"], "Sale cancelled", -s["total"], 0))
    for p in db.all("SELECT * FROM payments WHERE customer_id=? ORDER BY paid_at, id", (customer_id,)):
        entries.append((p["paid_at"], p["id"], p["payment_no"], f"{p['payment_type']} ({p['method']})", 0, p["amount"]))
    entries.sort(key=lambda e: (e[0], e[1]))
    bal, out = 0, []
    for at, _, ref, desc, debit, credit in entries:
        bal += debit - credit
        out.append({"at": at, "ref": ref, "description": desc, "debit": debit, "credit": credit, "balance": bal})
    return out


def customer_statement(db, customer_id, path):
    d = Doc(db, "A4")
    c = db.one("SELECT * FROM customers WHERE id=?", (customer_id,))
    from .common import now_text
    story = d.header("ACCOUNT STATEMENT", c["code"], now_text())
    story.append(d.info_grid([("Customer", c["name"]), ("Father Name", c["father_name"] or "-"), ("CNIC", c["cnic"]),
                              ("Mobile", c["mobile"]), ("Address", c["address"])]))
    story.append(Spacer(1, 3 * mm))
    rows = [[show_dt(e["at"]), e["ref"], e["description"], plain(e["debit"]) if e["debit"] else "",
             plain(e["credit"]) if e["credit"] else "", plain(e["balance"])] for e in statement_rows(db, customer_id)]
    story.append(d.table(["Date", "Reference", "Description", "Charges", "Payments", "Balance"], rows,
                         [0.17, 0.13, 0.34, 0.12, 0.12, 0.12], money_cols=(3, 4, 5)))
    b = payments.customer_balance(db, customer_id)
    dep = db.value("SELECT COALESCE(SUM(CASE kind WHEN 'Collected' THEN amount ELSE -amount END),0) FROM deposits "
                   "WHERE customer_id=?", (customer_id,), 0)
    story += [Spacer(1, 3 * mm), d.amounts([("Rental Balance", b["rental_due"]), ("Sales Balance", b["sale_due"]),
                                            ("Customer Credit", b["credit"]),
                                            ("Security Deposit Held (refundable)", dep),
                                            ("Net Amount Due", b["net_due"])])]
    story += d.footer_note()
    return d.build(path, story)
