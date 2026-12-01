import io
from datetime import date
import pandas as pd
from flask import Blueprint, render_template, request, redirect, url_for, flash, send_file
from flask_login import current_user
from ..extensions import db
from ..models import Payroll, PayrollItem, AuditLog, Employee
from ..services import payroll_service as ps, audit, pdf_service
from ..utils import hr_required, parse_decimal

bp = Blueprint("payroll", __name__, url_prefix="/payroll")


@bp.route("/")
@hr_required
def index():
    today = date.today()
    runs = Payroll.query.order_by(Payroll.year.desc(), Payroll.month.desc()).all()
    employees = Employee.query.filter(Employee.status.in_(("active", "probation"))).order_by(Employee.employee_code).all()
    years = list(range(today.year - 2, today.year + 1))

    emp_id = request.args.get("employee_id", type=int)
    sel_month = request.args.get("month", default=today.month, type=int)
    sel_year = request.args.get("year", default=today.year, type=int)

    selected_emp = None
    selected_salary = None
    existing_item = None

    if emp_id:
        selected_emp = db.session.get(Employee, emp_id)
        if selected_emp:
            existing_item = (PayrollItem.query.join(PayrollItem.payroll)
                             .filter(PayrollItem.employee_id == selected_emp.id,
                                     Payroll.year == sel_year,
                                     Payroll.month == sel_month).first())
            if existing_item:
                selected_salary = {
                    "gross_salary": existing_item.gross_salary,
                    "total_deductions": existing_item.total_deductions,
                    "net_salary": existing_item.net_salary,
                    "basic": existing_item.basic,
                    "hra": existing_item.hra,
                    "allowances": existing_item.allowances,
                    "overtime_pay": existing_item.overtime_pay,
                    "incentives": existing_item.incentives,
                    "bonuses": existing_item.bonuses,
                    "pf": existing_item.pf,
                    "professional_tax": existing_item.professional_tax,
                    "other_deductions": existing_item.other_deductions,
                    "unpaid_leave_deduction": existing_item.unpaid_leave_deduction,
                    "present_days": existing_item.present_days,
                    "half_days": existing_item.half_days,
                    "absent_days": existing_item.absent_days,
                    "paid_leave_days": existing_item.paid_leave_days,
                    "unpaid_days": existing_item.unpaid_days,
                    "payroll_days": existing_item.payroll_days,
                    "is_saved": True,
                    "item_id": existing_item.id
                }
            else:
                calc, _ = ps.calculate_item(selected_emp, sel_year, sel_month)
                calc["is_saved"] = False
                selected_salary = calc

    return render_template("payroll/index.html", runs=runs, today=today, years=years,
                           employees=employees, selected_emp=selected_emp,
                           selected_month=sel_month, selected_year=sel_year,
                           selected_salary=selected_salary, existing_item=existing_item)


@bp.route("/generate", methods=["POST"])
@hr_required
def generate():
    try:
        y, m = int(request.form["year"]), int(request.form["month"])
        assert 1 <= m <= 12
    except (KeyError, ValueError, AssertionError):
        flash("Choose a valid month and year.", "danger")
        return redirect(url_for("payroll.index"))
    p, err = ps.generate(y, m, current_user)
    if err:
        flash(err, "danger")
        return redirect(url_for("payroll.index"))
    flash("Payroll preview generated. Review it, then approve to lock it.", "success")
    return redirect(url_for("payroll.detail", pid=p.id))


@bp.route("/<int:pid>")
@hr_required
def detail(pid):
    p = db.get_or_404(Payroll, pid)
    return render_template("payroll/detail.html", p=p, missing=ps.unresolved_missing_punches(p) if not p.locked else 0)


@bp.route("/<int:pid>/approve", methods=["POST"])
@hr_required
def approve(pid):
    p = db.get_or_404(Payroll, pid)
    ok, msg = ps.approve(p, current_user)
    if ok:
        db.session.commit()
        flash(f"{p.period_label} payroll approved and locked. Employees can now see their payslips.", "success")
    else:
        db.session.rollback()
        flash(msg, "danger")
    return redirect(url_for("payroll.detail", pid=pid))


@bp.route("/item/<int:iid>/adjust", methods=["POST"])
@hr_required
def adjust(iid):
    item = db.get_or_404(PayrollItem, iid)
    ok, msg = ps.adjust_item(item, parse_decimal(request.form.get("incentives")), parse_decimal(request.form.get("bonuses")),
                             parse_decimal(request.form.get("extra_other")), current_user)
    if ok:
        db.session.commit()
        flash(f"Adjustments saved for {item.employee.full_name}.", "success")
    else:
        flash(msg, "danger")
    return redirect(url_for("payroll.detail", pid=item.payroll_id))


@bp.route("/item/<int:iid>/reset", methods=["POST"])
@hr_required
def reset_item(iid):
    item = db.get_or_404(PayrollItem, iid)
    if item.payroll.locked:
        flash("Payroll is locked.", "danger")
        return redirect(url_for("payroll.detail", pid=item.payroll_id))
    ok, msg = ps.adjust_item(item, 0, 0, 0, current_user)
    if ok:
        db.session.commit()
        flash(f"Reset {item.employee.full_name}'s salary to system calculated.", "success")
    else:
        flash(msg, "danger")
    return redirect(url_for("payroll.detail", pid=item.payroll_id))


@bp.route("/item/<int:iid>/payslip.pdf")
@hr_required
def payslip(iid):
    item = db.get_or_404(PayrollItem, iid)
    audit.log("download_payslip", "payroll_item", iid, item.employee.employee_code)
    db.session.commit()
    return send_file(pdf_service.payslip_pdf(item), mimetype="application/pdf",
                     download_name=f"payslip_{item.employee.employee_code}_{item.payroll.year}-{item.payroll.month:02d}.pdf")


@bp.route("/<int:pid>/export.xlsx")
@hr_required
def export(pid):
    p = db.get_or_404(Payroll, pid)
    cols = ["Employee ID", "Name", "Department", "Payroll days", "Present", "Half days", "Absent", "Paid leave", "Unpaid leave",
            "Days deducted", "OT hours", "Basic", "HRA", "Allowances", "Overtime", "Incentives", "Bonuses", "Gross", "PF",
            "Prof. tax", "Other deductions", "Unpaid deduction", "Total deductions", "Net salary", "Warnings"]
    rows = [[i.employee.employee_code, i.employee.full_name, i.employee.department.name if i.employee.department else "",
             i.payroll_days, *[float(x) for x in (i.present_days, i.half_days, i.absent_days, i.paid_leave_days, i.unpaid_leave_days,
                                                  i.unpaid_days, i.overtime_hours, i.basic, i.hra, i.allowances, i.overtime_pay,
                                                  i.incentives, i.bonuses, i.gross_salary, i.pf, i.professional_tax,
                                                  i.other_deductions, i.unpaid_leave_deduction, i.total_deductions, i.net_salary)],
             i.warnings or ""] for i in p.items]
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        pd.DataFrame(rows, columns=cols).to_excel(w, index=False, sheet_name=p.period_label[:30])
        ws = w.sheets[p.period_label[:30]]
        for idx, col in enumerate(cols, 1):
            ws.column_dimensions[ws.cell(1, idx).column_letter].width = max(12, len(col) + 2)
        ws.freeze_panes = "C2"
    buf.seek(0)
    audit.log("export", "payroll", p.id, p.period_label)
    db.session.commit()
    return send_file(buf, as_attachment=True, download_name=f"payroll_{p.year}-{p.month:02d}.xlsx")
