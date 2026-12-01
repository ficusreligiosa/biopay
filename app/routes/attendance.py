import calendar
from datetime import date, datetime, timedelta
from flask import Blueprint, render_template, request, redirect, url_for, flash
from ..extensions import db
from ..models import Employee, Department, DailyAttendance, Holiday
from ..services import attendance_engine, audit
from ..utils import hr_required, parse_date, month_arg

bp = Blueprint("attendance", __name__, url_prefix="/attendance")
LETTER = {"present": "P", "half_day": "H", "absent": "A", "leave": "L", "holiday": "O", "weekly_off": "W",
          "missing_punch": "M", "pending": "·"}


@bp.route("/")
@hr_required
def daily():
    d = min(parse_date(request.args.get("date"), date.today()), date.today())
    dept, status = request.args.get("department_id", type=int), request.args.get("status", "")
    eq = Employee.query.filter(Employee.status.in_(("active", "probation")), Employee.joining_date <= d)
    if dept:
        eq = eq.filter(Employee.department_id == dept)
    emps = eq.order_by(Employee.employee_code).all()
    rec = {r.employee_id: r for r in DailyAttendance.query.filter(DailyAttendance.date == d,
                                                                    DailyAttendance.employee_id.in_([e.id for e in emps] or [0]))}
    rows = [(e, rec.get(e.id)) for e in emps]
    if status:
        rows = [(e, r) for e, r in rows if (r.status if r else "none") == status]
    counts = {}
    for _, r in [(e, rec.get(e.id)) for e in emps]:
        k = r.status if r else "none"
        counts[k] = counts.get(k, 0) + 1
    return render_template("attendance/daily.html", d=d, rows=rows, dept=dept, status=status, counts=counts,
                           departments=Department.query.order_by(Department.name).all(),
                           prev=d - timedelta(days=1), next=min(d + timedelta(days=1), date.today()),
                           holiday=Holiday.query.filter_by(date=d).first())


@bp.route("/monthly")
@hr_required
def monthly():
    y, m = month_arg()
    dept = request.args.get("department_id", type=int)
    ndays = calendar.monthrange(y, m)[1]
    first, last = date(y, m, 1), date(y, m, ndays)
    eq = Employee.query.filter(Employee.status.in_(("active", "probation")), Employee.joining_date <= last)
    if dept:
        eq = eq.filter(Employee.department_id == dept)
    emps = eq.order_by(Employee.employee_code).all()
    rec = {}
    for r in DailyAttendance.query.filter(DailyAttendance.date >= first, DailyAttendance.date <= last,
                                          DailyAttendance.employee_id.in_([e.id for e in emps] or [0])):
        rec[(r.employee_id, r.date.day)] = r
    grid = []
    for e in emps:
        cells, tot = [], dict(P=0, H=0, A=0, L=0, M=0, late=0, ot=0)
        for dd in range(1, ndays + 1):
            r = rec.get((e.id, dd))
            cells.append(r)
            if r:
                k = LETTER.get(r.status)
                if k in tot:
                    tot[k] += 1
                tot["late"] += 1 if r.is_late else 0
                tot["ot"] += r.overtime_minutes
        grid.append((e, cells, tot))
    return render_template("attendance/monthly.html", y=y, m=m, ndays=ndays, grid=grid, dept=dept, LETTER=LETTER,
                           month_name=calendar.month_name[m], weekdays=[date(y, m, i).weekday() for i in range(1, ndays + 1)],
                           departments=Department.query.order_by(Department.name).all())


@bp.route("/exceptions")
@hr_required
def exceptions():
    since = date.today() - timedelta(days=60)
    rows = (DailyAttendance.query.filter(DailyAttendance.status == "missing_punch", DailyAttendance.date >= since)
            .order_by(DailyAttendance.date.desc()).all())
    return render_template("attendance/exceptions.html", rows=rows)


