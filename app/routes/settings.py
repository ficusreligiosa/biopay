from datetime import datetime
from decimal import Decimal, InvalidOperation
from flask import Blueprint, render_template, request, redirect, url_for, flash, current_app
from flask_login import current_user
from ..extensions import db
from ..models import Department, Shift, LeaveType, User, AuditLog, Employee, ROLE_HR, ROLE_EMP
from ..services import settings as cfg, audit
from ..utils import hr_required, super_required, temp_password, valid_email
from ..cli import make_backup

bp = Blueprint("settings", __name__)
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


@bp.route("/settings", methods=["GET", "POST"])
@hr_required
def index():
    keys = [k for k in cfg.DEFAULTS]
    if request.method == "POST":
        errs = []
        new = {k: request.form.get(k, "").strip() for k in keys if k in request.form}
        new["overtime_enabled"] = "1" if request.form.get("overtime_enabled") == "on" else "0"
        for k in ("payroll_fixed_days", "overtime_multiplier", "pf_rate_percent", "pf_wage_ceiling", "professional_tax_amount",
                  "professional_tax_min_gross", "duplicate_punch_window_minutes", "min_session_minutes"):
            try:
                if Decimal(new.get(k, "0") or "0") < 0:
                    raise InvalidOperation
            except InvalidOperation:
                errs.append(f"{k.replace('_', ' ').title()} must be a non-negative number.")
        if new.get("payroll_day_basis") not in ("calendar", "fixed") or new.get("deduction_basis") not in ("fixed_pay", "basic"):
            errs.append("Choose valid payroll basis options.")
        if new.get("payroll_day_basis") == "fixed" and int(Decimal(new.get("payroll_fixed_days") or 0)) < 1:
            errs.append("Fixed payroll days must be at least 1.")
        if errs:
            for e in errs:
                flash(e, "danger")
        else:
            old = cfg.all_settings()
            for k, v in new.items():
                cfg.set_value(k, v)
            audit.log("settings_change", "settings", None, {k: [old.get(k), v] for k, v in new.items() if old.get(k) != v})
            db.session.commit()
            flash("Settings saved. Existing approved payrolls are not affected.", "success")
            return redirect(url_for("settings.index"))
    return render_template("settings/index.html", s=cfg.all_settings())


@bp.route("/settings/location", methods=["GET", "POST"])
@hr_required
def location():
    if request.method == "POST":
        f = request.form
        enabled = "1" if f.get("geofence_enabled") == "on" else "0"
        name = (f.get("office_location_name") or "").strip() or "Main Office"
        lat_s = (f.get("office_latitude") or "").strip()
        lng_s = (f.get("office_longitude") or "").strip()
        rad_s = (f.get("office_radius_meters") or "100").strip()
        errs = []
        lat = lng = None
        if lat_s or lng_s or enabled == "1":
            try:
                lat, lng = float(lat_s), float(lng_s)
                if not (-90 <= lat <= 90 and -180 <= lng <= 180):
                    raise ValueError
            except ValueError:
                errs.append("Enter valid latitude (-90 to 90) and longitude (-180 to 180) coordinates.")
        try:
            radius = int(float(rad_s))
            if not (10 <= radius <= 5000):
                raise ValueError
        except ValueError:
            errs.append("Allowed radius must be between 10 and 5000 meters.")
        if errs:
            for e in errs:
                flash(e, "danger")
        else:
            cfg.set_value("geofence_enabled", enabled)
            cfg.set_value("office_location_name", name)
            cfg.set_value("office_latitude", f"{lat:.6f}" if lat is not None else "")
            cfg.set_value("office_longitude", f"{lng:.6f}" if lng is not None else "")
            cfg.set_value("office_radius_meters", str(radius))
            audit.log("geofence_change", "settings", None,
                      dict(enabled=enabled == "1", name=name, lat=lat, lng=lng, radius_m=radius))
            db.session.commit()
            flash("Office location settings saved.", "success")
            return redirect(url_for("settings.location"))
    return render_template("settings/location.html", s=cfg.all_settings())


