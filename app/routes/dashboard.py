from datetime import date, timedelta
from flask import Blueprint, render_template, request, jsonify, redirect, url_for
from flask_login import login_required, current_user
from sqlalchemy import func, case
from ..extensions import db
from ..models import (Employee, Department, DailyAttendance, LeaveRequest, Payroll, SalaryComponent)
from ..utils import hr_required, parse_date

bp = Blueprint("dashboard", __name__)
PRESENT_LIKE = ("present", "half_day", "missing_punch")


@bp.route("/")
@login_required
def index():
    if not current_user.is_hr:
        return redirect(url_for("me.home"))

    today = date.today()
    employees = Employee.query.filter(Employee.status.in_(("active", "probation"))).all()
    emp_ids = [e.id for e in employees]
    total_employees = len(emp_ids)

    rows = DailyAttendance.query.filter(DailyAttendance.employee_id.in_(emp_ids or [0]),
                                        DailyAttendance.date == today).all()

    present_count = sum(1 for r in rows if r.first_in or r.status in PRESENT_LIKE)
    on_leave_count = sum(1 for r in rows if r.status == "leave")
    absent_count = sum(1 for r in rows if r.status == "absent")

    pending_leaves = LeaveRequest.query.filter_by(status="pending").count()
    current_payroll = Payroll.query.filter_by(year=today.year, month=today.month).first()

    today_activity = sorted([r for r in rows if r.first_in],
                            key=lambda x: x.first_in, reverse=True)

    return render_template("dashboard/index.html",
                           today=today,
                           total_employees=total_employees,
                           present_count=present_count,
                           on_leave_count=on_leave_count,
                           absent_count=absent_count,
                           pending_leaves=pending_leaves,
                           current_payroll=current_payroll,
                           today_activity=today_activity)


