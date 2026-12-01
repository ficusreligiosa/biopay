"""Attendance calculation. Reads raw attendance_logs, writes daily_attendance. Raw logs are never modified."""
from collections import defaultdict
from datetime import datetime, date, time, timedelta
from ..extensions import db
from ..models import (Employee, Shift, AttendanceLog, DailyAttendance, Holiday, LeaveRequest)
from . import settings as cfg


def shift_window(shift, d):
    start = datetime.combine(d, shift.start_time)
    end = datetime.combine(d, shift.end_time)
    if end <= start:
        end += timedelta(days=1)
    return start, end


def dedupe(punches, window_minutes):
    kept = []
    for p in sorted(punches):
        if kept and (p - kept[-1]).total_seconds() < window_minutes * 60:
            continue
        kept.append(p)
    return kept


def _mins(delta):
    return int(delta.total_seconds() // 60)


def compute_day(shift, d, punches, holiday, leave, now, dup_window, min_session):
    """Pure function: returns a dict of DailyAttendance fields for one employee-day."""
    start, end = shift_window(shift, d)
    lo, hi = start - timedelta(hours=4), end + timedelta(hours=6)
    pts = dedupe([p for p in punches if lo <= p <= hi], dup_window)
    is_off = d.weekday() in shift.off_days
    closed = d < now.date() or now >= end
    r = dict(shift_id=shift.id, first_in=None, last_out=None, punch_count=len(pts), worked_minutes=0,
             late_minutes=0, early_minutes=0, overtime_minutes=0, status="pending", is_late=False,
             is_early_departure=False, missing_punch=False, worked_on_off_day=False,
             leave_request_id=None, leave_paid=None, remarks=None)
    single = False
    if pts:
        r["first_in"] = pts[0]
        if len(pts) == 1 or _mins(pts[-1] - pts[0]) < min_session:
            single = True
        else:
            r["last_out"] = pts[-1]
            r["worked_minutes"] = _mins(pts[-1] - pts[0])

    if holiday or is_off:
        r["status"] = "holiday" if holiday else "weekly_off"
        if holiday:
            r["remarks"] = holiday.name
        if r["worked_minutes"] > 0:
            r["worked_on_off_day"] = True
            r["overtime_minutes"] = r["worked_minutes"]
        elif single and closed:
            r["missing_punch"] = True
            r["remarks"] = "Single punch on a day off - verify"
        return r

    if leave:
        r["leave_request_id"], r["leave_paid"] = leave
    if not pts:
        if leave:
            r["status"] = "leave"
        elif closed:
            r["status"] = "absent"
        return r
    if leave:
        r["remarks"] = "Punched during approved leave"
        r["leave_request_id"], r["leave_paid"] = None, None

    grace_end = start + timedelta(minutes=shift.grace_minutes)
    if r["first_in"] > grace_end:
        r["is_late"] = True
        r["late_minutes"] = _mins(r["first_in"] - start)

    if single:
        if closed:
            r["status"], r["missing_punch"] = "missing_punch", True
            r["remarks"] = "Only one punch recorded - HR verification needed"
        return r

    worked = r["worked_minutes"]
    full, half = int(shift.full_day_hours * 60), int(shift.half_day_hours * 60)
    if worked >= full:
        r["status"] = "present"
    elif not closed:
        r["status"] = "pending"
    elif worked >= half:
        r["status"] = "half_day"
    else:
        r["status"] = "absent"
        r["remarks"] = "Worked less than the half-day minimum"
    if r["status"] == "present" and r["last_out"] < end:
        r["is_early_departure"] = True
        r["early_minutes"] = _mins(end - r["last_out"])
    if r["last_out"] > end + timedelta(minutes=shift.overtime_after_minutes):
        r["overtime_minutes"] = _mins(r["last_out"] - end)
    return r


def default_shift():
    s = Shift.query.filter_by(is_active=True).order_by(Shift.id).first()
    return s or Shift(id=None, name="Office Shift (10:00-18:00)", start_time=time(10, 0), end_time=time(18, 0), grace_minutes=15,
                      half_day_hours=4, full_day_hours=7, overtime_after_minutes=30, weekly_off="6")


def process_range(start, end, employee_ids=None, include_overridden=False, now=None):
    """Recalculate daily attendance for [start, end]. Manually corrected days are preserved unless asked."""
    now = now or datetime.now()
    end = min(end, now.date())
    if end < start:
        return 0
    dup, min_sess = cfg.get_int("duplicate_punch_window_minutes"), cfg.get_int("min_session_minutes")
    q = Employee.query.filter(Employee.status.in_(("active", "probation")))
    if employee_ids:
        q = Employee.query.filter(Employee.id.in_(list(employee_ids)))
    emps = q.all()
    if not emps:
        return 0
    ids = [e.id for e in emps]
    logs = defaultdict(list)
    punch_notes = {}
    lo = datetime.combine(start - timedelta(days=1), time(0, 0))
    hi = datetime.combine(end + timedelta(days=2), time(0, 0))
    for emp_id, ts, note in (db.session.query(AttendanceLog.employee_id, AttendanceLog.punch_time, AttendanceLog.note)
                             .filter(AttendanceLog.employee_id.in_(ids), AttendanceLog.punch_time >= lo,
                                     AttendanceLog.punch_time < hi)):
        logs[emp_id].append(ts)
        if note:
            punch_notes[(emp_id, ts)] = note
    holidays = {h.date: h for h in Holiday.query.filter(Holiday.date >= start, Holiday.date <= end)}
    leave_map = {}
    for lr in (LeaveRequest.query.filter(LeaveRequest.status == "approved", LeaveRequest.employee_id.in_(ids),
                                         LeaveRequest.start_date <= end, LeaveRequest.end_date >= start)):
        d = max(lr.start_date, start)
        while d <= min(lr.end_date, end):
            leave_map[(lr.employee_id, d)] = (lr.id, lr.leave_type.is_paid)
            d += timedelta(days=1)
    existing = {(r.employee_id, r.date): r for r in
                DailyAttendance.query.filter(DailyAttendance.employee_id.in_(ids),
                                             DailyAttendance.date >= start, DailyAttendance.date <= end)}
    fallback = default_shift()
    count = 0
    for e in emps:
        shift = e.shift or fallback
        d = max(start, e.joining_date)
        while d <= end:
            row = existing.get((e.id, d))
            if row is not None and row.manual_override and not include_overridden:
                d += timedelta(days=1)
                continue
            res = compute_day(shift, d, logs.get(e.id, []), holidays.get(d), leave_map.get((e.id, d)),
                              now, dup, min_sess)
            for ts_key in (res.get("first_in"), res.get("last_out")):
                if ts_key and (e.id, ts_key) in punch_notes:
                    n = punch_notes[(e.id, ts_key)]
                    if not res.get("remarks"):
                        res["remarks"] = n
                    elif n not in res["remarks"]:
                        res["remarks"] = f"{res['remarks']} | {n}"
            if row is None:
                row = DailyAttendance(employee_id=e.id, date=d)
                db.session.add(row)
            for k, v in res.items():
                setattr(row, k, v)
            if include_overridden:
                row.manual_override = False
            count += 1
            d += timedelta(days=1)
    db.session.flush()
    return count
