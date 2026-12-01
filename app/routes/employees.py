import io
from datetime import date
from decimal import Decimal
import pandas as pd
from flask import Blueprint, render_template, request, redirect, url_for, flash, send_file, abort
from flask_login import current_user
from sqlalchemy import or_
from ..extensions import db
from ..models import (Employee, Department, Shift, SalaryComponent, User, AttendanceLog, DailyAttendance,
                      PayrollItem, LeaveRequest, AuditLog)
from ..services import audit, biometric_sync, attendance_engine
from ..utils import hr_required, parse_date, parse_decimal, valid_email, save_photo, default_employee_password

bp = Blueprint("employees", __name__, url_prefix="/employees")
STATUSES = [("active", "Active"), ("probation", "Probation"), ("inactive", "Inactive")]


def _form_context(emp=None):
    return dict(emp=emp, departments=Department.query.filter_by(is_active=True).order_by(Department.name).all(),
                shifts=Shift.query.filter_by(is_active=True).all(), statuses=STATUSES,
                managers=Employee.query.filter(Employee.status != "inactive").order_by(Employee.full_name).all(),
                sal=emp.current_salary if emp else None)


@bp.route("/")
@hr_required
def index():
    q, dept, status = request.args.get("q", "").strip(), request.args.get("department_id", type=int), request.args.get("status", "")
    query = Employee.query
    if q:
        like = f"%{q}%"
        query = query.filter(or_(Employee.full_name.ilike(like), Employee.employee_code.ilike(like),
                                 Employee.email.ilike(like), Employee.device_employee_id == q))
    if dept:
        query = query.filter(Employee.department_id == dept)
    if status:
        query = query.filter(Employee.status == status)
    page = query.order_by(Employee.employee_code).paginate(page=request.args.get("page", 1, type=int), per_page=15, error_out=False)
    return render_template("employees/index.html", page=page, q=q, dept=dept, status=status, statuses=STATUSES,
                           departments=Department.query.order_by(Department.name).all())


def _apply_form(emp, f, is_new):
    errors = []
    code, name, email = f.get("employee_code", "").strip(), f.get("full_name", "").strip(), f.get("email", "").strip().lower()
    if not code or not name:
        errors.append("Employee ID and full name are required.")
    if not valid_email(email):
        errors.append("Enter a valid email address.")
    if Employee.query.filter(Employee.employee_code == code, Employee.id != (emp.id or 0)).first():
        errors.append(f"Employee ID {code} is already in use.")
    if Employee.query.filter(Employee.email == email, Employee.id != (emp.id or 0)).first():
        errors.append("That email belongs to another employee.")
    dev = f.get("device_employee_id", "").strip()
    if dev and Employee.query.filter(Employee.device_employee_id == dev, Employee.id != (emp.id or 0)).first():
        errors.append(f"Device employee ID {dev} is already mapped to another employee.")
    jd = parse_date(f.get("joining_date"))
    if not jd:
        errors.append("Enter a valid joining date.")
    dob_raw = (f.get("date_of_birth") or "").strip()
    dob = parse_date(dob_raw)
    if dob_raw and not dob:
        errors.append("Enter a valid date of birth.")
    if is_new and f.get("create_login") == "on" and not dob:
        errors.append("Date of birth is required to generate the default login password.")
    if errors:
        return errors
    emp.employee_code, emp.full_name, emp.email = code, name, email
    emp.phone, emp.designation, emp.address = f.get("phone", "").strip(), f.get("designation", "").strip(), f.get("address", "").strip()
    emp.department_id = int(f["department_id"]) if f.get("department_id") else None
    emp.shift_id = int(f["shift_id"]) if f.get("shift_id") else None
    emp.manager_id = int(f["manager_id"]) if f.get("manager_id") and int(f["manager_id"]) != (emp.id or 0) else None
    emp.date_of_birth = dob
    emp.joining_date, emp.device_employee_id = jd, dev or None
    emp.status = f.get("status") if f.get("status") in dict(STATUSES) else "active"
    return []


