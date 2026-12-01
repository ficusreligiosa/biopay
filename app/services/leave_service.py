from datetime import date, timedelta
from decimal import Decimal
from sqlalchemy import func
from ..extensions import db
from ..models import LeaveType, LeaveRequest, Holiday, Employee
from . import audit, attendance_engine


def count_leave_days(emp, start, end, leave_type=None):
    if leave_type and leave_type.code == "HD":
        return Decimal("0.5")
    shift = emp.shift or attendance_engine.default_shift()
    hol = {h.date for h in Holiday.query.filter(Holiday.date >= start, Holiday.date <= end)}
    n, d = 0, start
    while d <= end:
        if d.weekday() not in shift.off_days and d not in hol:
            n += 1
        d += timedelta(days=1)
    return Decimal(n)


def _used(emp_id, type_id, year, statuses, exclude_id=None):
    q = db.session.query(func.coalesce(func.sum(LeaveRequest.days), 0)).filter(
        LeaveRequest.employee_id == emp_id, LeaveRequest.leave_type_id == type_id,
        LeaveRequest.status.in_(statuses), func.extract("year", LeaveRequest.start_date) == year)
    if exclude_id:
        q = q.filter(LeaveRequest.id != exclude_id)
    return Decimal(str(q.scalar() or 0))


def _used_month(emp_id, type_id, year, month, statuses, exclude_id=None):
    q = db.session.query(func.coalesce(func.sum(LeaveRequest.days), 0)).filter(
        LeaveRequest.employee_id == emp_id, LeaveRequest.leave_type_id == type_id,
        LeaveRequest.status.in_(statuses),
        func.extract("year", LeaveRequest.start_date) == year,
        func.extract("month", LeaveRequest.start_date) == month)
    if exclude_id:
        q = q.filter(LeaveRequest.id != exclude_id)
    return Decimal(str(q.scalar() or 0))


def balances(emp, year=None, month=None):
    today = date.today()
    year = year or today.year
    month = month or today.month
    month_name = date(year, month, 1).strftime("%b")
    out = []
    for lt in LeaveType.query.filter_by(is_active=True).order_by(LeaveType.id):
        quota = lt.annual_quota
        if quota is None:
            continue
        used = _used(emp.id, lt.id, year, ("approved",))
        pending = _used(emp.id, lt.id, year, ("pending",))
        month_quota = Decimal("1.0")
        month_used = _used_month(emp.id, lt.id, year, month, ("approved", "pending"))
        month_remaining = max(Decimal("0"), month_quota - month_used)
        month_label = f"{month_remaining:g} of 1 in {month_name}"

        out.append(dict(type=lt, quota=quota, used=used, pending=pending,
                        remaining=quota - used - pending,
                        month_quota=month_quota, month_used=month_used,
                        month_remaining=month_remaining, month_name=month_name,
                        month_label=month_label))
    return out


def apply(emp, leave_type, start, end, reason, user):
    if end < start:
        return None, "The end date is before the start date."
    if emp.joining_date > end:
        return None, "Leave cannot be before the joining date."
    if leave_type and leave_type.code == "HD" and start != end:
        return None, "Half-day leave can only be applied for a single date."
    days = count_leave_days(emp, start, end, leave_type)
    if days <= 0:
        return None, "That range has no working days (weekly offs and holidays are not counted)."
    clash = LeaveRequest.query.filter(LeaveRequest.employee_id == emp.id,
                                      LeaveRequest.status.in_(("pending", "approved")),
                                      LeaveRequest.start_date <= end, LeaveRequest.end_date >= start).first()
    if clash:
        return None, f"This overlaps an existing {clash.status} request ({clash.start_date:%d %b} - {clash.end_date:%d %b})."
    if leave_type.annual_quota is not None and start.year != end.year:
        return None, f"{leave_type.name} has a yearly quota, so a request cannot span two calendar years. Submit one request per year."
    if leave_type.annual_quota is not None:
        left = leave_type.annual_quota - _used(emp.id, leave_type.id, start.year, ("approved", "pending"))
        if days > left:
            return None, f"Only {left} day(s) of {leave_type.name} remain this year; {days} requested."
    lr = LeaveRequest(employee_id=emp.id, leave_type_id=leave_type.id, start_date=start, end_date=end,
                      days=days, reason=(reason or "")[:500], status="pending")
    db.session.add(lr)
    db.session.flush()
    audit.log("apply", "leave_request", lr.id, f"{emp.employee_code} {leave_type.code} {start}..{end}")
    return lr, None


def review(lr, approve, note, user):
    if lr.status != "pending":
        return False, "This request has already been reviewed."
    if approve and lr.leave_type.annual_quota is not None:
        left = lr.leave_type.annual_quota - _used(lr.employee_id, lr.leave_type_id, lr.start_date.year,
                                                  ("approved", "pending"), exclude_id=lr.id) 
        if lr.days > left:
            return False, f"Balance exceeded: {left} day(s) available, {lr.days} requested."
    from datetime import datetime
    lr.status = "approved" if approve else "rejected"
    lr.reviewed_by, lr.reviewed_at, lr.review_note = user.id, datetime.now(), (note or "")[:300]
    audit.log("approve" if approve else "reject", "leave_request", lr.id, note)
    if approve:
        attendance_engine.process_range(lr.start_date, lr.end_date, employee_ids=[lr.employee_id])
    return True, None


def cancel(lr, user):
    if lr.status != "pending":
        return False, "Only pending requests can be cancelled."
    lr.status = "cancelled"
    audit.log("cancel", "leave_request", lr.id)
    return True, None
