# BioPay HR

Biometric attendance and payroll for office staff. Flask + MySQL + vanilla JS/Chart.js.
Punches come in from a biometric device (mock today, real hardware later), become verified daily
attendance, and verified attendance becomes salary that HR reviews, approves and locks.

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                      # then edit SECRET_KEY and DATABASE_URL
```

### MySQL (intended database)
```sql
CREATE DATABASE biopay CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER 'biopay_user'@'localhost' IDENTIFIED BY 'strong_password';
GRANT ALL ON biopay.* TO 'biopay_user'@'localhost';
```
Put the matching URL in `.env`: `DATABASE_URL=mysql+pymysql://biopay_user:strong_password@localhost:3306/biopay`

> Without `DATABASE_URL` the app falls back to a local SQLite file so you can try it in one minute.
> Use MySQL for anything real.

```bash
flask --app run.py db upgrade        # create tables from migrations
flask --app run.py seed              # shifts, leave types, holidays, users, 24 sample employees, 60 days of MOCK punches
python run.py                        # http://127.0.0.1:5000
```
For production run behind HTTPS with a real WSGI server (e.g. `gunicorn "app:create_app()"`), set a long random
`SECRET_KEY` and `SESSION_COOKIE_SECURE=1`.

**Seeded logins (change immediately):** `admin / Admin@12345` (Super Admin), `hr / Hr@12345` (HR Admin),
`emp1001 / Employee@123` (Employee). New logins you create get a one-time temporary password and must change it.

## What is where
```
app/models/        users, org (departments, shifts, employees, salary), biometric, attendance, leave, payroll, system
app/routes/        one blueprint per module (auth, dashboard, employees, attendance, leaves, payroll, reports, devices, settings, me)
app/services/      attendance_engine, leave_service, payroll_service, biometric_sync, report_service, pdf_service, settings, audit
app/biometric/     base adapter, mock, file_import (CSV/Excel), zkteco (placeholder), registry
app/templates/     Jinja pages          app/static/  css, js, vendored Chart.js / Font Awesome / Inter (no CDN needed)
migrations/        Flask-Migrate        tests/  pytest suite (python -m pytest -q)
```

## How the rules work
**Attendance.** Per employee and day the engine takes raw punches inside the shift window, collapses repeats within
2 minutes, uses first punch as check-in and last as check-out, then decides: late (after grace), early departure,
half day / full day (hours thresholds per shift), overtime (beyond shift end + threshold), weekly off / holiday work
(all worked time counts as overtime), approved leave, absent. Overnight shifts work (end earlier than start).
A single punch on a closed day becomes **Missing punch**: it is never deducted automatically.
Raw punches are append-only; recalculating only rewrites `daily_attendance`. HR corrections need a written reason,
are audited, survive recalculation, and can be undone.

**Payroll.** Gross = basic + HRA + allowances + overtime + incentives + bonuses. Net = gross - (PF + professional tax +
other + unpaid deduction). Per-day amount = pay basis / divisor, where the divisor is calendar days or a fixed number
of days (Settings). Unpaid days = absences + 0.5 x half days + unpaid leave + days before joining.
Flow: generate draft -> review/adjust -> approve (locks the month, employees can then see payslips).
Approval is blocked while any missing-punch day is unverified. Every salary change, adjustment and approval is audited,
and the policy used is snapshotted on the payroll.

> Incentives are included in gross (your formula listed them as a component but omitted them from the sum).

## Connecting a real fingerprint machine
1. Find out the exact manufacturer, model, firmware and whether it speaks a pull protocol (e.g. ZK on port 4370), push/ADMS, or only exports files.
2. If it only exports files, you can use it today: **Devices -> Import CSV / Excel** (needs a user-ID column and a date-time column).
3. For direct connection implement `test_connection()` and `fetch_logs()` in a new adapter in `app/biometric/`, register it in `registry.py`.
   `zkteco.py` documents the integration point and deliberately raises "not implemented".
4. Enrol each person's device ID in their employee record (**Device employee ID**). Unknown IDs are stored and shown under *Unmapped device IDs*.
Only IDs and timestamps are ever read. Fingerprint images/templates are never requested or stored.

## Operations
- Backup: `flask --app run.py backup-db` (mysqldump for MySQL; needs `mysqldump` on PATH) or Settings -> Back up (Super Admin). Schedule it with cron/Task Scheduler.
- Auto-sync: set `ENABLE_SCHEDULER=1` (single worker only). Today it syncs only the mock adapter.
- Audit trail: Settings area -> Audit trail.

## Read this before using real payroll
- **Statutory values are placeholders.** PF 12% and a flat professional tax are *illustrative defaults in Settings*, not
  verified law. Have an accountant confirm every rate, ceiling and rule for your state before approving real payroll.
- The mock device produces simulated punches. No real hardware has been tested.
- Developed and tested on SQLite in an automated environment; the MySQL migration was **not run against a live MySQL server**.
  Run `flask db upgrade` on a test database first.
- Shift thresholds are yours to tune: the sample day shift counts 7h as a full day and 4h as a half day (Shifts & departments).
- Not yet built: half-day leave requests, email notifications, MFA, multi-company, shift rosters that change per day.
