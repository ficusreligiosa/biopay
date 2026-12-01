from datetime import date, datetime, timedelta
from flask import Blueprint, render_template, request, redirect, url_for, flash
from ..extensions import db
from ..models import (BiometricDevice, DeviceEmployeeMapping, AttendanceLog, DeviceSyncLog, Employee)
from ..biometric import ADAPTERS, get_adapter, DeviceConnectionError
from ..services import biometric_sync, attendance_engine, audit
from ..utils import hr_required, parse_date

bp = Blueprint("devices", __name__, url_prefix="/devices")


def _fill(dev, f):
    name = f.get("name", "").strip()
    if not name:
        return "Device name is required."
    if BiometricDevice.query.filter(BiometricDevice.name == name, BiometricDevice.id != (dev.id or 0)).first():
        return "Another device already uses that name."
    ctype = f.get("connection_type")
    if ctype not in ADAPTERS:
        return "Choose a connection type."
    try:
        port = int(f["port"]) if f.get("port") else None
        interval = max(1, min(int(f.get("sync_interval_minutes") or 15), 1440))
        if port is not None and not 1 <= port <= 65535:
            raise ValueError
    except ValueError:
        return "Port must be 1-65535 and the sync interval a whole number of minutes."
    dev.name, dev.manufacturer, dev.model_number = name, f.get("manufacturer", "").strip(), f.get("model_number", "").strip()
    dev.ip_address, dev.port, dev.connection_type = f.get("ip_address", "").strip(), port, ctype
    dev.sync_interval_minutes, dev.is_active = interval, f.get("is_active") == "on"
    return None


@bp.route("/")
@hr_required
def index():
    devs = BiometricDevice.query.order_by(BiometricDevice.name).all()
    logs = DeviceSyncLog.query.order_by(DeviceSyncLog.started_at.desc()).limit(12).all()
    unmapped = (db.session.query(AttendanceLog.device_user_id, db.func.count(AttendanceLog.id), AttendanceLog.device_id)
                .filter(AttendanceLog.employee_id.is_(None)).group_by(AttendanceLog.device_user_id, AttendanceLog.device_id).all())
    return render_template("devices/index.html", devs=devs, logs=logs, unmapped=unmapped, adapters=ADAPTERS,
                           employees=Employee.query.filter(Employee.status != "inactive").order_by(Employee.full_name).all(),
                           raw_count=AttendanceLog.query.count())


@bp.route("/new", methods=["GET", "POST"])
@bp.route("/<int:dev_id>/edit", methods=["GET", "POST"])
@hr_required
def form(dev_id=None):
    dev = db.get_or_404(BiometricDevice, dev_id) if dev_id else BiometricDevice()
    if request.method == "POST":
        err = _fill(dev, request.form)
        if err:
            flash(err, "danger")
        else:
            if not dev_id:
                db.session.add(dev)
                db.session.flush()
                for e in Employee.query.filter(Employee.device_employee_id.isnot(None)):
                    biometric_sync.sync_employee_mappings(e)
            audit.log("save", "device", dev.id, dev.name)
            db.session.commit()
            flash("Device settings saved.", "success")
            return redirect(url_for("devices.index"))
    return render_template("devices/form.html", dev=dev, adapters=ADAPTERS)


@bp.route("/<int:dev_id>/test", methods=["POST"])
@hr_required
def test(dev_id):
    dev = db.get_or_404(BiometricDevice, dev_id)
    try:
        msg = get_adapter(dev).test_connection()
        dev.status, dev.last_error = "online", None
        flash(msg, "success")
    except DeviceConnectionError as exc:
        dev.status, dev.last_error = "error", str(exc)
        flash(str(exc), "danger")
    db.session.commit()
    return redirect(url_for("devices.index"))


@bp.route("/<int:dev_id>/sync", methods=["POST"])
@hr_required
def sync(dev_id):
    dev = db.get_or_404(BiometricDevice, dev_id)
    log, emps, dates = biometric_sync.run_sync(dev)
    if log.status == "success":
        if dates:
            attendance_engine.process_range(min(dates), max(dates), employee_ids=emps)
            db.session.commit()
        flash(f"Sync finished: {log.message}.", "success")
    else:
        flash(f"Sync failed: {log.message}", "danger")
    return redirect(url_for("devices.index"))


