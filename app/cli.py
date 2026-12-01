import os
import random
import shutil
import subprocess
from datetime import date, datetime, time, timedelta
from decimal import Decimal
import click
from sqlalchemy.engine import make_url
from .extensions import db


def register_cli(app):
    @app.cli.command("init-db")
    def init_db():
        """Create tables directly (quick start). Prefer `flask db upgrade` once migrations exist."""
        db.create_all()
        click.echo("Tables created.")

    @app.cli.command("seed")
    @click.option("--employees", default=24, help="Number of sample employees")
    @click.option("--days", default=45, help="Days of mock punches to generate")
    def seed(employees, days):
        """Load default shifts, leave types, holidays, users, sample employees and mock punch data."""
        db.create_all()
        seed_data(employees, days)

    @app.cli.command("backup-db")
    def backup_db():
        """Write a timestamped database backup into ./backups (mysqldump for MySQL, file copy for SQLite)."""
        click.echo(make_backup(app))


def make_backup(app):
    os.makedirs(app.config["BACKUP_DIR"], exist_ok=True)
    url = make_url(app.config["SQLALCHEMY_DATABASE_URI"])
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    if url.get_backend_name() == "sqlite":
        out = os.path.join(app.config["BACKUP_DIR"], f"biopay_{stamp}.db")
        shutil.copy(url.database, out)
        return out
    out = os.path.join(app.config["BACKUP_DIR"], f"biopay_{stamp}.sql")
    env = dict(os.environ, MYSQL_PWD=url.password or "")
    cmd = ["mysqldump", "-h", url.host or "localhost", "-P", str(url.port or 3306), "-u", url.username or "root",
           "--single-transaction", "--routines", url.database]
    with open(out, "w") as fh:
        res = subprocess.run(cmd, stdout=fh, stderr=subprocess.PIPE, env=env, text=True)
    if res.returncode != 0:
        os.remove(out)
        raise click.ClickException(f"mysqldump failed: {res.stderr.strip()} (is mysqldump installed and on PATH?)")
    return out


def seed_data(n_emp=24, days=45):
    from .models import (User, Department, Shift, Employee, SalaryComponent, BiometricDevice, LeaveType, Holiday)
    from .services import biometric_sync, attendance_engine
    if User.query.first():
        click.echo("Database already seeded - skipping.")
        return
    day = Shift(name="General (9:00-18:00)", start_time=time(9, 0), end_time=time(18, 0), grace_minutes=10,
                half_day_hours=4, full_day_hours=7, overtime_after_minutes=30, weekly_off="6")
    night = Shift(name="Night (22:00-06:00)", start_time=time(22, 0), end_time=time(6, 0), grace_minutes=10,
                  half_day_hours=4, full_day_hours=6.5, overtime_after_minutes=30, weekly_off="6")
    db.session.add_all([day, night])
    depts = [Department(name=n, code=c) for n, c in [("Engineering", "ENG"), ("Human Resources", "HR"), ("Finance", "FIN"),
                                                    ("Sales", "SAL"), ("Operations", "OPS")]]
    db.session.add_all(depts)
    db.session.add_all([LeaveType(name="Casual Leave", code="CL", is_paid=True, annual_quota=Decimal("12")),
                        LeaveType(name="Sick Leave", code="SL", is_paid=True, annual_quota=Decimal("10")),
                        LeaveType(name="Paid Leave", code="PL", is_paid=True, annual_quota=Decimal("15")),
                        LeaveType(name="Unpaid Leave", code="UL", is_paid=False, annual_quota=None)])
    y = date.today().year
    for d, nm in [(date(y, 1, 1), "New Year's Day"), (date(y, 1, 26), "Republic Day"), (date(y, 8, 15), "Independence Day"),
                  (date(y, 10, 2), "Gandhi Jayanti"), (date(y, 12, 25), "Christmas Day")]:
        db.session.add(Holiday(date=d, name=nm))
    dev = BiometricDevice(name="Main Gate (Mock)", manufacturer="Mock", model_number="SIMULATOR-1",
                          connection_type="mock", sync_interval_minutes=15)
    db.session.add(dev)
    db.session.flush()

    rnd = random.Random(7)
    first = ["Aarav", "Diya", "Vivaan", "Anaya", "Aditya", "Isha", "Rohan", "Meera", "Karan", "Sneha", "Arjun", "Priya",
             "Rahul", "Neha", "Vikram", "Pooja", "Amit", "Kavya", "Sanjay", "Riya", "Manish", "Tanvi", "Deepak", "Nisha",
             "Harsh", "Simran", "Yash", "Anjali"]
    last = ["Sharma", "Verma", "Gupta", "Singh", "Mishra", "Yadav", "Pandey", "Srivastava", "Khan", "Tiwari"]
    titles = {"Engineering": ["Software Engineer", "QA Engineer", "Tech Lead"], "Human Resources": ["HR Executive"],
              "Finance": ["Accountant", "Finance Analyst"], "Sales": ["Sales Executive", "Account Manager"],
              "Operations": ["Operations Associate", "Supervisor"]}
    emps = []
    for i in range(n_emp):
        d = depts[i % len(depts)]
        name = f"{first[i % len(first)]} {last[(i * 3) % len(last)]}"
        basic = Decimal(rnd.choice([18000, 22000, 26000, 30000, 38000, 45000]))
        e = Employee(employee_code=f"EMP{1001 + i}", full_name=name, email=f"{name.lower().replace(' ', '.')}{i}@example.com",
                     phone=f"98{rnd.randint(10000000, 99999999)}", department=d, designation=rnd.choice(titles[d.name]),
                     joining_date=date.today() - timedelta(days=rnd.randint(120, 900)), status="active",
                     shift=night if (i == n_emp - 1) else day, device_employee_id=str(101 + i),
                     address="Lucknow, Uttar Pradesh")
        e.salaries.append(SalaryComponent(effective_from=e.joining_date, basic=basic, hra=(basic * Decimal("0.4")).quantize(Decimal("1")),
                                          allowances=Decimal(rnd.choice([2000, 3000, 4000])), pf_applicable=True))
        db.session.add(e)
        emps.append(e)
    db.session.flush()
    for e in emps[1:]:
        e.manager_id = emps[0].id

    su = User(username="admin", full_name="System Administrator", email="admin@example.com", role="super_admin")
    su.set_password("Admin@12345")
    hr = User(username="hr", full_name="Hema Rao (HR)", email="hr@example.com", role="hr_admin")
    hr.set_password("Hr@12345")
    db.session.add_all([su, hr])
    for e in emps[:3]:
        u = User(username=e.employee_code.lower(), full_name=e.full_name, email=e.email, role="employee", employee_id=e.id)
        u.set_password("Employee@123")
        db.session.add(u)
    for e in emps:
        biometric_sync.sync_employee_mappings(e)
    db.session.commit()

    sync, _, _ = biometric_sync.run_sync(dev)
    start = date.today() - timedelta(days=days)
    attendance_engine.process_range(start, date.today())
    db.session.commit()
    click.echo(f"Seeded {n_emp} employees, {sync.inserted} mock punches.")
    click.echo("Logins -> admin / Admin@12345 | hr / Hr@12345 | emp1001 / Employee@123  (change these immediately)")