@bp.route("/correct", methods=["POST"])
@hr_required
def correct():
    f = request.form
    emp = db.get_or_404(Employee, int(f.get("employee_id", 0) or 0))
    d = parse_date(f.get("date"))
    status, remarks = f.get("status"), f.get("remarks", "").strip()
    back = f.get("next") or url_for("attendance.daily", date=d)
    if not d or status not in ("present", "half_day", "absent", "leave", "holiday", "weekly_off") or d > date.today():
        flash("Choose a valid past date and status.", "danger")
        return redirect(back)
    if len(remarks) < 5:
        flash("A reason of at least 5 characters is required for every manual correction (it is recorded in the audit trail).", "danger")
        return redirect(back)
    def t(key):
        v = f.get(key, "").strip()
        try:
            return datetime.combine(d, datetime.strptime(v, "%H:%M").time()) if v else None
        except ValueError:
            return None
    fi, lo = t("first_in"), t("last_out")
    if fi and lo and lo <= fi:
        lo += timedelta(days=1)  # overnight shift
    row = DailyAttendance.query.filter_by(employee_id=emp.id, date=d).first()
    if row is None:
        row = DailyAttendance(employee_id=emp.id, date=d)
        db.session.add(row)
    before = dict(status=row.status, first_in=row.first_in, last_out=row.last_out, manual=row.manual_override)
    shift = emp.shift or attendance_engine.default_shift()
    calc = attendance_engine.compute_day(shift, d, [x for x in (fi, lo) if x], None, None, datetime.now(), 0, 0) \
        if fi else dict(shift_id=shift.id, first_in=None, last_out=None, punch_count=0, worked_minutes=0, late_minutes=0,
                        early_minutes=0, overtime_minutes=0, is_late=False, is_early_departure=False)
    for k in ("shift_id", "first_in", "last_out", "punch_count", "worked_minutes", "late_minutes", "early_minutes",
              "overtime_minutes", "is_late", "is_early_departure"):
        setattr(row, k, calc.get(k))
    row.status, row.missing_punch, row.manual_override = status, False, True
    row.worked_on_off_day = status in ("holiday", "weekly_off") and row.worked_minutes > 0
    if status in ("absent", "leave", "holiday", "weekly_off") and not fi:
        row.overtime_minutes = 0
    row.leave_paid = (f.get("leave_paid") == "paid") if status == "leave" else None
    row.remarks = f"HR correction: {remarks}"[:255]
    audit.log("manual_correction", "daily_attendance", f"{emp.employee_code}:{d}",
              dict(employee=emp.employee_code, date=d, before=before,
                   after=dict(status=status, first_in=fi, last_out=lo, leave_paid=row.leave_paid), reason=remarks))
    db.session.commit()
    flash(f"Attendance for {emp.full_name} on {d:%d %b %Y} was corrected and recorded in the audit trail.", "success")
    return redirect(back)


@bp.route("/revert", methods=["POST"])
@hr_required
def revert():
    emp = db.get_or_404(Employee, int(request.form.get("employee_id", 0) or 0))
    d = parse_date(request.form.get("date"))
    if d:
        attendance_engine.process_range(d, d, employee_ids=[emp.id], include_overridden=True)
        audit.log("revert_correction", "daily_attendance", f"{emp.employee_code}:{d}", "Recalculated from raw punches")
        db.session.commit()
        flash("Manual correction removed; the day was recalculated from raw punches.", "success")
    return redirect(request.form.get("next") or url_for("attendance.daily", date=d))


@bp.route("/recalculate", methods=["POST"])
@hr_required
def recalculate():
    start, end = parse_date(request.form.get("start")), parse_date(request.form.get("end"))
    if not start or not end or end < start or (end - start).days > 92:
        flash("Choose a valid date range of at most 92 days.", "danger")
        return redirect(url_for("attendance.daily"))
    from ..services import biometric_sync
    linked = biometric_sync.resolve_unmapped_logs()
    n = attendance_engine.process_range(start, end)
    audit.log("recalculate", "daily_attendance", None, f"{start}..{end}: {n} days")
    db.session.commit()
    flash(f"Recalculated {n} employee-days from raw punches. Manual corrections were kept." +
          (f" {linked} previously unmapped punches were linked." if linked else ""), "success")
    return redirect(url_for("attendance.daily", date=min(end, date.today())))