@bp.route("/<int:dev_id>/import", methods=["POST"])
@hr_required
def import_file(dev_id):
    dev = db.get_or_404(BiometricDevice, dev_id)
    f = request.files.get("file")
    if not f or not f.filename.lower().endswith((".csv", ".xlsx", ".xls")):
        flash("Choose a .csv, .xlsx or .xls attendance export.", "danger")
        return redirect(url_for("devices.index"))
    log, emps, dates = biometric_sync.run_sync(dev, adapter_key="file_import", file_bytes=f.read(), filename=f.filename)
    if log.status == "success":
        if dates:
            attendance_engine.process_range(min(dates), max(dates), employee_ids=emps)
            db.session.commit()
        flash(f"Import finished: {log.message}.", "success")
    else:
        flash(f"Import failed: {log.message}", "danger")
    return redirect(url_for("devices.index"))


@bp.route("/map", methods=["POST"])
@hr_required
def map_id():
    dev = db.session.get(BiometricDevice, request.form.get("device_id", type=int) or 0)
    emp = db.session.get(Employee, request.form.get("employee_id", type=int) or 0)
    uid = request.form.get("device_user_id", "").strip()
    if not (dev and emp and uid):
        flash("Choose an employee for the device ID.", "danger")
    elif DeviceEmployeeMapping.query.filter_by(device_id=dev.id, device_user_id=uid).first():
        flash("That device ID is already mapped.", "warning")
    else:
        db.session.add(DeviceEmployeeMapping(device_id=dev.id, device_user_id=uid, employee_id=emp.id))
        if not emp.device_employee_id:
            emp.device_employee_id = uid
        db.session.flush()
        n = biometric_sync.resolve_unmapped_logs()
        dates = [r[0] for r in db.session.query(db.func.min(AttendanceLog.punch_time), db.func.max(AttendanceLog.punch_time))
                 .filter_by(employee_id=emp.id)]
        lo, hi = dates[0] if dates else None, None
        row = db.session.query(db.func.min(AttendanceLog.punch_time), db.func.max(AttendanceLog.punch_time)).filter_by(employee_id=emp.id).one()
        if row[0]:
            attendance_engine.process_range(row[0].date(), row[1].date(), employee_ids=[emp.id])
        audit.log("map_device_id", "employee", emp.id, f"{dev.name}:{uid}")
        db.session.commit()
        flash(f"Mapped device ID {uid} to {emp.full_name}; {n} punches were linked and attendance recalculated.", "success")
    return redirect(url_for("devices.index"))


@bp.route("/<int:dev_id>/delete", methods=["POST"])
@hr_required
def delete(dev_id):
    dev = db.get_or_404(BiometricDevice, dev_id)
    if AttendanceLog.query.filter_by(device_id=dev.id).first():
        dev.is_active = False
        flash("This device has stored punches, which are never deleted. It was deactivated instead.", "warning")
    else:
        DeviceEmployeeMapping.query.filter_by(device_id=dev.id).delete()
        DeviceSyncLog.query.filter_by(device_id=dev.id).delete()
        db.session.delete(dev)
        flash("Device removed.", "success")
    audit.log("delete", "device", dev_id)
    db.session.commit()
    return redirect(url_for("devices.index"))


@bp.route("/logs")
@hr_required
def logs():
    emp_id, d = request.args.get("employee_id", type=int), parse_date(request.args.get("date"))
    q = AttendanceLog.query
    if emp_id:
        q = q.filter_by(employee_id=emp_id)
    if d:
        q = q.filter(AttendanceLog.punch_time >= datetime.combine(d, datetime.min.time()),
                     AttendanceLog.punch_time < datetime.combine(d + timedelta(days=1), datetime.min.time()))
    page = q.order_by(AttendanceLog.punch_time.desc()).paginate(page=request.args.get("page", 1, type=int), per_page=40, error_out=False)
    return render_template("devices/logs.html", page=page, emp_id=emp_id, d=d,
                           employees=Employee.query.order_by(Employee.full_name).all())
