"""Mock biometric device. Generates realistic, deterministic punch events for the known device user IDs.

Deterministic per (user, date): re-syncing returns identical punches, which exercises duplicate prevention.
Behaviours simulated: on-time / late arrivals, early leavers, overtime, absences, half days, forgotten
check-outs, double-tap duplicates, and occasional weekend work.
"""
import random
from datetime import datetime, timedelta, time, date
from .base import BaseDeviceAdapter, PunchRecord


class MockAdapter(BaseDeviceAdapter):
    key = "mock"
    label = "Mock device (sample data)"

    def test_connection(self):
        return "Mock device is always reachable. No real hardware is connected."

    def _night_punches(self, uid, d):
        """Overnight 22:00-06:00 shift: punches belong to the shift's start date."""
        rnd = random.Random(f"night-{uid}-{d.isoformat()}")
        if d.weekday() == 6 or rnd.random() < 0.06:
            return []
        start = datetime.combine(d, time(22, 0)) + timedelta(minutes=rnd.choice([-20, -8, -3, 0, 4, 7, 25]))
        end = datetime.combine(d + timedelta(days=1), time(6, 0)) + timedelta(minutes=rnd.choice([0, 3, 9, 15, 70]))
        sec = lambda dt: dt + timedelta(seconds=rnd.randint(0, 50))
        out = [sec(start)]
        if rnd.random() > 0.05:
            out.append(sec(end))
        return out

    def _day_punches(self, uid, d):
        if str(uid) in {str(x) for x in (self.options.get("night_user_ids") or [])}:
            return self._night_punches(uid, d)
        rnd = random.Random(f"{uid}-{d.isoformat()}")
        if d.weekday() == 6 and rnd.random() > 0.04:
            return []
        roll = rnd.random()
        if roll < 0.05:
            return []  # absent
        base = datetime.combine(d, time(9, 0))
        arrive = base + timedelta(minutes=rnd.choice([-25, -15, -10, -5, -3, 0, 2, 4, 6, 8]))
        if rnd.random() < 0.16:
            arrive = base + timedelta(minutes=rnd.randint(14, 70))  # late
        depart = datetime.combine(d, time(18, 0)) + timedelta(minutes=rnd.choice([0, 2, 5, 8, 12, 20]))
        if rnd.random() < 0.12:
            depart = datetime.combine(d, time(18, 0)) + timedelta(minutes=rnd.randint(60, 150))  # overtime
        if rnd.random() < 0.07:
            depart = datetime.combine(d, time(17, 0)) - timedelta(minutes=rnd.randint(0, 40))  # early leaver
        if rnd.random() < 0.05:
            depart = datetime.combine(d, time(13, 0)) + timedelta(minutes=rnd.randint(0, 30))  # half day
        sec = lambda dt: dt + timedelta(seconds=rnd.randint(0, 50))
        punches = [sec(arrive)]
        if rnd.random() < 0.10:
            punches.append(punches[0] + timedelta(seconds=rnd.randint(20, 80)))  # double tap
        if rnd.random() < 0.06:
            return punches  # forgot to punch out
        if rnd.random() < 0.15:  # lunch out/in
            out = datetime.combine(d, time(13, 0)) + timedelta(minutes=rnd.randint(0, 20))
            punches += [sec(out), sec(out + timedelta(minutes=rnd.randint(30, 50)))]
        punches.append(sec(depart))
        return punches

    def fetch_logs(self, since=None):
        ids = self.options.get("device_user_ids") or []
        now = datetime.now()
        start = (since.date() if since else self.options.get("default_start") or (now.date() - timedelta(days=60)))
        if since:
            start = since.date()
        d = start
        out = []
        while d <= now.date():
            for uid in ids:
                for ts in self._day_punches(uid, d):
                    if ts <= now and (since is None or ts >= since):
                        out.append(PunchRecord(str(uid), ts))
            d += timedelta(days=1)
        return out