def _apply_salary(emp, f):
    basic, hra, allow = parse_decimal(f.get("basic")), parse_decimal(f.get("hra")), parse_decimal(f.get("allowances"))
    other, pf = parse_decimal(f.get("other_deductions")), f.get("pf_applicable") == "on"
    eff = parse_date(f.get("effective_from"), date.today())
    cur = emp.current_salary
    same = cur and (cur.basic, cur.hra, cur.allowances, cur.other_deductions, cur.pf_applicable) == (basic, hra, allow, other, pf)
    if same or (not cur and basic == hra == allow == 0):
        return
    before = dict(basic=cur.basic, hra=cur.hra, allowances=cur.allowances, other=cur.other_deductions, pf=cur.pf_applicable) if cur else None
    row = next((s for s in emp.salaries if s.effective_from == eff), None)
    if row is None:
        row = SalaryComponent(employee=emp, effective_from=eff, created_by=current_user.id)
        db.session.add(row)
        if row not in emp.salaries:
            emp.salaries.append(row)
    row.basic, row.hra, row.allowances, row.other_deductions, row.pf_applicable = basic, hra, allow, other, pf
    audit.log("salary_change", "employee", emp.id or emp.employee_code,
              dict(employee=emp.employee_code, effective_from=eff, before=before,
                   after=dict(basic=basic, hra=hra, allowances=allow, other=other, pf=pf)))


@bp.route("/new", methods=["GET", "POST"])
@hr_required
def new():
    emp = Employee(joining_date=date.today())
    if request.method == "POST":
        errors = _apply_form(emp, request.form, True)
        try:
            photo = save_photo(request.files.get("photo"))
            if photo:
                emp.photo = photo
        except ValueError as exc:
            errors.append(str(exc))
        if errors:
            for e in errors:
                flash(e, "danger")
            return render_template("employees/form.html", **_form_context(emp), form=request.form)
        db.session.add(emp)
        db.session.flush()
        _apply_salary(emp, request.form)
        biometric_sync.sync_employee_mappings(emp)
        biometric_sync.resolve_unmapped_logs()
        pw = None
        if request.form.get("create_login") == "on" and not User.query.filter_by(username=emp.employee_code.lower()).first():
            pw = default_employee_password(emp.full_name, emp.date_of_birth)
            u = User(username=emp.employee_code.lower(), full_name=emp.full_name, email=emp.email, role="employee",
                     employee_id=emp.id, must_change_password=True)
            u.set_password(pw)
            db.session.add(u)
        audit.log("create", "employee", emp.id, emp.employee_code)
        db.session.commit()
        if pw:
            flash(f"Login created - username {emp.employee_code.lower()}, default password {pw}. The employee will be prompted to change it on first login.", "info")
        flash(f"{emp.full_name} was added.", "success")
        return redirect(url_for("employees.view", emp_id=emp.id))
    return render_template("employees/form.html", **_form_context(emp), form={})


@bp.route("/<int:emp_id>/edit", methods=["GET", "POST"])
@hr_required
def edit(emp_id):
    emp = db.get_or_404(Employee, emp_id)
    if request.method == "POST":
        old_dev, old_dob, old_name = emp.device_employee_id, emp.date_of_birth, emp.full_name
        errors = _apply_form(emp, request.form, False)
        try:
            photo = save_photo(request.files.get("photo"))
            if photo:
                emp.photo = photo
        except ValueError as exc:
            errors.append(str(exc))
        if errors:
            db.session.rollback()
            for e in errors:
                flash(e, "danger")
            return render_template("employees/form.html", **_form_context(emp), form=request.form)
        _apply_salary(emp, request.form)
        biometric_sync.sync_employee_mappings(emp)
        if emp.device_employee_id != old_dev and biometric_sync.resolve_unmapped_logs():
            flash("Earlier unmapped punches for this device ID were linked to the employee. Recalculate attendance to include them.", "info")
        u = User.query.filter_by(employee_id=emp.id).first()
        if u and u.must_change_password and emp.date_of_birth and (emp.date_of_birth != old_dob or emp.full_name != old_name):
            pw = default_employee_password(emp.full_name, emp.date_of_birth)
            u.set_password(pw)
            u.failed_logins, u.locked_until = 0, None
            flash(f"Default password updated for {u.username}: {pw}.", "info")
        audit.log("update", "employee", emp.id, emp.employee_code)
        db.session.commit()
        flash("Employee updated.", "success")
        return redirect(url_for("employees.view", emp_id=emp.id))
    return render_template("employees/form.html", **_form_context(emp), form={})


