from datetime import datetime
from ..extensions import db


class LeaveType(db.Model):
    __tablename__ = "leave_types"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(60), unique=True, nullable=False)
    code = db.Column(db.String(10), unique=True, nullable=False)
    is_paid = db.Column(db.Boolean, nullable=False, default=True)
    annual_quota = db.Column(db.Numeric(5, 1))  # NULL = no limit
    is_active = db.Column(db.Boolean, nullable=False, default=True)


class LeaveRequest(db.Model):
    __tablename__ = "leave_requests"
    id = db.Column(db.Integer, primary_key=True)
    employee_id = db.Column(db.Integer, db.ForeignKey("employees.id"), nullable=False, index=True)
    leave_type_id = db.Column(db.Integer, db.ForeignKey("leave_types.id"), nullable=False)
    start_date = db.Column(db.Date, nullable=False)
    end_date = db.Column(db.Date, nullable=False)
    days = db.Column(db.Numeric(5, 1), nullable=False)  # working days only
    reason = db.Column(db.String(500))
    status = db.Column(db.String(20), nullable=False, default="pending", index=True)
    reviewed_by = db.Column(db.Integer, db.ForeignKey("users.id"))
    reviewed_at = db.Column(db.DateTime)
    review_note = db.Column(db.String(300))
    created_at = db.Column(db.DateTime, default=datetime.now, nullable=False)
    employee = db.relationship("Employee")
    leave_type = db.relationship("LeaveType")
    __table_args__ = (db.Index("ix_leave_emp_dates", "employee_id", "start_date", "end_date"),)


class Holiday(db.Model):
    __tablename__ = "holidays"
    id = db.Column(db.Integer, primary_key=True)
    date = db.Column(db.Date, unique=True, nullable=False)
    name = db.Column(db.String(100), nullable=False)
