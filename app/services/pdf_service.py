"""PDF output with ReportLab: payslips and generic table reports."""
import io
from datetime import datetime
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from . import settings as cfg

NAVY, BLUE, GREY = colors.HexColor("#0f1b3d"), colors.HexColor("#2563eb"), colors.HexColor("#64748b")


def _fmt(v):
    return f"{cfg.get('currency_code')} {float(v or 0):,.2f}"


def payslip_pdf(item):
    p, e = item.payroll, item.employee
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
                            title=f"Payslip {e.employee_code} {p.period_label}")
    ss = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=ss["Title"], fontSize=17, textColor=NAVY, alignment=0, spaceAfter=2)
    small = ParagraphStyle("s", parent=ss["Normal"], fontSize=8.5, textColor=GREY)
    body = ParagraphStyle("b", parent=ss["Normal"], fontSize=9.5)
    el = [Paragraph(cfg.get("company_name"), h1), Paragraph(cfg.get("company_address") or "", small),
          Spacer(1, 4 * mm), Paragraph(f"<b>Payslip - {p.period_label}</b>", ParagraphStyle("t", parent=body, fontSize=12, textColor=BLUE)),
          Spacer(1, 3 * mm)]
    info = [["Employee", e.full_name, "Employee ID", e.employee_code],
            ["Department", e.department.name if e.department else "-", "Designation", e.designation or "-"],
            ["Joining date", e.joining_date.strftime("%d %b %Y"), "Payroll days", str(item.payroll_days)]]
    t = Table(info, colWidths=[28 * mm, 58 * mm, 28 * mm, 58 * mm])
    t.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 9), ("TEXTCOLOR", (0, 0), (0, -1), GREY), ("TEXTCOLOR", (2, 0), (2, -1), GREY),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 4), ("LINEBELOW", (0, -1), (-1, -1), 0.6, colors.HexColor("#e2e8f0"))]))
    el += [t, Spacer(1, 4 * mm)]
    att = [["Present", "Half days", "Absent", "Paid leave", "Unpaid leave", "Days deducted", "Overtime (h)"],
           [f"{item.present_days:g}", f"{item.half_days:g}", f"{item.absent_days:g}", f"{item.paid_leave_days:g}",
            f"{item.unpaid_leave_days:g}", f"{item.unpaid_days:g}", f"{item.overtime_hours:g}"]]
    at = Table(att)
    at.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 8.5), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f1f5f9")),
                            ("ALIGN", (0, 0), (-1, -1), "CENTER"), ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#e2e8f0"))]))
    el += [at, Spacer(1, 5 * mm)]
    earn = [("Basic salary", item.basic), ("HRA", item.hra), ("Allowances", item.allowances), ("Overtime", item.overtime_pay),
            ("Incentives", item.incentives), ("Bonuses", item.bonuses)]
    ded = [("Provident fund", item.pf), ("Professional tax", item.professional_tax), ("Other deductions", item.other_deductions),
           ("Unpaid leave / absence", item.unpaid_leave_deduction)]
    n = max(len(earn), len(ded))
    rows = [["Earnings", "Amount", "Deductions", "Amount"]]
    for i in range(n):
        a = earn[i] if i < len(earn) else ("", None)
        b = ded[i] if i < len(ded) else ("", None)
        rows.append([a[0], _fmt(a[1]) if a[1] is not None else "", b[0], _fmt(b[1]) if b[1] is not None else ""])
    rows.append(["Gross salary", _fmt(item.gross_salary), "Total deductions", _fmt(item.total_deductions)])
    tt = Table(rows, colWidths=[46 * mm, 38 * mm, 46 * mm, 38 * mm])
    tt.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 9), ("BACKGROUND", (0, 0), (-1, 0), NAVY), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                            ("ALIGN", (1, 0), (1, -1), "RIGHT"), ("ALIGN", (3, 0), (3, -1), "RIGHT"),
                            ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"), ("LINEABOVE", (0, -1), (-1, -1), 0.8, NAVY),
                            ("ROWBACKGROUNDS", (0, 1), (-1, -2), [colors.white, colors.HexColor("#f8fafc")]),
                            ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    el += [tt, Spacer(1, 5 * mm)]
    net = Table([["Net salary", _fmt(item.net_salary)]], colWidths=[84 * mm, 84 * mm])
    net.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#eff6ff")), ("FONTSIZE", (0, 0), (-1, -1), 12),
                             ("FONTNAME", (0, 0), (-1, -1), "Helvetica-Bold"), ("TEXTCOLOR", (0, 0), (-1, -1), NAVY),
                             ("ALIGN", (1, 0), (1, 0), "RIGHT"), ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 8)]))
    el += [net, Spacer(1, 8 * mm),
           Paragraph("This is a computer-generated payslip." + ("" if p.locked else " <b>DRAFT - not yet approved.</b>"), small),
           Paragraph(f"Generated {datetime.now():%d %b %Y %H:%M}", small)]
    doc.build(el)
    buf.seek(0)
    return buf


def table_pdf(title, subtitle, columns, rows):
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm,
                            bottomMargin=12 * mm, title=title)
    ss = getSampleStyleSheet()
    cell = ParagraphStyle("c", parent=ss["Normal"], fontSize=7.5, leading=9)
    el = [Paragraph(f"<b>{cfg.get('company_name')}</b>", ss["Heading3"]), Paragraph(f"{title} - {subtitle}", ss["Heading2"]),
          Spacer(1, 3 * mm)]
    data = [columns] + [[Paragraph(str(c if c is not None else ""), cell) for c in r] for r in rows]
    t = Table(data, repeatRows=1)
    t.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, 0), 7.5), ("BACKGROUND", (0, 0), (-1, 0), NAVY), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                           ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
                           ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#e2e8f0")), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    el += [t, Spacer(1, 4 * mm), Paragraph(f"{len(rows)} row(s) - generated {datetime.now():%d %b %Y %H:%M}", ss["Normal"])]
    doc.build(el)
    buf.seek(0)
    return buf
