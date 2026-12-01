"""Report builders. Each returns dict(title, subtitle, columns, rows). Exports reuse the same data."""
import calendar
from datetime import date, timedelta
from ..extensions import db
from ..models import (Employee, Department, DailyAttendance, LeaveRequest, Payroll, PayrollItem)

REPORTS = [
    ("daily", "Daily attendance", "date"), ("monthly", "Monthly attendance", "month"),
    ("employee", "Employee-wise attendance", "employee"), ("late", "Late arrivals", "range"),
    ("overtime", "Overtime", "range"), ("leave", "Leave", "range"),
    ("payroll", "Monthly payroll", "month"), ("deductions", "Salary deductions", "month"),
    ("department", "Department-wise summary", "range"),
]
KIND = {k: kind for k, _, kind in REPORTS}


def _emp_q(dept):
    q = Employee.query.filter(Employee.status.in_(("active", "probation")))
    return q.filter(Employee.department_id == dept) if dept else q


def _t(dt):
    return dt.strftime("%H:%M") if dt else ""


def _hm(m):
    return f"{(m or 0) // 60}:{(m or 0) % 60:02d}"


def _att(start, end, dept, extra=None, emp_id=None):
    q = (DailyAttendance.query.join(Employee, Employee.id == DailyAttendance.employee_id)
         .filter(DailyAttendance.date >= start, DailyAttendance.date <= end))
    if dept:
        q = q.filter(Employee.department_id == dept)
    if emp_id:
        q = q.filter(DailyAttendance.employee_id == emp_id)
    return q


