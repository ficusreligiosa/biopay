import calendar
from datetime import date, datetime, time, timedelta
from flask import Blueprint, render_template, request, redirect, url_for, flash, send_file, abort
from flask_login import login_required, current_user
from ..extensions import db
from ..models import (DailyAttendance, LeaveRequest, LeaveType, Payroll, PayrollItem,
                      BiometricDevice, DeviceEmployeeMapping, AttendanceLog, Holiday)
from ..services import leave_service, pdf_service, audit, settings as cfg, attendance_engine as eng
from ..utils import parse_date, month_arg, haversine_meters

bp = Blueprint("me", __name__, url_prefix="/me")


def _geofence_config():
    if not cfg.get_bool("geofence_enabled"):
        return None
    try:
        lat = float(cfg.get("office_latitude") or "")
        lng = float(cfg.get("office_longitude") or "")
    except ValueError:
        return None
    radius = max(10, cfg.get_int("office_radius_meters") or 100)
    return dict(lat=lat, lng=lng, radius=radius, name=cfg.get("office_location_name") or "Office")


def _shift_bounds_for(emp, now):
    """Return (is_working_day, grace_end_dt, shift_end_dt) for `now`."""
    shift = emp.shift or eng.default_shift()
    if now.weekday() in shift.off_days or Holiday.query.filter_by(date=now.date()).first():
        return False, None, None
    if shift.crosses_midnight and now.time() < shift.start_time:
        start_dt = datetime.combine(now.date() - timedelta(days=1), shift.start_time)
        end_dt = datetime.combine(now.date(), shift.end_time)
    else:
        start_dt, end_dt = eng.shift_window(shift, now.date())
    return True, start_dt + timedelta(minutes=shift.grace_minutes), end_dt


def _emp():
    if not current_user.employee:
        abort(404)
    return current_user.employee


@bp.route("/")
@login_required
def home():
    emp = _emp()
    today = date.today()
    rows = DailyAttendance.query.filter(DailyAttendance.employee_id == emp.id, DailyAttendance.date >= today.replace(day=1)) \
        .order_by(DailyAttendance.date.desc()).all()
    stats = dict(present=sum(1 for r in rows if r.status in ("present", "missing_punch")), half=sum(1 for r in rows if r.status == "half_day"),
                 absent=sum(1 for r in rows if r.status == "absent"), late=sum(1 for r in rows if r.is_late),
                 hours=round(sum(r.worked_minutes for r in rows) / 60, 1), overtime=round(sum(r.overtime_minutes for r in rows) / 60, 1))
    slips = (PayrollItem.query.filter_by(employee_id=emp.id).join(PayrollItem.payroll).filter(Payroll.status == "approved")
             .order_by(Payroll.year.desc(), Payroll.month.desc()).limit(3).all())

    today_start = datetime.combine(today, time(0, 0))
    today_end = datetime.combine(today, time(23, 59, 59))
    today_punches = (AttendanceLog.query.filter(AttendanceLog.employee_id == emp.id,
                                               AttendanceLog.punch_time >= today_start,
                                               AttendanceLog.punch_time <= today_end)
                     .order_by(AttendanceLog.punch_time.asc()).all())

    punch_state = "not_punched"
    if len(today_punches) % 2 == 1:
        punch_state = "punched_in"
    elif len(today_punches) >= 2:
        punch_state = "punched_out"

    now_dt = datetime.now()
    hr = now_dt.hour
    greeting = "Good morning" if 5 <= hr < 12 else ("Good afternoon" if 12 <= hr < 17 else "Good evening")
    is_workday, grace_end_dt, shift_end_dt = _shift_bounds_for(emp, now_dt)
    grace_end_iso = grace_end_dt.strftime("%Y-%m-%dT%H:%M:%S") if (is_workday and not today_punches) else ""
    grace_end_label = grace_end_dt.strftime("%I:%M %p").lstrip("0") if grace_end_dt else ""
    shift_end_iso = shift_end_dt.strftime("%Y-%m-%dT%H:%M:%S") if is_workday else ""
    shift_end_label = shift_end_dt.strftime("%I:%M %p").lstrip("0") if shift_end_dt else ""

    return render_template("me/home.html", emp=emp, rows=rows[:7], stats=stats, balances=leave_service.balances(emp), slips=slips,
                           today_row=next((r for r in rows if r.date == today), None),
                           today_punches=today_punches, punch_state=punch_state, geofence=_geofence_config(),
                           greeting=greeting, grace_end_iso=grace_end_iso, grace_end_label=grace_end_label,
                           shift_end_iso=shift_end_iso, shift_end_label=shift_end_label)


