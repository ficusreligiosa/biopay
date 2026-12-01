from datetime import datetime
from ..extensions import db


class Payroll(db.Model):
    __tablename__ = "payroll"
    id = db.Column(db.Integer, primary_key=True)
    year = db.Column(db.Integer, nullable=False)
    month = db.Column(db.Integer, nullable=False)
    status = db.Column(db.String(20), nullable=False, default="draft")  # draft | approved (approved = locked)
    policy_snapshot = db.Column(db.Text)
    total_gross = db.Column(db.Numeric(14, 2), nullable=False, default=0)
    total_deductions = db.Column(db.Numeric(14, 2), nullable=False, default=0)
    total_net = db.Column(db.Numeric(14, 2), nullable=False, default=0)
    generated_by = db.Column(db.Integer, db.ForeignKey("users.id"))
    generated_at = db.Column(db.DateTime, default=datetime.now)
    approved_by = db.Column(db.Integer, db.ForeignKey("users.id"))
    approved_at = db.Column(db.DateTime)
    items = db.relationship("PayrollItem", back_populates="payroll", cascade="all, delete-orphan",
                            order_by="PayrollItem.id")
    approver = db.relationship("User", foreign_keys=[approved_by])
    __table_args__ = (db.UniqueConstraint("year", "month", name="uq_payroll_period"),)

    @property
    def locked(self):
        return self.status == "approved"

    @property
    def period_label(self):
        return datetime(self.year, self.month, 1).strftime("%B %Y")


class PayrollItem(db.Model):
    __tablename__ = "payroll_items"
    id = db.Column(db.Integer, primary_key=True)
    payroll_id = db.Column(db.Integer, db.ForeignKey("payroll.id"), nullable=False)
    employee_id = db.Column(db.Integer, db.ForeignKey("employees.id"), nullable=False, index=True)
    payroll_days = db.Column(db.Integer, nullable=False, default=0)
    present_days = db.Column(db.Numeric(5, 1), nullable=False, default=0)
    half_days = db.Column(db.Numeric(5, 1), nullable=False, default=0)
    absent_days = db.Column(db.Numeric(5, 1), nullable=False, default=0)
    paid_leave_days = db.Column(db.Numeric(5, 1), nullable=False, default=0)
    unpaid_leave_days = db.Column(db.Numeric(5, 1), nullable=False, default=0)
    unpaid_days = db.Column(db.Numeric(5, 1), nullable=False, default=0)
    overtime_hours = db.Column(db.Numeric(7, 2), nullable=False, default=0)
    basic = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    hra = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    allowances = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    overtime_pay = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    incentives = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    bonuses = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    gross_salary = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    pf = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    professional_tax = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    other_deductions = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    unpaid_leave_deduction = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    total_deductions = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    net_salary = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    warnings = db.Column(db.Text)
    payroll = db.relationship("Payroll", back_populates="items")
    employee = db.relationship("Employee")
    __table_args__ = (db.UniqueConstraint("payroll_id", "employee_id", name="uq_item_payroll_emp"),)

    @property
    def extra_other_deductions(self):
        from datetime import date
        from decimal import Decimal
        sal = self.employee.salary_on(date(self.payroll.year, self.payroll.month, 28))
        base_other = (sal.other_deductions if sal else Decimal("0")) or Decimal("0")
        return max(Decimal("0"), (self.other_deductions or Decimal("0")) - Decimal(str(base_other)))