def build(kind, p):
    d = p["date"]; start, end = p["start"], p["end"]; dept = p.get("dept"); y, m = p["year"], p["month"]
    if kind == "daily":
        rows = [[r.employee.employee_code, r.employee.full_name, r.employee.department.name if r.employee.department else "",
                 r.shift.name if r.shift else "", _t(r.first_in), _t(r.last_out), _hm(r.worked_minutes), r.status_label,
                 r.late_minutes or "", r.remarks or ""]
                for r in _att(d, d, dept).order_by(Employee.employee_code)]
        return dict(title="Daily attendance report", subtitle=d.strftime("%d %b %Y"),
                    columns=["ID", "Name", "Department", "Shift", "In", "Out", "Hours", "Status", "Late (min)", "Remarks"], rows=rows)
    if kind == "monthly":
        first, last = date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])
        agg = {}
        for r in _att(first, last, dept):
            a = agg.setdefault(r.employee_id, dict(P=0, H=0, A=0, L=0, M=0, late=0, ot=0, wk=0, hours=0))
            a["P"] += r.status == "present"; a["H"] += r.status == "half_day"; a["A"] += r.status == "absent"
            a["L"] += r.status == "leave"; a["M"] += r.status == "missing_punch"; a["late"] += bool(r.is_late)
            a["ot"] += r.overtime_minutes; a["hours"] += r.worked_minutes; a["wk"] += r.worked_on_off_day
        rows = []
        for e in _emp_q(dept).order_by(Employee.employee_code):
            a = agg.get(e.id, dict(P=0, H=0, A=0, L=0, M=0, late=0, ot=0, wk=0, hours=0))
            rows.append([e.employee_code, e.full_name, e.department.name if e.department else "", a["P"], a["H"], a["A"], a["L"],
                         a["M"], a["late"], a["wk"], _hm(a["hours"]), _hm(a["ot"])])
        return dict(title="Monthly attendance report", subtitle=f"{calendar.month_name[m]} {y}",
                    columns=["ID", "Name", "Department", "Present", "Half day", "Absent", "Leave", "Missing punch", "Late days",
                             "Off-day work", "Hours", "Overtime"], rows=rows)
    if kind == "employee":
        e = db.session.get(Employee, p.get("employee_id") or 0)
        if not e:
            return dict(title="Employee-wise attendance", subtitle="Choose an employee", columns=[], rows=[])
        rows = [[r.date.strftime("%d %b %Y"), r.date.strftime("%a"), _t(r.first_in), _t(r.last_out), _hm(r.worked_minutes), r.status_label,
                 r.late_minutes or "", _hm(r.overtime_minutes) if r.overtime_minutes else "", r.remarks or ""]
                for r in _att(start, end, None, emp_id=e.id).order_by(DailyAttendance.date)]
        return dict(title=f"Attendance - {e.full_name} ({e.employee_code})", subtitle=f"{start:%d %b %Y} to {end:%d %b %Y}",
                    columns=["Date", "Day", "In", "Out", "Hours", "Status", "Late (min)", "Overtime", "Remarks"], rows=rows)
    if kind == "late":
        rows = [[r.date.strftime("%d %b %Y"), r.employee.employee_code, r.employee.full_name,
                 r.employee.department.name if r.employee.department else "", r.shift.start_time.strftime("%H:%M") if r.shift else "",
                 _t(r.first_in), r.late_minutes] for r in _att(start, end, dept).filter(DailyAttendance.is_late == True)  # noqa: E712
                .order_by(DailyAttendance.date.desc(), Employee.employee_code)]
        return dict(title="Late arrival report", subtitle=f"{start:%d %b %Y} to {end:%d %b %Y}",
                    columns=["Date", "ID", "Name", "Department", "Shift start", "Arrived", "Late (min)"], rows=rows)
    if kind == "overtime":
        rows = [[r.date.strftime("%d %b %Y"), r.employee.employee_code, r.employee.full_name,
                 r.employee.department.name if r.employee.department else "", _t(r.first_in), _t(r.last_out),
                 _hm(r.overtime_minutes), "Yes" if r.worked_on_off_day else ""]
                for r in _att(start, end, dept).filter(DailyAttendance.overtime_minutes > 0).order_by(DailyAttendance.date.desc())]
        return dict(title="Overtime report", subtitle=f"{start:%d %b %Y} to {end:%d %b %Y}",
                    columns=["Date", "ID", "Name", "Department", "In", "Out", "Overtime (h:mm)", "Off-day work"], rows=rows)
    if kind == "leave":
        q = (LeaveRequest.query.join(Employee, Employee.id == LeaveRequest.employee_id)
             .filter(LeaveRequest.start_date <= end, LeaveRequest.end_date >= start))
        if dept:
            q = q.filter(Employee.department_id == dept)
        rows = [[l.employee.employee_code, l.employee.full_name, l.leave_type.name, "Paid" if l.leave_type.is_paid else "Unpaid",
                 l.start_date.strftime("%d %b %Y"), l.end_date.strftime("%d %b %Y"), float(l.days), l.status.title(), l.reason or ""]
                for l in q.order_by(LeaveRequest.start_date.desc())]
        return dict(title="Leave report", subtitle=f"{start:%d %b %Y} to {end:%d %b %Y}",
                    columns=["ID", "Name", "Type", "Paid?", "From", "To", "Days", "Status", "Reason"], rows=rows)
    if kind in ("payroll", "deductions"):
        pay = Payroll.query.filter_by(year=y, month=m).first()
        label = f"{calendar.month_name[m]} {y}" + (f" ({pay.status})" if pay else " - no payroll generated")
        items = [i for i in (pay.items if pay else []) if not dept or (i.employee.department_id == dept)]
        if kind == "payroll":
            rows = [[i.employee.employee_code, i.employee.full_name, i.employee.department.name if i.employee.department else "",
                     f"{i.unpaid_days:g}", f"{i.basic:,.2f}", f"{i.hra:,.2f}", f"{i.allowances:,.2f}", f"{i.overtime_pay:,.2f}",
                     f"{i.gross_salary:,.2f}", f"{i.total_deductions:,.2f}", f"{i.net_salary:,.2f}"] for i in items]
            return dict(title="Monthly payroll report", subtitle=label, rows=rows,
                        columns=["ID", "Name", "Department", "Days deducted", "Basic", "HRA", "Allowances", "Overtime", "Gross",
                                 "Deductions", "Net"])
        rows = [[i.employee.employee_code, i.employee.full_name, f"{i.unpaid_days:g}", f"{i.unpaid_leave_deduction:,.2f}", f"{i.pf:,.2f}",
                 f"{i.professional_tax:,.2f}", f"{i.other_deductions:,.2f}", f"{i.total_deductions:,.2f}"] for i in items]
        return dict(title="Salary deduction report", subtitle=label, rows=rows,
                    columns=["ID", "Name", "Days deducted", "Unpaid / absence", "PF", "Prof. tax", "Other", "Total deductions"])
    if kind == "department":
        rows = []
        for dpt in Department.query.order_by(Department.name):
            ids = [e.id for e in Employee.query.filter_by(department_id=dpt.id).filter(Employee.status != "inactive")]
            recs = DailyAttendance.query.filter(DailyAttendance.employee_id.in_(ids or [0]), DailyAttendance.date >= start,
                                                DailyAttendance.date <= end).all()
            worked = [r for r in recs if r.status not in ("holiday", "weekly_off", "pending")]
            pres = sum(1 for r in recs if r.status in ("present", "missing_punch")) + 0.5 * sum(1 for r in recs if r.status == "half_day")
            rows.append([dpt.name, len(ids), sum(1 for r in recs if r.status in ("present", "missing_punch")),
                         sum(1 for r in recs if r.status == "half_day"), sum(1 for r in recs if r.status == "absent"),
                         sum(1 for r in recs if r.status == "leave"), sum(1 for r in recs if r.is_late),
                         _hm(sum(r.overtime_minutes for r in recs)),
                         f"{(pres + sum(1 for r in recs if r.status == 'leave')) / len(worked) * 100:.1f}%" if worked else "-"])
        return dict(title="Department-wise report", subtitle=f"{start:%d %b %Y} to {end:%d %b %Y}",
                    columns=["Department", "Employees", "Present days", "Half days", "Absent days", "Leave days", "Late arrivals",
                             "Overtime", "Attendance %"], rows=rows)
    return dict(title="Report", subtitle="", columns=[], rows=[])