@bp.route("/profile")
@login_required
def profile():
    emp = _emp()
    return render_template("me/profile.html", emp=emp)


@bp.route("/punch", methods=["POST"])
@login_required
def punch():
    emp = _emp()
    action = request.form.get("action", "in")
    now = datetime.now().replace(microsecond=0)

    gf = _geofence_config()
    dist_note = ""
    if gf:
        try:
            emp_lat = float((request.form.get("latitude") or "").strip())
            emp_lng = float((request.form.get("longitude") or "").strip())
            if not (-90 <= emp_lat <= 90 and -180 <= emp_lng <= 180):
                raise ValueError
        except ValueError:
            flash("Location access is required to punch in/out. Please enable GPS/location permission in your browser and try again.", "danger")
            return redirect(url_for("me.home"))
        dist = haversine_meters(gf["lat"], gf["lng"], emp_lat, emp_lng)
        if dist > gf["radius"]:
            flash(f"Punch rejected: You are {round(dist)}m away from {gf['name']} (allowed within {gf['radius']}m).", "danger")
            return redirect(url_for("me.home"))
        dist_note = f" (Location verified: {round(dist)}m from {gf['name']})"

    punch_note = None
    reason = (request.form.get("punch_reason") or request.form.get("early_reason") or "").strip()
    is_workday, grace_end_dt, shift_end_dt = _shift_bounds_for(emp, now)
    if is_workday:
        if action == "in" and now > grace_end_dt:
            day_start = datetime.combine(now.date(), time(0, 0))
            already_punched = AttendanceLog.query.filter(
                AttendanceLog.employee_id == emp.id,
                AttendanceLog.punch_time >= day_start,
                AttendanceLog.punch_time <= now,
            ).first() is not None
            if not already_punched:
                if len(reason) < 5:
                    grace_lbl = grace_end_dt.strftime("%I:%M %p").lstrip("0")
                    flash(f"Grace period ended at {grace_lbl}. Please provide a reason (at least 5 characters) for late punch-in.", "danger")
                    return redirect(url_for("me.home"))
                punch_note = f"Late in ({now.strftime('%I:%M %p').lstrip('0')}): {reason[:200]}"
                audit.log("late_punch_in", "employee", emp.id, dict(time=now.isoformat(), reason=reason[:200]))
        elif action == "out" and now < shift_end_dt:
            if len(reason) < 5:
                end_lbl = shift_end_dt.strftime("%I:%M %p").lstrip("0")
                flash(f"Your shift ends at {end_lbl}. Please provide a reason (at least 5 characters) for punching out early.", "danger")
                return redirect(url_for("me.home"))
            punch_note = f"Early out ({now.strftime('%I:%M %p').lstrip('0')}): {reason[:200]}"
            audit.log("early_punch_out", "employee", emp.id, dict(time=now.isoformat(), reason=reason[:200]))

    last_punch = (AttendanceLog.query.filter_by(employee_id=emp.id)
                  .order_by(AttendanceLog.punch_time.desc()).first())
    if last_punch and (now - last_punch.punch_time).total_seconds() < 15:
        flash("You already punched a moment ago. Please wait 15 seconds.", "warning")
        return redirect(url_for("me.home"))

    web_device = BiometricDevice.query.filter_by(connection_type="web").first()
    if not web_device:
        web_device = BiometricDevice(
            name="Web Portal",
            manufacturer="BioPay System",
            model_number="Self-Service Web Punch",
            connection_type="web",
            is_active=True,
            status="online"
        )
        db.session.add(web_device)
        db.session.flush()

    user_id = str(emp.device_employee_id or emp.employee_code or f"EMP{emp.id}")

    mapping = DeviceEmployeeMapping.query.filter_by(device_id=web_device.id, employee_id=emp.id).first()
    if not mapping:
        mapping = DeviceEmployeeMapping(device_id=web_device.id, device_user_id=user_id, employee_id=emp.id)
        db.session.add(mapping)
        db.session.flush()

    log = AttendanceLog(
        device_id=web_device.id,
        device_user_id=user_id,
        employee_id=emp.id,
        punch_time=now,
        direction=action if action in ("in", "out") else None,
        source="web",
        note=punch_note,
    )
    db.session.add(log)
    db.session.flush()

    eng.process_range(now.date(), now.date(), employee_ids=[emp.id], now=now)
    db.session.commit()

    label = "Clock-in (Punch In)" if action == "in" else "Clock-out (Punch Out)"
    flash(f"{label} successfully recorded at {now.strftime('%I:%M %p')}.{dist_note}", "success")
    return redirect(url_for("me.home"))


