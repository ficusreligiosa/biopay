from datetime import date
from flask import Blueprint, render_template, request, redirect, url_for, flash
from flask_login import current_user
from ..extensions import db
from ..models import LeaveRequest, LeaveType, Employee, Holiday
from ..services import leave_service, audit, attendance_engine
from ..utils import hr_required, parse_date

bp = Blueprint("leaves", __name__, url_prefix="/leaves")


@bp.route("/")
@hr_required
def index():
    status = request.args.get("status", "pending")
    q = LeaveRequest.query
    if status != "all":
        q = q.filter_by(status=status)
    reqs = q.order_by(LeaveRequest.created_at.desc()).limit(200).all()
    counts = dict(db.session.query(LeaveRequest.status, db.func.count(LeaveRequest.id)).group_by(LeaveRequest.status).all())
    return render_template("leaves/index.html", reqs=reqs, status=status, counts=counts)


@bp.route("/<int:rid>/review", methods=["POST"])
@hr_required
def review(rid):
    lr = db.get_or_404(LeaveRequest, rid)
    approve = request.form.get("decision") == "approve"
    ok, msg = leave_service.review(lr, approve, request.form.get("note"), current_user)
    if ok:
        db.session.commit()
        flash(f"Leave {'approved' if approve else 'rejected'} for {lr.employee.full_name}.", "success")
    else:
        db.session.rollback()
        flash(msg, "danger")
    return redirect(request.referrer or url_for("leaves.index"))


@bp.route("/apply", methods=["GET", "POST"])
@hr_required
def apply():
    emps = Employee.query.filter(Employee.status != "inactive").order_by(Employee.full_name).all()
    types = LeaveType.query.filter_by(is_active=True).all()
    if request.method == "POST":
        emp = db.session.get(Employee, request.form.get("employee_id", type=int) or 0)
        lt = db.session.get(LeaveType, request.form.get("leave_type_id", type=int) or 0)
        s, e = parse_date(request.form.get("start_date")), parse_date(request.form.get("end_date"))
        if not (emp and lt and s and e):
            flash("Choose an employee, leave type and valid dates.", "danger")
        else:
            lr, err = leave_service.apply(emp, lt, s, e, request.form.get("reason"), current_user)
            if err:
                db.session.rollback()
                flash(err, "danger")
            else:
                if request.form.get("auto_approve") == "on":
                    leave_service.review(lr, True, "Recorded by HR", current_user)
                db.session.commit()
                flash("Leave request recorded.", "success")
                return redirect(url_for("leaves.index", status="all"))
    return render_template("leaves/apply.html", emps=emps, types=types)


@bp.route("/balances")
@hr_required
def balances():
    year = request.args.get("year", date.today().year, type=int)
    emps = Employee.query.filter(Employee.status != "inactive").order_by(Employee.employee_code).all()
    rows = [(e, leave_service.balances(e, year)) for e in emps]
    types = LeaveType.query.filter_by(is_active=True).all()
    return render_template("leaves/balances.html", rows=rows, types=types, year=year)


@bp.route("/holidays", methods=["GET", "POST"])
@hr_required
def holidays():
    if request.method == "POST":
        d, name = parse_date(request.form.get("date")), request.form.get("name", "").strip()
        if not d or not name:
            flash("Enter a date and a holiday name.", "danger")
        elif Holiday.query.filter_by(date=d).first():
            flash("A holiday already exists on that date.", "warning")
        else:
            db.session.add(Holiday(date=d, name=name))
            audit.log("create", "holiday", d.isoformat(), name)
            attendance_engine.process_range(d, d)
            db.session.commit()
            flash("Holiday added and attendance for that day was recalculated.", "success")
        return redirect(url_for("leaves.holidays", year=d.year if d else None))
    year = request.args.get("year", date.today().year, type=int)
    hs = Holiday.query.filter(Holiday.date >= date(year, 1, 1), Holiday.date <= date(year, 12, 31)).order_by(Holiday.date).all()
    return render_template("leaves/holidays.html", holidays=hs, year=year)


@bp.route("/holidays/<int:hid>/delete", methods=["POST"])
@hr_required
def delete_holiday(hid):
    h = db.get_or_404(Holiday, hid)
    d = h.date
    audit.log("delete", "holiday", d.isoformat(), h.name)
    db.session.delete(h)
    db.session.flush()
    attendance_engine.process_range(d, d)
    db.session.commit()
    flash("Holiday removed.", "success")
    return redirect(url_for("leaves.holidays", year=d.year))
