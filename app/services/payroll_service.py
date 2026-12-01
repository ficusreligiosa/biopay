"""Payroll calculation. All money is Decimal; all rules come from settings (nothing statutory is hardcoded)."""
import calendar
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from ..extensions import db
from ..models import Employee, DailyAttendance, Payroll, PayrollItem, Holiday
from . import settings as cfg, audit, attendance_engine

ZERO = Decimal("0")


def q2(x):
    return Decimal(str(x or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def D(x):
    return Decimal(str(x or 0))


def month_bounds(year, month):
    last = calendar.monthrange(year, month)[1]
    return date(year, month, 1), date(year, month, last)


def attendance_summary(emp, year, month):
    """Count attendance outcomes for payroll. Returns a dict; unresolved items are reported, never deducted."""
    first, last = month_bounds(year, month)
    today = date.today()
    rows = {r.date: r for r in DailyAttendance.query.filter(
        DailyAttendance.employee_id == emp.id, DailyAttendance.date >= first, DailyAttendance.date <= last)}
    shift = emp.shift or attendance_engine.default_shift()
    hol = {h.date for h in Holiday.query.filter(Holiday.date >= first, Holiday.date <= last)}
    s = dict(present=ZERO, half=ZERO, absent=ZERO, paid_leave=ZERO, unpaid_leave=ZERO, prejoin=ZERO,
             missing=0, pending=0, unprocessed=0, ot_minutes=0)
    d = first
    while d <= last:
        if d < emp.joining_date:
            if cfg.get("payroll_day_basis") == "calendar" or (d.weekday() not in shift.off_days and d not in hol):
                s["prejoin"] += 1
        elif d <= today:
            r = rows.get(d)
            if r is None:
                if d.weekday() not in shift.off_days and d not in hol:
                    s["unprocessed"] += 1
            else:
                st = r.status
                if st == "present":
                    s["present"] += 1
                elif st == "half_day":
                    s["half"] += 1
                elif st == "absent":
                    s["absent"] += 1
                elif st == "leave":
                    s["paid_leave" if r.leave_paid else "unpaid_leave"] += 1
                elif st == "missing_punch":
                    s["missing"] += 1
                elif st == "pending":
                    s["pending"] += 1
                s["ot_minutes"] += r.overtime_minutes or 0
        d += timedelta(days=1)
    return s


def calculate_item(emp, year, month, incentives=ZERO, bonuses=ZERO, extra_other=ZERO):
    first, last = month_bounds(year, month)
    sal = emp.salary_on(last)
    warnings = []
    if sal is None:
        warnings.append("No salary structure effective for this month.")
        basic = hra = allow = other = ZERO
        pf_ok = False
    else:
        basic, hra, allow, other, pf_ok = D(sal.basic), D(sal.hra), D(sal.allowances), D(sal.other_deductions), sal.pf_applicable
    s = attendance_summary(emp, year, month)
    basis_mode = cfg.get("payroll_day_basis")
    denom = (last.day if basis_mode == "calendar" else cfg.get_int("payroll_fixed_days")) or 1
    salary_basis = basic if cfg.get("deduction_basis") == "basic" else basic + hra + allow
    per_day = salary_basis / Decimal(denom)
    # 1 half-day per month allowed without reduction (first half-day has no salary deduction)
    chargeable_half = max(Decimal("0"), s["half"] - Decimal("1")) * Decimal("0.5")
    unpaid_days = s["absent"] + chargeable_half + s["unpaid_leave"] + s["prejoin"]
    unpaid_ded = min(q2(per_day * unpaid_days), q2(salary_basis))

    ot_hours = (Decimal(s["ot_minutes"]) / Decimal(60)).quantize(Decimal("0.01"))
    ot_pay = ZERO
    if cfg.get_bool("overtime_enabled") and ot_hours > 0:
        shift = emp.shift or attendance_engine.default_shift()
        hours_per_day = D(shift.full_day_hours) or Decimal(8)
        ot_pay = q2(per_day / hours_per_day * ot_hours * cfg.get_dec("overtime_multiplier"))

    gross = q2(basic + hra + allow + ot_pay + incentives + bonuses)
    pf = ZERO
    if pf_ok:
        ceiling = cfg.get_dec("pf_wage_ceiling")
        pf = q2((min(basic, ceiling) if ceiling > 0 else basic) * cfg.get_dec("pf_rate_percent") / 100)
    pt = q2(cfg.get_dec("professional_tax_amount")) if gross >= cfg.get_dec("professional_tax_min_gross") else ZERO
    other_total = q2(other + extra_other)
    total_ded = q2(pf + pt + other_total + unpaid_ded)
    net = q2(gross - total_ded)
    if s["missing"]:
        warnings.append(f"{s['missing']} missing-punch day(s) need HR verification (not deducted).")
    if s["pending"]:
        warnings.append(f"{s['pending']} day(s) still pending.")
    if s["unprocessed"]:
        warnings.append(f"{s['unprocessed']} working day(s) have no attendance calculated.")
    if net < 0:
        warnings.append("Net salary is negative - check deductions.")
    return dict(payroll_days=denom, present_days=s["present"], half_days=s["half"], absent_days=s["absent"],
                paid_leave_days=s["paid_leave"], unpaid_leave_days=s["unpaid_leave"],
                unpaid_days=unpaid_days, overtime_hours=ot_hours, basic=q2(basic), hra=q2(hra),
                allowances=q2(allow), overtime_pay=ot_pay, incentives=q2(incentives), bonuses=q2(bonuses),
                gross_salary=gross, pf=pf, professional_tax=pt, other_deductions=other_total,
                unpaid_leave_deduction=unpaid_ded, total_deductions=total_ded, net_salary=net,
                warnings=" ".join(warnings) or None), s["missing"]


def _totals(p):
    p.total_gross = sum((i.gross_salary for i in p.items), ZERO)
    p.total_deductions = sum((i.total_deductions for i in p.items), ZERO)
    p.total_net = sum((i.net_salary for i in p.items), ZERO)


def generate(year, month, user):
    """Create or refresh a DRAFT payroll in one transaction. Approved payrolls are locked."""
    p = Payroll.query.filter_by(year=year, month=month).first()
    if p and p.locked:
        return None, "This payroll is approved and locked."
    first, last = month_bounds(year, month)
    if first > date.today():
        return None, "Cannot run payroll for a future month."
    try:
        attendance_engine.process_range(first, last)  # refresh calculated attendance (manual corrections kept)
        keep = {}
        if p is None:
            p = Payroll(year=year, month=month, generated_by=user.id)
            db.session.add(p)
        else:
            keep = {i.employee_id: (i.incentives, i.bonuses, i.other_deductions, i) for i in p.items}
            p.items.clear()
            db.session.flush()
        p.status, p.generated_at, p.generated_by = "draft", datetime.now(), user.id
        p.policy_snapshot = cfg.policy_snapshot()
        emps = Employee.query.filter(Employee.status.in_(("active", "probation")),
                                     Employee.joining_date <= last).order_by(Employee.employee_code).all()
        for e in emps:
            inc, bon, extra = keep.get(e.id, (ZERO, ZERO, ZERO, None))[:3] if e.id in keep else (ZERO, ZERO, ZERO)
            sal = e.salary_on(last)
            base_other = D(sal.other_deductions) if sal else ZERO
            extra_other = max(D(extra) - base_other, ZERO) if e.id in keep else ZERO  # keep only manual adjustment
            vals, _ = calculate_item(e, year, month, D(inc), D(bon), extra_other)
            p.items.append(PayrollItem(employee_id=e.id, **vals))
        db.session.flush()
        _totals(p)
        audit.log("generate", "payroll", f"{year}-{month:02d}", f"{len(p.items)} employees")
        db.session.commit()
        return p, None
    except Exception:
        db.session.rollback()
        raise


def adjust_item(item, incentives, bonuses, extra_other, user):
    p = item.payroll
    if p.locked:
        return False, "Payroll is locked."
    old = dict(incentives=item.incentives, bonuses=item.bonuses, other=item.other_deductions)
    vals, _ = calculate_item(item.employee, p.year, p.month, D(incentives), D(bonuses), D(extra_other))
    for k, v in vals.items():
        setattr(item, k, v)
    db.session.flush()
    _totals(p)
    audit.log("adjust", "payroll_item", item.id, {"employee": item.employee.employee_code, "before": old,
              "after": dict(incentives=incentives, bonuses=bonuses, extra_other=extra_other)})
    return True, None


def unresolved_missing_punches(p):
    first, last = month_bounds(p.year, p.month)
    return DailyAttendance.query.filter(DailyAttendance.date >= first, DailyAttendance.date <= last,
                                        DailyAttendance.status == "missing_punch",
                                        DailyAttendance.employee_id.in_([i.employee_id for i in p.items])).count()


def approve(p, user):
    if p.locked:
        return False, "Already approved."
    n = unresolved_missing_punches(p)
    if n:
        return False, f"{n} missing-punch day(s) are still unverified. Resolve them in Attendance, then regenerate the preview."
    if any(i.net_salary < 0 for i in p.items):
        return False, "One or more employees have negative net salary. Fix them first."
    p.status, p.approved_by, p.approved_at = "approved", user.id, datetime.now()
    audit.log("approve", "payroll", p.id, f"{p.period_label}: net {p.total_net}")
    return True, None
