"""Run with:  pytest -q   (uses an in-memory SQLite database; no MySQL needed)."""
from datetime import date, datetime, time, timedelta
from decimal import Decimal
import pytest
from app import create_app
from app.cli import seed_data
from app.extensions import db
from app.models import Shift, DailyAttendance, AttendanceLog, Payroll, Employee
from app.services import attendance_engine as eng, biometric_sync, payroll_service as ps
from config import TestConfig


@pytest.fixture(scope="module")
def app():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
        seed_data(8, 40)
    return app


@pytest.fixture
def ctx(app):
    """Per-test app context for database tests. HTTP tests must NOT use it (Flask-Login caches the user in g)."""
    with app.app_context():
        yield


def shift(**kw):
    base = dict(id=1, name="S", start_time=time(9, 0), end_time=time(18, 0), grace_minutes=10, half_day_hours=4,
                full_day_hours=7, overtime_after_minutes=30, weekly_off="6")
    base.update(kw)
    return Shift(**base)


D = date(2026, 11, 18)  # a Wednesday
NOW = datetime(2026, 11, 27, 12, 0)
at = lambda h, m=0, day=D: datetime.combine(day, time(h, m))


def day(punches, **kw):
    return eng.compute_day(shift(), kw.pop("d", D), punches, kw.pop("holiday", None), kw.pop("leave", None), NOW, 2, 5)


def test_on_time_full_day():
    r = day([at(9, 0), at(18, 5)])
    assert r["status"] == "present" and not r["is_late"] and r["worked_minutes"] == 545


def test_grace_period_boundary():
    assert not day([at(9, 10), at(18, 0)])["is_late"]
    assert day([at(9, 11), at(18, 0)])["is_late"]


def test_half_day_and_short_day():
    assert day([at(9, 0), at(13, 30)])["status"] == "half_day"
    assert day([at(9, 0), at(11, 0)])["status"] == "absent"


def test_duplicate_punches_collapse():
    r = day([at(9, 0), at(9, 1), at(18, 0)])
    assert r["punch_count"] == 2 and r["status"] == "present"


def test_missing_checkout_is_flagged_not_absent():
    r = day([at(9, 0)])
    assert r["status"] == "missing_punch" and r["missing_punch"]


def test_overtime_after_threshold():
    assert day([at(9, 0), at(20, 0)])["overtime_minutes"] == 120
    assert day([at(9, 0), at(18, 20)])["overtime_minutes"] == 0


def test_weekend_work_counts_as_overtime():
    sunday = date(2026, 11, 22)
    r = day([at(10, 0, sunday), at(14, 0, sunday)], d=sunday)
    assert r["status"] == "weekly_off" and r["worked_on_off_day"] and r["overtime_minutes"] == 240


def test_night_shift_crosses_midnight():
    s = shift(start_time=time(22, 0), end_time=time(6, 0), full_day_hours=7)
    r = eng.compute_day(s, D, [at(21, 55), at(6, 5, D + timedelta(days=1))], None, None, NOW, 2, 5)
    assert r["status"] == "present" and r["worked_minutes"] == 490 and not r["is_late"]


def test_future_unfinished_day_is_pending_not_absent():
    today = NOW.date()
    r = eng.compute_day(shift(), today, [], None, None, NOW.replace(hour=8), 2, 5)
    assert r["status"] == "pending"


def test_reprocessing_never_touches_raw_logs(ctx):
    n = AttendanceLog.query.count()
    eng.process_range(date.today() - timedelta(days=30), date.today())
    db.session.commit()
    assert AttendanceLog.query.count() == n


def test_resync_is_idempotent(ctx):
    from app.models import BiometricDevice
    dev = BiometricDevice.query.first()
    n = AttendanceLog.query.count()
    log, _, _ = biometric_sync.run_sync(dev)
    assert log.inserted == 0 and AttendanceLog.query.count() == n


def test_payroll_unpaid_deduction_matches_formula(ctx):
    today = date.today()
    e = Employee.query.filter_by(employee_code="EMP1002").first()
    v, _ = ps.calculate_item(e, today.year, today.month)
    s = e.salary_on(date(today.year, today.month, 28))
    import calendar
    days = calendar.monthrange(today.year, today.month)[1]
    expect = ((s.basic + s.hra + s.allowances) / days * v["unpaid_days"]).quantize(Decimal("0.01"))
    assert v["unpaid_leave_deduction"] == expect
    assert v["net_salary"] == v["gross_salary"] - v["total_deductions"]