@bp.route("/<int:emp_id>")
@hr_required
def view(emp_id):
    emp = db.get_or_404(Employee, emp_id)
    today = date.today()
    month_rows = DailyAttendance.query.filter(DailyAttendance.employee_id == emp.id,
                                              DailyAttendance.date >= today.replace(day=1)).order_by(DailyAttendance.date.desc()).all()
    stats = dict(present=sum(1 for r in month_rows if r.status in ("present", "missing_punch")),
                 half=sum(1 for r in month_rows if r.status == "half_day"),
                 absent=sum(1 for r in month_rows if r.status == "absent"),
                 late=sum(1 for r in month_rows if r.is_late),
                 hours=round(sum(r.worked_minutes for r in month_rows) / 60, 1))
    from ..services import leave_service
    pay_items = (PayrollItem.query.filter_by(employee_id=emp.id).join(PayrollItem.payroll)
                 .order_by(db.text("payroll.year desc, payroll.month desc")).limit(12).all())
    changes = AuditLog.query.filter(AuditLog.action == "salary_change", AuditLog.details.like(f'%"employee": "{emp.employee_code}"%')) \
        .order_by(AuditLog.created_at.desc()).limit(10).all()
    return render_template("employees/view.html", emp=emp, rows=month_rows[:10], stats=stats,
                           balances=leave_service.balances(emp), pay_items=pay_items, changes=changes)


@bp.route("/<int:emp_id>/status", methods=["POST"])
@hr_required
def set_status(emp_id):
    emp = db.get_or_404(Employee, emp_id)
    emp.status = "inactive" if emp.status != "inactive" else "active"
    u = User.query.filter_by(employee_id=emp.id).first()
    if u:
        u.is_enabled = emp.status != "inactive"
    audit.log("deactivate" if emp.status == "inactive" else "activate", "employee", emp.id, emp.employee_code)
    db.session.commit()
    flash(f"{emp.full_name} is now {emp.status}." + (" Their login was disabled." if emp.status == "inactive" else ""), "success")
    return redirect(request.referrer or url_for("employees.index"))


@bp.route("/<int:emp_id>/delete", methods=["POST"])
@hr_required
def delete(emp_id):
    emp = db.get_or_404(Employee, emp_id)
    used = (AttendanceLog.query.filter_by(employee_id=emp.id).first() or DailyAttendance.query.filter_by(employee_id=emp.id).first()
            or PayrollItem.query.filter_by(employee_id=emp.id).first() or LeaveRequest.query.filter_by(employee_id=emp.id).first())
    if used:
        flash("This employee has attendance, leave or payroll history, so it cannot be deleted. Deactivate them instead.", "warning")
        return redirect(url_for("employees.view", emp_id=emp.id))
    User.query.filter_by(employee_id=emp.id).delete()
    from ..models import DeviceEmployeeMapping
    DeviceEmployeeMapping.query.filter_by(employee_id=emp.id).delete()
    Employee.query.filter_by(manager_id=emp.id).update({"manager_id": None})
    audit.log("delete", "employee", emp.id, emp.employee_code)
    db.session.delete(emp)
    db.session.commit()
    flash("Employee deleted.", "success")
    return redirect(url_for("employees.index"))


COLUMNS = ["employee_code", "full_name", "email", "phone", "department", "designation", "joining_date", "status",
           "shift", "device_employee_id", "basic", "hra", "allowances"]