@bp.route("/api/dashboard")
@hr_required
def data():
    today = date.today()
    dto = min(parse_date(request.args.get("to"), today), today)
    dfrom = parse_date(request.args.get("from"), dto - timedelta(days=29))
    if dfrom > dto:
        dfrom = dto
    if (dto - dfrom).days > 92:
        dfrom = dto - timedelta(days=92)
    dept = request.args.get("department_id", type=int)

    eq = Employee.query.filter(Employee.status.in_(("active", "probation")))
    if dept:
        eq = eq.filter(Employee.department_id == dept)
    emp_ids = [e.id for e in eq.with_entities(Employee.id)]
    total = len(emp_ids)

    def day_rows(d1, d2=None):
        q = DailyAttendance.query.filter(DailyAttendance.employee_id.in_(emp_ids or [0]), DailyAttendance.date >= d1,
                                         DailyAttendance.date <= (d2 or d1))
        return q

    ref = day_rows(dto).all()
    present = sum(1 for r in ref if r.status in PRESENT_LIKE or (r.status == "pending" and r.first_in))
    absent = sum(1 for r in ref if r.status == "absent")
    late = sum(1 for r in ref if r.is_late)
    on_leave = sum(1 for r in ref if r.status == "leave")
    not_in = sum(1 for r in ref if r.status == "pending" and not r.first_in)
    off_day = all(r.status in ("holiday", "weekly_off") for r in ref) and bool(ref)

    pay = Payroll.query.filter_by(year=dto.year, month=dto.month).first()
    if pay:
        payroll_val, payroll_note = float(pay.total_net), f"{pay.status.title()} payroll"
    else:
        est = db.session.query(func.coalesce(func.sum(SalaryComponent.basic + SalaryComponent.hra + SalaryComponent.allowances), 0)) \
            .join(Employee, Employee.id == SalaryComponent.employee_id).filter(Employee.id.in_(emp_ids or [0])).scalar()
        payroll_val, payroll_note = float(est or 0), "Estimated - not generated"

    # trend (working days only)
    trend_q = (db.session.query(DailyAttendance.date,
                                func.sum(case((DailyAttendance.status.in_(PRESENT_LIKE), 1), else_=0)),
                                func.sum(case((DailyAttendance.status == "absent", 1), else_=0)),
                                func.sum(case((DailyAttendance.is_late == True, 1), else_=0)))  # noqa: E712
               .filter(DailyAttendance.employee_id.in_(emp_ids or [0]), DailyAttendance.date >= dfrom,
                       DailyAttendance.date <= dto,
                       DailyAttendance.status.notin_(("holiday", "weekly_off")))
               .group_by(DailyAttendance.date).order_by(DailyAttendance.date).all())
    trend = dict(labels=[r[0].strftime("%d %b") for r in trend_q], present=[int(r[1] or 0) for r in trend_q],
                 absent=[int(r[2] or 0) for r in trend_q], late=[int(r[3] or 0) for r in trend_q])

    dist = (db.session.query(Department.name, func.count(Employee.id)).join(Employee, Employee.department_id == Department.id)
            .filter(Employee.id.in_(emp_ids or [0])).group_by(Department.name).order_by(Department.name).all())

    mix = dict(db.session.query(DailyAttendance.status, func.count(DailyAttendance.id))
               .filter(DailyAttendance.employee_id.in_(emp_ids or [0]), DailyAttendance.date >= dfrom, DailyAttendance.date <= dto)
               .group_by(DailyAttendance.status).all())
    p_days, h_days, a_days, l_days = (mix.get("present", 0) + mix.get("missing_punch", 0), mix.get("half_day", 0),
                                      mix.get("absent", 0), mix.get("leave", 0))
    denom = p_days + h_days + a_days + l_days
    pct = round((p_days + h_days * 0.5 + l_days) / denom * 100, 1) if denom else 0

    pays = Payroll.query.order_by(Payroll.year.desc(), Payroll.month.desc()).limit(6).all()[::-1]
    payroll_chart = dict(labels=[p.period_label for p in pays], gross=[float(p.total_gross) for p in pays],
                         net=[float(p.total_net) for p in pays], deductions=[float(p.total_deductions) for p in pays])

    late_dept = (db.session.query(Department.name, func.count(DailyAttendance.id))
                 .join(Employee, Employee.department_id == Department.id)
                 .join(DailyAttendance, DailyAttendance.employee_id == Employee.id)
                 .filter(Employee.id.in_(emp_ids or [0]), DailyAttendance.is_late == True,  # noqa: E712
                         DailyAttendance.date >= dfrom, DailyAttendance.date <= dto)
                 .group_by(Department.name).all())
    top_late = (db.session.query(Employee.full_name, Employee.employee_code, func.count(DailyAttendance.id),
                                 func.avg(DailyAttendance.late_minutes))
                .join(DailyAttendance, DailyAttendance.employee_id == Employee.id)
                .filter(Employee.id.in_(emp_ids or [0]), DailyAttendance.is_late == True,  # noqa: E712
                        DailyAttendance.date >= dfrom, DailyAttendance.date <= dto)
                .group_by(Employee.id, Employee.full_name, Employee.employee_code)
                .order_by(func.count(DailyAttendance.id).desc()).limit(5).all())

    def person(r, key):
        return dict(name=r.employee.full_name, code=r.employee.employee_code, time=getattr(r, key).strftime("%I:%M %p").lstrip("0"),
                    late=r.is_late, minutes=r.late_minutes)

    ins = [person(r, "first_in") for r in sorted([r for r in ref if r.first_in], key=lambda r: r.first_in, reverse=True)[:7]]
    outs = [person(r, "last_out") for r in sorted([r for r in ref if r.last_out], key=lambda r: r.last_out, reverse=True)[:7]]
    exc = (DailyAttendance.query.filter(DailyAttendance.employee_id.in_(emp_ids or [0]),
                                        DailyAttendance.status == "missing_punch", DailyAttendance.date >= today - timedelta(days=30))
           .order_by(DailyAttendance.date.desc()).limit(6).all())
    leaves = (LeaveRequest.query.filter(LeaveRequest.employee_id.in_(emp_ids or [0]))
              .order_by(LeaveRequest.created_at.desc()).limit(6).all())

    return jsonify(
        ref_date=dto.strftime("%d %b %Y"), off_day=off_day,
        cards=dict(total=total, present=present, absent=absent, late=late, on_leave=on_leave, not_in=not_in,
                   payroll=payroll_val, payroll_note=payroll_note),
        trend=trend, departments=dict(labels=[d[0] for d in dist], values=[d[1] for d in dist]),
        attendance=dict(pct=pct, present=p_days, half=h_days, absent=a_days, leave=l_days),
        payroll=payroll_chart, late=dict(labels=[d[0] for d in late_dept], values=[d[1] for d in late_dept]),
        top_late=[dict(name=n, code=c, count=int(k), avg=round(float(a or 0))) for n, c, k, a in top_late],
        checkins=ins, checkouts=outs,
        exceptions=[dict(name=r.employee.full_name, code=r.employee.employee_code, date=r.date.strftime("%d %b"),
                         note=r.remarks or "Missing punch") for r in exc],
        leaves=[dict(name=l.employee.full_name, type=l.leave_type.name, days=float(l.days), status=l.status,
                     range=f"{l.start_date:%d %b} - {l.end_date:%d %b}") for l in leaves])