def login(app, u, p):
    c = app.test_client()
    assert c.post("/login", data={"username": u, "password": p}).status_code == 302
    return c


def test_employee_cannot_reach_hr_or_salary_pages(app):
    c = login(app, "emp1001", "Employee@123")
    for url in ("/employees/", "/payroll/", "/reports/", "/devices/", "/audit", "/api/dashboard"):
        assert c.get(url).status_code == 403
    assert c.get("/me/").status_code == 200


def test_only_super_admin_manages_users(app):
    assert login(app, "hr", "Hr@12345").get("/users").status_code == 403
    assert login(app, "admin", "Admin@12345").get("/users").status_code == 200


def test_dynamic_sidebar_brand_by_role(app):
    assert b"BioPay Admin" in login(app, "admin", "Admin@12345").get("/").data
    assert b"BioPay HR" in login(app, "hr", "Hr@12345").get("/").data
    emp_html = login(app, "emp1001", "Employee@123").get("/me/").data
    with app.app_context():
        emp = Employee.query.filter_by(employee_code="EMP1001").first()
        first_name = emp.full_name.strip().split()[0].encode()
    assert b"BioPay " + first_name in emp_html


def test_anonymous_redirected_to_login(app):
    r = app.test_client().get("/employees/")
    assert r.status_code == 302 and "/login" in r.headers["Location"]


def test_employee_web_punch_flow(app, monkeypatch):
    import app.routes.me as me_mod

    class MorningDT(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 2, 9, 0, 0)  # On-time morning punch

    monkeypatch.setattr(me_mod, "datetime", MorningDT)
    c = login(app, "emp1001", "Employee@123")
    r = c.get("/me/")
    assert r.status_code == 200
    res = c.post("/me/punch", data={"action": "in"}, follow_redirects=True)
    assert res.status_code == 200
    assert b"successfully recorded" in res.data or b"Clocked In" in res.data


def test_employee_default_password_and_change_flow(app):
    hr_c = login(app, "hr", "Hr@12345")
    res = hr_c.post("/employees/new", data={
        "employee_code": "EMP9901",
        "full_name": "Rohan Kumar",
        "email": "rohan.kumar@example.com",
        "date_of_birth": "1998-07-15",
        "joining_date": "2026-11-01",
        "create_login": "on",
    }, follow_redirects=True)
    assert res.status_code == 200
    assert b"roha1998" in res.data

    emp_c = login(app, "emp9901", "roha1998")
    # First login forces password change
    r = emp_c.get("/me/")
    assert r.status_code == 302 and "/account/password" in r.headers["Location"]

    chg = emp_c.post("/account/password", data={
        "current": "roha1998",
        "new": "RohanNewPass123",
        "confirm": "RohanNewPass123",
    }, follow_redirects=True)
    assert chg.status_code == 200
    assert emp_c.get("/me/").status_code == 200

    # Can log in with the new password afterwards
    emp_c2 = login(app, "emp9901", "RohanNewPass123")
    assert emp_c2.get("/me/").status_code == 200


def test_geofence_restricts_web_punch(app, monkeypatch):
    import app.routes.me as me_mod

    class MorningDT(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 2, 9, 2, 0)

    monkeypatch.setattr(me_mod, "datetime", MorningDT)
    hr_c = login(app, "hr", "Hr@12345")
    # Set office location (e.g., Connaught Place, New Delhi) with 100m radius
    r = hr_c.post("/settings/location", data={
        "geofence_enabled": "on",
        "office_location_name": "HQ Building",
        "office_latitude": "28.631500",
        "office_longitude": "77.216700",
        "office_radius_meters": "100",
    }, follow_redirects=True)
    assert r.status_code == 200
    assert b"Office location settings saved" in r.data

    emp_c = login(app, "emp1002", "Employee@123")
    # Missing GPS coordinates -> rejected
    r_missing = emp_c.post("/me/punch", data={"action": "in"}, follow_redirects=True)
    assert b"Location access is required" in r_missing.data

    # ~1.9 km away -> rejected
    r_far = emp_c.post("/me/punch", data={
        "action": "in",
        "latitude": "28.613900",
        "longitude": "77.209000",
    }, follow_redirects=True)
    assert b"Punch rejected" in r_far.data

    # ~18m away -> accepted
    r_ok = emp_c.post("/me/punch", data={
        "action": "in",
        "latitude": "28.631650",
        "longitude": "77.216750",
    }, follow_redirects=True)
    assert b"Location verified" in r_ok.data

    # Turn geofence back off so other tests are unaffected
    hr_c.post("/settings/location", data={
        "office_location_name": "HQ Building",
        "office_latitude": "28.631500",
        "office_longitude": "77.216700",
        "office_radius_meters": "100",
    })