@bp.route("/export")
@hr_required
def export():
    rows = []
    for e in Employee.query.order_by(Employee.employee_code):
        s = e.current_salary
        rows.append([e.employee_code, e.full_name, e.email, e.phone, e.department.name if e.department else "", e.designation,
                     e.joining_date.isoformat(), e.status, e.shift.name if e.shift else "", e.device_employee_id,
                     float(s.basic) if s else 0, float(s.hra) if s else 0, float(s.allowances) if s else 0])
    buf = io.BytesIO()
    pd.DataFrame(rows, columns=COLUMNS).to_excel(buf, index=False, sheet_name="Employees")
    buf.seek(0)
    audit.log("export", "employee", None, "employee list")
    db.session.commit()
    return send_file(buf, as_attachment=True, download_name=f"employees_{date.today()}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@bp.route("/import/template")
@hr_required
def import_template():
    buf = io.BytesIO()
    sample = [["EMP9001", "Sample Person", "sample.person@example.com", "9876543210", "Engineering", "Developer",
               "2025-04-01", "active", "", "901", 30000, 12000, 3000]]
    pd.DataFrame(sample, columns=COLUMNS).to_excel(buf, index=False, sheet_name="Employees")
    buf.seek(0)
    return send_file(buf, as_attachment=True, download_name="employee_import_template.xlsx")


@bp.route("/import", methods=["GET", "POST"])
@hr_required
def import_():
    result = None
    if request.method == "POST":
        f = request.files.get("file")
        if not f or not f.filename.lower().endswith((".xlsx", ".xls", ".csv")):
            flash("Choose an .xlsx, .xls or .csv file.", "danger")
            return render_template("employees/import.html", result=None)
        try:
            df = pd.read_csv(f, dtype=str) if f.filename.lower().endswith(".csv") else pd.read_excel(f, dtype=str)
        except Exception as exc:
            flash(f"Could not read the file: {exc}", "danger")
            return render_template("employees/import.html", result=None)
        df.columns = [str(c).strip().lower().replace(" ", "_") for c in df.columns]
        missing = [c for c in ("employee_code", "full_name", "email") if c not in df.columns]
        if missing:
            flash(f"Missing required column(s): {', '.join(missing)}. Download the template for the expected layout.", "danger")
            return render_template("employees/import.html", result=None)
        created, skipped = 0, []
        default_shift = Shift.query.filter_by(is_active=True).first()
        for idx, r in df.fillna("").iterrows():
            line = idx + 2
            g = lambda k: str(r.get(k, "")).strip()
            code, email = g("employee_code"), g("email").lower()
            if not code or not g("full_name") or not valid_email(email):
                skipped.append(f"Row {line}: employee_code, full_name and a valid email are required.")
                continue
            if Employee.query.filter((Employee.employee_code == code) | (Employee.email == email)).first():
                skipped.append(f"Row {line}: {code} or {email} already exists.")
                continue
            dev = g("device_employee_id")
            if dev and Employee.query.filter_by(device_employee_id=dev).first():
                skipped.append(f"Row {line}: device ID {dev} already mapped.")
                continue
            jd = parse_date(g("joining_date")[:10], date.today())
            dept = None
            if g("department"):
                dept = Department.query.filter(db.func.lower(Department.name) == g("department").lower()).first()
                if not dept:
                    dept = Department(name=g("department"))
                    db.session.add(dept)
                    db.session.flush()
            shift = Shift.query.filter(db.func.lower(Shift.name) == g("shift").lower()).first() if g("shift") else default_shift
            e = Employee(employee_code=code, full_name=g("full_name"), email=email, phone=g("phone"), department=dept,
                         designation=g("designation"), joining_date=jd,
                         status=g("status").lower() if g("status").lower() in dict(STATUSES) else "active",
                         shift=shift, device_employee_id=dev or None)
            e.salaries.append(SalaryComponent(effective_from=jd, basic=parse_decimal(g("basic")), hra=parse_decimal(g("hra")),
                                              allowances=parse_decimal(g("allowances")), created_by=current_user.id))
            db.session.add(e)
            db.session.flush()
            biometric_sync.sync_employee_mappings(e)
            created += 1
        biometric_sync.resolve_unmapped_logs()
        audit.log("import", "employee", None, f"{created} created, {len(skipped)} skipped")
        db.session.commit()
        result = dict(created=created, skipped=skipped)
    return render_template("employees/import.html", result=result)
