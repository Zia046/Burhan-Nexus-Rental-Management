"""Export a Report to Excel (.xlsx) or PDF."""
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from ..config import DEVELOPED_BY
from ..money import plain
from . import auth
from .common import show_d, show_dt
from .documents import Doc


def cell_text(value, kind) -> str:
    if value is None or value == "":
        return ""
    if kind == "money":
        return plain(value)
    if kind == "dt":
        return show_dt(value)
    if kind == "d":
        return show_d(value)
    if kind == "num":
        return f"{value:,.1f}" if isinstance(value, float) else str(value)
    return str(value)


def to_excel(db, report, path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = report.title[:31]
    c = auth.company(db)
    ws.append([c["name"]])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append([report.title])
    ws["A2"].font = Font(bold=True, size=12)
    ws.append([report.period])
    ws.append([])
    head = [h for h, _ in report.columns]
    ws.append(head)
    hr = ws.max_row
    for i in range(1, len(head) + 1):
        cell = ws.cell(hr, i)
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="E8EDF4")
    rows = list(report.rows) + ([report.totals] if report.totals else [])
    for r_i, row in enumerate(rows):
        out = []
        for v, (_, kind) in zip(row, report.columns):
            if kind == "money" and isinstance(v, int):
                out.append(v / 100)
            elif kind in ("dt", "d") and v:
                out.append(cell_text(v, kind))
            else:
                out.append(v)
        ws.append(out)
        if report.totals and r_i == len(rows) - 1:
            for i in range(1, len(head) + 1):
                ws.cell(ws.max_row, i).font = Font(bold=True)
    for i, (_, kind) in enumerate(report.columns, start=1):
        letter = get_column_letter(i)
        if kind == "money":
            for cell in ws[letter][hr:]:
                cell.number_format = "#,##0.00"
                cell.alignment = Alignment(horizontal="right")
        width = max([len(str(head[i - 1]))] + [len(cell_text(r[i - 1], kind)) for r in rows] or [10])
        ws.column_dimensions[letter].width = min(60, max(10, width + 2))
    if report.notes:
        ws.append([])
        ws.append([report.notes])
    ws.append([DEVELOPED_BY])
    wb.save(path)
    return path


def to_pdf(db, report, path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wide = len(report.columns) > 6
    size = landscape(A4) if wide else A4
    d = Doc(db, "A4")
    d.page_w = size[0]
    d.w = size[0] - 2 * d.margin
    story = d.header(report.title.upper(), "", "")
    story.append(Paragraph(f"<b>Period:</b> {report.period}", d.s["n"]))
    story.append(Spacer(1, 3 * mm))
    money_cols = tuple(i for i, (_, k) in enumerate(report.columns) if k in ("money", "int", "num"))
    rows = [[cell_text(v, k) for v, (_, k) in zip(r, report.columns)] for r in report.rows]
    total = [cell_text(v, k) for v, (_, k) in zip(report.totals, report.columns)] if report.totals else None
    if not rows:
        story.append(Paragraph("No records for this period.", d.s["n"]))
    else:
        weights = []
        for i, (h, k) in enumerate(report.columns):
            longest = max([len(h)] + [len(r[i]) for r in rows[:200]])
            weights.append(min(max(longest, 6), 40))
        tot = float(sum(weights))
        story.append(d.table([h for h, _ in report.columns], rows, [w / tot for w in weights], money_cols, total))
    if report.notes:
        story += [Spacer(1, 3 * mm), Paragraph(report.notes, d.s["small"])]

    def on_page(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(colors.HexColor("#666666"))
        canvas.drawString(d.margin, 9 * mm, DEVELOPED_BY)
        canvas.drawRightString(size[0] - d.margin, 9 * mm, f"Page {doc.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(str(path), pagesize=size, leftMargin=d.margin, rightMargin=d.margin, topMargin=d.margin,
                            bottomMargin=16 * mm, title=report.title)
    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
    return path


__all__ = ["to_excel", "to_pdf", "cell_text", "TableStyle", "Table"]
