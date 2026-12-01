import os
from datetime import datetime, timedelta
from urllib.parse import urlparse
from flask import Blueprint, render_template, request, redirect, url_for, flash
from flask_login import login_user, logout_user, login_required, current_user
from ..extensions import db
from ..models import User
from ..services import audit

bp = Blueprint("auth", __name__)
MAX_FAILS, LOCK_MIN = 5, 15
_FP_JSON = None


def _fingerprint_data():
    global _FP_JSON
    if _FP_JSON is None:
        p = os.path.join(os.path.dirname(__file__), "..", "static", "animations", "fingerprint.json")
        with open(os.path.abspath(p), "r", encoding="utf-8") as fh:
            _FP_JSON = fh.read()
    return _FP_JSON


def _safe_next(target):
    if not target:
        return None
    u = urlparse(target)
    return target if not u.netloc and not u.scheme and target.startswith("/") else None


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.index"))
    if request.method == "POST":
        username = request.form.get("username", "").strip().lower()
        user = User.query.filter(db.func.lower(User.username) == username).first()
        if user and user.locked_until and user.locked_until > datetime.now():
            flash("This account is temporarily locked after too many failed attempts. Try again later.", "danger")
        elif user and user.is_enabled and user.check_password(request.form.get("password", "")):
            user.failed_logins, user.locked_until, user.last_login = 0, None, datetime.now()
            audit.log("login", "user", user.id, user_id=user.id)
            db.session.commit()
            login_user(user, remember=False)
            return redirect(_safe_next(request.args.get("next")) or url_for("dashboard.index"))
        else:
            if user:
                user.failed_logins += 1
                if user.failed_logins >= MAX_FAILS:
                    user.locked_until = datetime.now() + timedelta(minutes=LOCK_MIN)
                    user.failed_logins = 0
                db.session.commit()
            flash("Username or password is incorrect, or the account is disabled.", "danger")
    return render_template("auth/login.html", fp_json=_fingerprint_data())


@bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    flash("You have been signed out.", "success")
    return redirect(url_for("auth.login"))


@bp.route("/account/profile")
@login_required
def profile():
    if current_user.employee_id:
        return redirect(url_for("me.profile"))
    return render_template("auth/profile.html")


@bp.route("/account/password", methods=["GET", "POST"])
@login_required
def change_password():
    next_url = _safe_next(request.form.get("next") or request.args.get("next"))
    if request.method == "POST":
        cur, new, conf = (request.form.get(k, "") for k in ("current", "new", "confirm"))
        if not current_user.check_password(cur):
            flash("Current password is incorrect.", "danger")
        elif len(new) < 10 or new.isalpha() or new.isdigit():
            flash("Use at least 10 characters with a mix of letters and numbers.", "danger")
        elif new != conf:
            flash("The new passwords do not match.", "danger")
        else:
            current_user.set_password(new)
            current_user.must_change_password = False
            audit.log("password_change", "user", current_user.id)
            db.session.commit()
            flash("Password updated.", "success")
            return redirect(next_url or url_for("dashboard.index"))
        if next_url:
            return redirect(next_url)
    return render_template("auth/password.html")


@bp.before_app_request
def force_password_change():
    if current_user.is_authenticated and current_user.must_change_password:
        if request.endpoint not in ("auth.change_password", "auth.logout", "static"):
            return redirect(url_for("auth.change_password"))