@bp.route("/settings/structure", methods=["GET", "POST"])
@hr_required
def structure():
    if request.method == "POST":
        kind, f = request.form.get("kind"), request.form
        try:
            if kind == "department":
                name = f.get("name", "").strip()
                if not name:
                    raise ValueError("Department name is required.")
                if Department.query.filter(db.func.lower(Department.name) == name.lower()).first():
                    raise ValueError("That department already exists.")
                db.session.add(Department(name=name, code=f.get("code", "").strip() or None))
            elif kind == "shift":
                name = f.get("name", "").strip()
                st, en = (datetime.strptime(f.get(k, ""), "%H:%M").time() for k in ("start_time", "end_time"))
                off = ",".join(sorted(f.getlist("weekly_off")))
                if not name or Shift.query.filter_by(name=name).first():
                    raise ValueError("Enter a unique shift name.")
                full, half = Decimal(f.get("full_day_hours") or 8), Decimal(f.get("half_day_hours") or 4)
                if half <= 0 or half > full:
                    raise ValueError("Half-day hours must be above 0 and not more than full-day hours.")
                db.session.add(Shift(name=name, start_time=st, end_time=en, grace_minutes=int(f.get("grace_minutes") or 0),
                                     half_day_hours=half, full_day_hours=full, weekly_off=off,
                                     overtime_after_minutes=int(f.get("overtime_after_minutes") or 30)))
            elif kind == "leave_type":
                name, code = f.get("name", "").strip(), f.get("code", "").strip().upper()
                if not name or not code or LeaveType.query.filter((LeaveType.name == name) | (LeaveType.code == code)).first():
                    raise ValueError("Enter a unique leave name and code.")
                q = f.get("annual_quota", "").strip()
                db.session.add(LeaveType(name=name, code=code, is_paid=f.get("is_paid") == "paid", annual_quota=Decimal(q) if q else None))
            else:
                raise ValueError("Unknown form.")
            audit.log("create", kind, None, f.get("name"))
            db.session.commit()
            flash(f"{kind.replace('_', ' ').title()} added.", "success")
        except (ValueError, InvalidOperation) as exc:
            db.session.rollback()
            flash(str(exc) if str(exc) and "decimal" not in str(exc).lower() and "time data" not in str(exc) else "Check the values entered.", "danger")
        return redirect(url_for("settings.structure"))
    return render_template("settings/structure.html", departments=Department.query.order_by(Department.name).all(),
                           shifts=Shift.query.order_by(Shift.id).all(), types=LeaveType.query.order_by(LeaveType.id).all(), DAYS=DAYS,
                           counts=dict(db.session.query(Employee.department_id, db.func.count(Employee.id)).group_by(Employee.department_id).all()))


@bp.route("/settings/toggle/<kind>/<int:rid>", methods=["POST"])
@hr_required
def toggle(kind, rid):
    model = {"department": Department, "shift": Shift, "leave_type": LeaveType}.get(kind)
    if not model:
        flash("Unknown item.", "danger")
    else:
        row = db.get_or_404(model, rid)
        row.is_active = not row.is_active
        audit.log("enable" if row.is_active else "disable", kind, rid, row.name)
        db.session.commit()
        flash(f"{row.name} is now {'active' if row.is_active else 'inactive'}.", "success")
    return redirect(url_for("settings.structure"))


@bp.route("/audit")
@hr_required
def audit_log():
    q = AuditLog.query
    action = request.args.get("action", "")
    if action:
        q = q.filter_by(action=action)
    page = q.order_by(AuditLog.created_at.desc()).paginate(page=request.args.get("page", 1, type=int), per_page=40, error_out=False)
    actions = [a[0] for a in db.session.query(AuditLog.action).distinct().order_by(AuditLog.action)]
    return render_template("settings/audit.html", page=page, action=action, actions=actions)


@bp.route("/settings/backup", methods=["POST"])
@super_required
def backup():
    try:
        path = make_backup(current_app)
        audit.log("backup", "database", None, path)
        db.session.commit()
        flash(f"Backup written to {path}", "success")
    except Exception as exc:
        flash(f"Backup failed: {exc}", "danger")
    return redirect(url_for("settings.index"))


@bp.route("/users", methods=["GET", "POST"])
@super_required
def users():
    if request.method == "POST":
        f = request.form
        username, email, name = f.get("username", "").strip().lower(), f.get("email", "").strip().lower(), f.get("full_name", "").strip()
        if not username or not name or not valid_email(email):
            flash("Name, username and a valid email are required.", "danger")
        elif User.query.filter((User.username == username) | (User.email == email)).first():
            flash("That username or email is already in use.", "danger")
        else:
            pw = temp_password()
            u = User(username=username, full_name=name, email=email, role=ROLE_HR, must_change_password=True)
            u.set_password(pw)
            db.session.add(u)
            audit.log("create", "user", username, "HR Admin")
            db.session.commit()
            flash(f"HR Admin created. Temporary password for {username}: {pw} (shown once).", "info")
        return redirect(url_for("settings.users"))
    return render_template("settings/users.html", users=User.query.order_by(User.role, User.username).all())


@bp.route("/users/<int:uid>/<action>", methods=["POST"])
@super_required
def user_action(uid, action):
    u = db.get_or_404(User, uid)
    if u.id == current_user.id and action == "toggle":
        flash("You cannot disable your own account.", "warning")
    elif action == "toggle":
        u.is_enabled = not u.is_enabled
        audit.log("enable" if u.is_enabled else "disable", "user", u.id, u.username)
        db.session.commit()
        flash(f"{u.username} is now {'enabled' if u.is_enabled else 'disabled'}.", "success")
    elif action == "reset":
        pw = temp_password()
        u.set_password(pw)
        u.must_change_password, u.failed_logins, u.locked_until = True, 0, None
        audit.log("reset_password", "user", u.id, u.username)
        db.session.commit()
        flash(f"Temporary password for {u.username}: {pw} (shown once).", "info")
    return redirect(url_for("settings.users"))
