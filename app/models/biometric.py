from datetime import datetime
from ..extensions import db


class BiometricDevice(db.Model):
    __tablename__ = "biometric_devices"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), unique=True, nullable=False)
    manufacturer = db.Column(db.String(80))
    model_number = db.Column(db.String(80))
    ip_address = db.Column(db.String(45))
    port = db.Column(db.Integer)
    connection_type = db.Column(db.String(20), nullable=False, default="mock")  # mock | file_import | zkteco
    sync_interval_minutes = db.Column(db.Integer, nullable=False, default=15)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    status = db.Column(db.String(20), nullable=False, default="unknown")  # unknown | online | offline | error
    last_sync_at = db.Column(db.DateTime)
    last_error = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.now, nullable=False)


class DeviceEmployeeMapping(db.Model):
    __tablename__ = "device_employee_mappings"
    id = db.Column(db.Integer, primary_key=True)
    device_id = db.Column(db.Integer, db.ForeignKey("biometric_devices.id"), nullable=False)
    device_user_id = db.Column(db.String(30), nullable=False)
    employee_id = db.Column(db.Integer, db.ForeignKey("employees.id"), nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=datetime.now, nullable=False)
    device = db.relationship("BiometricDevice")
    employee = db.relationship("Employee")
    __table_args__ = (db.UniqueConstraint("device_id", "device_user_id", name="uq_map_device_user"),)


class AttendanceLog(db.Model):
    """Raw punch events exactly as received. Never modified by attendance recalculation."""
    __tablename__ = "attendance_logs"
    id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), primary_key=True)
    device_id = db.Column(db.Integer, db.ForeignKey("biometric_devices.id"), nullable=False)
    device_user_id = db.Column(db.String(30), nullable=False)
    employee_id = db.Column(db.Integer, db.ForeignKey("employees.id"), index=True)  # NULL until mapped
    punch_time = db.Column(db.DateTime, nullable=False)
    direction = db.Column(db.String(10))
    source = db.Column(db.String(20), nullable=False, default="device")
    note = db.Column(db.String(255))
    created_at = db.Column(db.DateTime, default=datetime.now, nullable=False)
    device = db.relationship("BiometricDevice")
    employee = db.relationship("Employee")
    __table_args__ = (
        db.UniqueConstraint("device_id", "device_user_id", "punch_time", name="uq_log_device_user_time"),
        db.Index("ix_log_emp_time", "employee_id", "punch_time"),
    )


class DeviceSyncLog(db.Model):
    __tablename__ = "device_sync_logs"
    id = db.Column(db.Integer, primary_key=True)
    device_id = db.Column(db.Integer, db.ForeignKey("biometric_devices.id"), nullable=False, index=True)
    started_at = db.Column(db.DateTime, default=datetime.now, nullable=False)
    finished_at = db.Column(db.DateTime)
    status = db.Column(db.String(20), nullable=False, default="running")  # success | failed
    fetched = db.Column(db.Integer, default=0)
    inserted = db.Column(db.Integer, default=0)
    duplicates = db.Column(db.Integer, default=0)
    unmapped = db.Column(db.Integer, default=0)
    message = db.Column(db.Text)
    device = db.relationship("BiometricDevice")