@bp.route("/attendance")
@login_required
def attendance():
    emp = _emp()
    y, m = month_arg()
    flt = request.args.get("filter", "")
    first, last = date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])
    all_rows = DailyAttendance.query.filter(DailyAttendance.employee_id == emp.id, DailyAttendance.date >= first,
                                            DailyAttendance.date <= last).order_by(DailyAttendance.date).all()
    if flt == "present":
        rows = [r for r in all_rows if r.status in ("present", "missing_punch")]
    elif flt == "late":
        rows = [r for r in all_rows if r.is_late]
    elif flt == "absent":
        rows = [r for r in all_rows if r.status == "absent"]
    else:
        flt = ""
        rows = all_rows
    return render_template("me/attendance.html", rows=rows, y=y, m=m, month=m, flt=flt, month_name=calendar.month_name[m],
                           hours=round(sum(r.worked_minutes for r in all_rows) / 60, 1),
                           overtime=round(sum(r.overtime_minutes for r in all_rows) / 60, 1))


@bp.route("/leaves", methods=["GET", "POST"])
@login_required
def leaves():
    emp = _emp()
    types = LeaveType.query.filter_by(is_active=True).all()
    if request.method == "POST":
        lt = db.session.get(LeaveType, request.form.get("leave_type_id", type=int) or 0)
        s, e = parse_date(request.form.get("start_date")), parse_date(request.form.get("end_date"))
        if not (lt and s and e):
            flash("Choose a leave type and valid dates.", "danger")
        else:
            lr, err = leave_service.apply(emp, lt, s, e, request.form.get("reason"), current_user)
            if err:
                db.session.rollback()
                flash(err, "danger")
            else:
                db.session.commit()
                flash("Leave request submitted for HR approval.", "success")
                return redirect(url_for("me.leaves"))
    hist = LeaveRequest.query.filter_by(employee_id=emp.id).order_by(LeaveRequest.created_at.desc()).limit(30).all()
    return render_template("me/leaves.html", emp=emp, types=types, balances=leave_service.balances(emp), hist=hist)


@bp.route("/leaves/<int:rid>/cancel", methods=["POST"])
@login_required
def cancel_leave(rid):
    lr = db.get_or_404(LeaveRequest, rid)
    if lr.employee_id != _emp().id:
        abort(403)
    ok, msg = leave_service.cancel(lr, current_user)
    db.session.commit() if ok else None
    flash("Request cancelled." if ok else msg, "success" if ok else "warning")
    return redirect(url_for("me.leaves"))


@bp.route("/payslips")
@login_required
def payslips():
    emp = _emp()
    items = (PayrollItem.query.filter_by(employee_id=emp.id).join(PayrollItem.payroll).filter(Payroll.status == "approved")
             .order_by(Payroll.year.desc(), Payroll.month.desc()).all())
    return render_template("me/payslips.html", items=items)


@bp.route("/payslips/<int:iid>.pdf")
@login_required
def payslip(iid):
    item = db.get_or_404(PayrollItem, iid)
    if item.employee_id != _emp().id or not item.payroll.locked:  # own, approved payslips only
        abort(403)
    audit.log("download_payslip", "payroll_item", iid, "self-service")
    db.session.commit()
    return send_file(pdf_service.payslip_pdf(item), mimetype="application/pdf",
                     download_name=f"payslip_{item.payroll.year}-{item.payroll.month:02d}.pdf")
