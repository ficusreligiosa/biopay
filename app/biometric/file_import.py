"""Generic CSV / Excel attendance export importer (works with the export from almost any device software)."""
import io
import pandas as pd
from .base import BaseDeviceAdapter, PunchRecord, DeviceConnectionError

ID_COLS = ["device_user_id", "user_id", "userid", "employee_id", "emp_id", "emp code", "empcode", "id", "no", "enrollno", "person id"]
TIME_COLS = ["timestamp", "punch_time", "datetime", "date_time", "time", "punch time", "check_time", "date/time"]
DIR_COLS = ["direction", "status", "punch_type", "type", "in/out"]


def _find(cols, candidates):
    lower = {str(c).strip().lower(): c for c in cols}
    for cand in candidates:
        if cand in lower:
            return lower[cand]
    return None


class FileImportAdapter(BaseDeviceAdapter):
    key = "file_import"
    label = "CSV / Excel import"
    supports_pull = False

    def test_connection(self):
        return "File import needs no connection. Upload a CSV or Excel export on the device page."

    def fetch_logs(self, since=None):
        data = self.options.get("file_bytes")
        name = (self.options.get("filename") or "").lower()
        if data is None:
            raise DeviceConnectionError("No file supplied.")
        try:
            df = pd.read_csv(io.BytesIO(data)) if name.endswith(".csv") else pd.read_excel(io.BytesIO(data))
        except Exception as exc:
            raise DeviceConnectionError(f"Could not read the file: {exc}")
        idc, tc, dc = _find(df.columns, ID_COLS), _find(df.columns, TIME_COLS), _find(df.columns, DIR_COLS)
        if idc is None or tc is None:
            raise DeviceConnectionError(
                "Could not find the required columns. Provide a user ID column (e.g. 'device_user_id') "
                "and a date-time column (e.g. 'timestamp').")
        df = df.dropna(subset=[idc, tc])
        df["_ts"] = pd.to_datetime(df[tc], errors="coerce")  # ISO and unambiguous formats first
        retry = df["_ts"].isna()
        if retry.any():  # then day-first (31/12/2026 style) for the rest
            df.loc[retry, "_ts"] = pd.to_datetime(df.loc[retry, tc], errors="coerce", dayfirst=True)
        bad = int(df["_ts"].isna().sum())
        df = df.dropna(subset=["_ts"])
        out = []
        for _, r in df.iterrows():
            uid = str(r[idc]).strip()
            if uid.endswith(".0"):
                uid = uid[:-2]
            direction = None
            if dc is not None:
                v = str(r[dc]).strip().lower()
                direction = "in" if v in ("in", "check-in", "checkin", "0") else "out" if v in ("out", "check-out", "checkout", "1") else None
            ts = r["_ts"].to_pydatetime()
            if since is None or ts >= since:
                out.append(PunchRecord(uid, ts, direction))
        self.skipped_rows = bad
        return out
