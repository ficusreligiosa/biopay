import math
import os
import re
import secrets
import string
import uuid
from datetime import date, datetime
from functools import wraps
from flask import abort, current_app, flash, redirect, request, url_for
from flask_login import current_user
from werkzeug.utils import secure_filename

ALLOWED_IMG = {"png", "jpg", "jpeg", "webp"}


def roles_required(*roles):
    def deco(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            if not current_user.is_authenticated:
                return current_app.login_manager.unauthorized()
            if current_user.role not in roles:
                abort(403)
            return fn(*a, **kw)
        return wrapper
    return deco


hr_required = roles_required("super_admin", "hr_admin")
super_required = roles_required("super_admin")


def temp_password(n=10):
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(n))


def default_employee_password(full_name, dob):
    """Build default password from first 4 letters of name (lowercase) + 4-digit birth year."""
    letters = re.sub(r"[^a-zA-Z]", "", full_name or "").lower()
    prefix = letters[:4]
    year = f"{dob.year:04d}" if dob else ""
    if prefix and year:
        return f"{prefix}{year}"
    return temp_password()


def parse_date(s, default=None):
    if not s:
        return default
    if isinstance(s, date):
        return s
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(str(s).strip(), fmt).date()
        except ValueError:
            pass
    return default


def parse_decimal(s, default=0):
    from decimal import Decimal, InvalidOperation
    try:
        v = Decimal(str(s).replace(",", "").strip() or default)
        return v if v >= 0 else Decimal(default)
    except (InvalidOperation, ValueError):
        return Decimal(default)


def valid_email(s):
    return bool(re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", s or ""))


def save_photo(file):
    if not file or not file.filename:
        return None
    ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
    if ext not in ALLOWED_IMG:
        raise ValueError("Profile photo must be a PNG, JPG or WebP image.")
    name = f"{uuid.uuid4().hex}.{ext}"
    file.save(os.path.join(current_app.config["UPLOAD_FOLDER"], secure_filename(name)))
    return name


def month_arg(default=None):
    today = date.today()
    try:
        y, m = int(request.args.get("year", today.year)), int(request.args.get("month", today.month))
        if not (1 <= m <= 12 and 2000 <= y <= 2100):
            raise ValueError
    except ValueError:
        y, m = today.year, today.month
    return y, m


def money(v):
    from .services import settings as cfg
    try:
        return f"{cfg.get('currency_symbol')}{float(v or 0):,.2f}"
    except (TypeError, ValueError):
        return "-"


def haversine_meters(lat1, lon1, lat2, lon2):
    """Great-circle distance in meters between two (lat, lon) coordinates."""
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))
