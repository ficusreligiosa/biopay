"""Key/value application settings with typed defaults. All payroll policy lives here, not in code."""
import json
from decimal import Decimal
from ..extensions import db
from ..models import Setting

DEFAULTS = {
    "company_name": "BioPay",
    "company_address": "",
    "currency_symbol": "₹",
    "currency_code": "INR",
    # Payroll policy -------------------------------------------------------------
    "payroll_day_basis": "calendar",      # calendar | fixed
    "payroll_fixed_days": "26",           # used when basis == fixed
    "deduction_basis": "fixed_pay",       # fixed_pay (basic+hra+allowances) | basic
    "overtime_enabled": "1",
    "overtime_multiplier": "1.5",
    "pf_rate_percent": "12",              # ILLUSTRATIVE - verify against current statutory rules
    "pf_wage_ceiling": "0",               # 0 = no ceiling
    "professional_tax_amount": "200",     # ILLUSTRATIVE flat monthly amount - verify
    "professional_tax_min_gross": "15000",  # apply only when gross >= this
    # Attendance policy ----------------------------------------------------------
    "duplicate_punch_window_minutes": "2",
    "min_session_minutes": "5",           # in/out closer than this = single punch (missing punch)
    # Web punch geofence ---------------------------------------------------------
    "geofence_enabled": "0",
    "office_location_name": "Main Office",
    "office_latitude": "",
    "office_longitude": "",
    "office_radius_meters": "100",
}


def get(key, default=None):
    row = db.session.get(Setting, key)
    if row is not None and row.value is not None:
        return row.value
    return DEFAULTS.get(key, default)


def get_dec(key):
    return Decimal(str(get(key) or 0))


def get_int(key):
    return int(Decimal(str(get(key) or 0)))


def get_bool(key):
    return str(get(key)) in ("1", "true", "True", "on")


def set_value(key, value):
    row = db.session.get(Setting, key)
    if row is None:
        row = Setting(key=key)
        db.session.add(row)
    row.value = str(value)


def all_settings():
    out = dict(DEFAULTS)
    for r in Setting.query.all():
        out[r.key] = r.value
    return out


def policy_snapshot():
    keys = [k for k in DEFAULTS if k.startswith(("payroll_", "deduction_", "overtime_", "pf_", "professional_"))]
    s = all_settings()
    return json.dumps({k: s[k] for k in keys}, sort_keys=True)
