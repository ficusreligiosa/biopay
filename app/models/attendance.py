from datetime import datetime
from ..extensions import db

STATUS_LABELS = {
    "present": "Present", "half_day": "Half day", "absent": "Absent", "leave": "On leave",
    "holiday": "Holiday", "weekly_off": "Weekly off", "missing_punch": "Missing punch", "pending": "Pending",
}


class DailyAttendance(db.Model):
    """Calculated result for one employee-day; re-derivable from attendance_logs unless manually overridden."""
    __tablename__ = "daily_attendance"
    id = db.Column(db.Integer, primary_key=True)
    employee_id = db.Column(db.Integer, db.ForeignKey("employees.id"), nullable=False)
    date = db.Column(db.Date, nullable=False)
    shift_id = db.Column(db.Integer, db.ForeignKey("shifts.id"))
    first_in = db.Column(db.DateTime)
    last_out = db.Column(db.DateTime)
    punch_count = db.Column(db.Integer, nullable=False, default=0)
    worked_minutes = db.Column(db.Integer, nullable=False, default=0)
    late_minutes = db.Column(db.Integer, nullable=False, default=0)
    early_minutes = db.Column(db.Integer, nullable=False, default=0)
    overtime_minutes = db.Column(db.Integer, nullable=False, default=0)
    status = db.Column(db.String(20), nullable=False, default="pending")
    is_late = db.Column(db.Boolean, nullable=False, default=False)
    is_early_departure = db.Column(db.Boolean, nullable=False, default=False)
    missing_punch = db.Column(db.Boolean, nullable=False, default=False)
    worked_on_off_day = db.Column(db.Boolean, nullable=False, default=False)
    leave_request_id = db.Column(db.Integer, db.ForeignKey("leave_requests.id"))
    leave_paid = db.Column(db.Boolean)
    manual_override = db.Column(db.Boolean, nullable=False, default=False)
    remarks = db.Column(db.String(255))
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now, nullable=False)
    employee = db.relationship("Employee")
    shift = db.relationship("Shift")
    __table_args__ = (
        db.UniqueConstraint("employee_id", "date", name="uq_daily_emp_date"),
        db.Index("ix_daily_date_status", "date", "status"),
    )

    @property
    def status_label(self):
        return STATUS_LABELS.get(self.status, self.status)

    @property
    def worked_hours(self):
        return round(self.worked_minutes / 60, 2)
