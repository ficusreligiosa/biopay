"""Synchronise punches from any adapter into attendance_logs (raw, append-only)."""
from datetime import datetime, timedelta
from sqlalchemy import func
from ..extensions import db
from ..biometric import get_adapter, DeviceConnectionError
from ..models import (BiometricDevice, DeviceEmployeeMapping, AttendanceLog, DeviceSyncLog, Employee)
from . import audit


def mapping_for_device(device):
    """device_user_id -> employee_id, from explicit mappings with Employee.device_employee_id as fallback."""
    m = {r.device_user_id: r.employee_id for r in DeviceEmployeeMapping.query.filter_by(device_id=device.id)}
    for e in Employee.query.filter(Employee.device_employee_id.isnot(None)):
        m.setdefault(str(e.device_employee_id), e.id)
    return m


def sync_employee_mappings(employee):
    """Keep device_employee_mappings aligned with the employee's Device Employee ID (for every device)."""
    uid = (employee.device_employee_id or "").strip()
    with db.session.no_autoflush:
        devices = BiometricDevice.query.all()
    for dev in devices:
        with db.session.no_autoflush:
            existing = DeviceEmployeeMapping.query.filter_by(device_id=dev.id, employee_id=employee.id).first()
        if not uid:
            if existing:
                db.session.delete(existing)
            continue
        if existing:
            existing.device_user_id = uid
        else:
            with db.session.no_autoflush:
                clash = DeviceEmployeeMapping.query.filter_by(device_id=dev.id, device_user_id=uid).first()
            if clash is None:
                db.session.add(DeviceEmployeeMapping(device_id=dev.id, device_user_id=uid, employee_id=employee.id))


def resolve_unmapped_logs():
    """Attach employee_id to raw logs whose device user ID became mapped later. Returns rows updated."""
    n = 0
    for dev in BiometricDevice.query.all():
        mp = mapping_for_device(dev)
        rows = AttendanceLog.query.filter_by(device_id=dev.id, employee_id=None).all()
        for r in rows:
            eid = mp.get(r.device_user_id)
            if eid:
                r.employee_id = eid
                n += 1
    return n


def run_sync(device, adapter_key=None, **adapter_options):
    """Fetch, de-duplicate and store punches. Returns (DeviceSyncLog, touched_employee_ids, touched_dates)."""
    sync = DeviceSyncLog(device_id=device.id)
    db.session.add(sync)
    db.session.flush()
    touched_emp, touched_dates = set(), set()
    try:
        mp = mapping_for_device(device)
        opts = dict(adapter_options)
        opts.setdefault("device_user_ids", list(mp.keys()))
        night_emp = {e.id for e in Employee.query.all() if e.shift and e.shift.crosses_midnight}
        opts.setdefault("night_user_ids", [u for u, eid in mp.items() if eid in night_emp])  # used by the mock only
        adapter = get_adapter(device, key=adapter_key, **opts)
        since = None
        if adapter.supports_pull:
            last = db.session.query(func.max(AttendanceLog.punch_time)).filter_by(device_id=device.id).scalar()
            since = (last - timedelta(days=1)) if last else None  # overlap one day; duplicates are rejected below
        records = list(adapter.fetch_logs(since))
        sync.fetched = len(records)
        existing = set()
        if records:
            lo, hi = min(r.timestamp for r in records), max(r.timestamp for r in records)
            existing = {(r.device_user_id, r.punch_time) for r in
                        db.session.query(AttendanceLog.device_user_id, AttendanceLog.punch_time)
                        .filter(AttendanceLog.device_id == device.id,
                                AttendanceLog.punch_time >= lo, AttendanceLog.punch_time <= hi)}
        seen, ins, dup, unm = set(), 0, 0, 0
        for r in records:
            key = (r.device_user_id, r.timestamp.replace(microsecond=0))
            if key in existing or key in seen:
                dup += 1
                continue
            seen.add(key)
            eid = mp.get(r.device_user_id)
            if eid is None:
                unm += 1
            else:
                touched_emp.add(eid)
                touched_dates.add(r.timestamp.date())
            db.session.add(AttendanceLog(device_id=device.id, device_user_id=r.device_user_id, employee_id=eid,
                                         punch_time=key[1], direction=r.direction,
                                         source="import" if not adapter.supports_pull else "device"))
            ins += 1
        sync.inserted, sync.duplicates, sync.unmapped = ins, dup, unm
        sync.status = "success"
        skipped = getattr(adapter, "skipped_rows", 0)
        sync.message = f"{ins} new, {dup} duplicates ignored, {unm} unmapped" + (f", {skipped} unreadable rows skipped" if skipped else "")
        device.status, device.last_error, device.last_sync_at = "online", None, datetime.now()
    except DeviceConnectionError as exc:
        sync.status, sync.message = "failed", str(exc)
        device.status, device.last_error = "error", str(exc)
    except Exception as exc:  # never let one device break the scheduler or the request
        sync.status, sync.message = "failed", f"Unexpected error: {exc}"
        device.status, device.last_error = "error", str(exc)
    sync.finished_at = datetime.now()
    audit.log("sync", "device", device.id, sync.message)
    db.session.commit()
    return sync, touched_emp, touched_dates
