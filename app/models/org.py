from datetime import datetime, date, time
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from ..extensions import db

ROLE_SUPER = "super_admin"
ROLE_HR = "hr_admin"
ROLE_EMP = "employee"
ROLE_LABELS = {ROLE_SUPER: "Super Admin", ROLE_HR: "HR Admin", ROLE_EMP: "Employee"}


class Department(db.Model):
    __tablename__ = "departments"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), unique=True, nullable=False)
    code = db.Column(db.String(20), unique=True)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.now, nullable=False)
    employees = db.relationship("Employee", back_populates="department")


class Shift(db.Model):
    __tablename__ = "shifts"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), unique=True, nullable=False)
    start_time = db.Column(db.Time, nullable=False, default=time(9, 0))
    end_time = db.Column(db.Time, nullable=False, default=time(18, 0))  # end <= start means the shift crosses midnight
    grace_minutes = db.Column(db.Integer, nullable=False, default=10)
    half_day_hours = db.Column(db.Numeric(4, 2), nullable=False, default=4)
    full_day_hours = db.Column(db.Numeric(4, 2), nullable=False, default=7)
    overtime_after_minutes = db.Column(db.Integer, nullable=False, default=30)
    weekly_off = db.Column(db.String(20), nullable=False, default="6")  # comma list, Monday=0 ... Sunday=6
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.now, nullable=False)

    @property
    def off_days(self):
        return {int(x) for x in (self.weekly_off or "").split(",") if x.strip().isdigit()}

    @property
    def crosses_midnight(self):
        return self.end_time <= self.start_time


class Employee(db.Model):
    __tablename__ = "employees"
    id = db.Column(db.Integer, primary_key=True)
    employee_code = db.Column(db.String(30), unique=True, nullable=False)
    full_name = db.Column(db.String(120), nullable=False, index=True)
    email = db.Column(db.String(120), unique=True, nullable=False)
    phone = db.Column(db.String(30))
    department_id = db.Column(db.Integer, db.ForeignKey("departments.id"), index=True)
    designation = db.Column(db.String(80))
    date_of_birth = db.Column(db.Date)
    joining_date = db.Column(db.Date, nullable=False, default=date.today)
    status = db.Column(db.String(20), nullable=False, default="active", index=True)  # active | probation | inactive
    shift_id = db.Column(db.Integer, db.ForeignKey("shifts.id"))
    device_employee_id = db.Column(db.String(30), index=True)
    manager_id = db.Column(db.Integer, db.ForeignKey("employees.id"))
    address = db.Column(db.Text)
    photo = db.Column(db.String(200))
    created_at = db.Column(db.DateTime, default=datetime.now, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now, nullable=False)

    department = db.relationship("Department", back_populates="employees")
    shift = db.relationship("Shift")
    manager = db.relationship("Employee", remote_side=[id])
    salaries = db.relationship("SalaryComponent", back_populates="employee",
                               order_by="SalaryComponent.effective_from.desc()", cascade="all, delete-orphan")

    @property
    def is_payable(self):
        return self.status in ("active", "probation")

    def salary_on(self, d):
        for s in self.salaries:
            if s.effective_from <= d:
                return s
        return None

    @property
    def current_salary(self):
        return self.salary_on(date.today()) or (self.salaries[0] if self.salaries else None)


class SalaryComponent(db.Model):
    """Monthly salary structure, versioned by effective date so history is kept."""
    __tablename__ = "salary_components"
    id = db.Column(db.Integer, primary_key=True)
    employee_id = db.Column(db.Integer, db.ForeignKey("employees.id"), nullable=False, index=True)
    effective_from = db.Column(db.Date, nullable=False, default=date.today)
    basic = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    hra = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    allowances = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    other_deductions = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    pf_applicable = db.Column(db.Boolean, nullable=False, default=True)
    created_by = db.Column(db.Integer, db.ForeignKey("users.id"))
    created_at = db.Column(db.DateTime, default=datetime.now, nullable=False)
    employee = db.relationship("Employee", back_populates="salaries")
    __table_args__ = (db.UniqueConstraint("employee_id", "effective_from", name="uq_salary_emp_date"),)

    @property
    def monthly_total(self):
        return (self.basic or 0) + (self.hra or 0) + (self.allowances or 0)


class User(UserMixin, db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(60), unique=True, nullable=False)
    full_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(120), unique=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default=ROLE_EMP, index=True)
    employee_id = db.Column(db.Integer, db.ForeignKey("employees.id"), unique=True)
    is_enabled = db.Column("is_active", db.Boolean, nullable=False, default=True)
    must_change_password = db.Column(db.Boolean, nullable=False, default=False)
    failed_logins = db.Column(db.Integer, nullable=False, default=0)
    locked_until = db.Column(db.DateTime)
    last_login = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=datetime.now, nullable=False)
    employee = db.relationship("Employee", foreign_keys=[employee_id])

    @property
    def is_active(self):  # Flask-Login hook
        return self.is_enabled

    def set_password(self, pw):
        self.password_hash = generate_password_hash(pw)

    def check_password(self, pw):
        return check_password_hash(self.password_hash, pw)

    @property
    def is_super(self):
        return self.role == ROLE_SUPER

    @property
    def is_hr(self):
        return self.role in (ROLE_SUPER, ROLE_HR)

    @property
    def role_label(self):
        return ROLE_LABELS.get(self.role, self.role)