def test_early_punch_out_requires_reason(app, monkeypatch):
    import app.routes.me as me_mod
    from app.models import DailyAttendance

    class FixedDT(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 2, 15, 30, 0)  # 3:30 PM on a Wednesday (before 6 PM)

    monkeypatch.setattr(me_mod, "datetime", FixedDT)
    emp_c = login(app, "emp1003", "Employee@123")
    with app.app_context():
        emp = Employee.query.filter_by(employee_code="EMP1003").first()
        # Seed an earlier punch-in at 9:00 AM on Dec 2
        db.session.add(AttendanceLog(device_id=1, device_user_id="EMP1003", employee_id=emp.id,
                                     punch_time=datetime(2026, 12, 2, 9, 0), direction="in", source="web"))
        db.session.commit()

    # Early punch out without reason -> rejected
    r_no_reason = emp_c.post("/me/punch", data={"action": "out"}, follow_redirects=True)
    assert b"provide a reason" in r_no_reason.data

    # Early punch out with reason -> accepted and saved into remarks
    r_ok = emp_c.post("/me/punch", data={"action": "out", "early_reason": "Doctor appointment"}, follow_redirects=True)
    assert b"successfully recorded" in r_ok.data
    with app.app_context():
        emp = Employee.query.filter_by(employee_code="EMP1003").first()
        da = DailyAttendance.query.filter_by(employee_id=emp.id, date=date(2026, 12, 2)).first()
        assert da is not None and "Doctor appointment" in (da.remarks or "")

    for flt in ("present", "late", "absent"):
        assert emp_c.get(f"/me/attendance?filter={flt}").status_code == 200
    nov_html = emp_c.get("/me/attendance?month=11&year=2026").data
    assert b'<option value="11" selected>' in nov_html


def test_profile_and_home_cleanup(app):
    emp_c = login(app, "emp1001", "Employee@123")
    home_html = emp_c.get("/me/").data
    assert b"Here is your month so far" not in home_html
    assert b"No limit" not in home_html
    assert b"left of 12" not in home_html
    assert b"of 1" in home_html
    assert b"Good morning" in home_html or b"Good afternoon" in home_html or b"Good evening" in home_html
    assert b"/account/password" not in home_html.split(b'<header class="topbar">')[1].split(b"</header>")[0]

    prof = emp_c.get("/me/profile")
    assert prof.status_code == 200
    assert b"Employee details" in prof.data and b"Change password" in prof.data
    assert b"EMP1001" in prof.data

    hr_prof = login(app, "hr", "Hr@12345").get("/account/profile")
    assert hr_prof.status_code == 200 and b"Account details" in hr_prof.data


def test_late_punch_in_requires_reason(app, monkeypatch):
    import app.routes.me as me_mod
    from app.models import DailyAttendance

    class LateDT(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 3, 10, 45, 0)  # 10:45 AM on Thursday (after 9:10 AM grace)

    monkeypatch.setattr(me_mod, "datetime", LateDT)
    emp_c = login(app, "emp1001", "Employee@123")

    # Late punch-in without reason -> rejected
    r_no = emp_c.post("/me/punch", data={"action": "in"}, follow_redirects=True)
    assert b"late punch-in" in r_no.data

    # Late punch-in with reason -> accepted and saved into remarks
    r_ok = emp_c.post("/me/punch", data={"action": "in", "punch_reason": "Metro delay"}, follow_redirects=True)
    assert b"successfully recorded" in r_ok.data
    with app.app_context():
        emp = Employee.query.filter_by(employee_code="EMP1001").first()
        da = DailyAttendance.query.filter_by(employee_id=emp.id, date=date(2026, 12, 3)).first()
        assert da is not None and "Metro delay" in (da.remarks or "")

