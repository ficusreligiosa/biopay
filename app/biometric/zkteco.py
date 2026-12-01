"""ZKTeco adapter - NOT IMPLEMENTED ON PURPOSE.

The real fingerprint machine model and its supported protocol have not been identified yet, so this class
only documents the integration point. Do not "fill it in" blindly: confirm the model, firmware and
whether it speaks the ZK UDP/TCP protocol (port 4370 typically) or exposes ADMS/push, then implement
`test_connection` and `fetch_logs` here. The rest of the application needs no changes.

Typical implementation sketch (requires the `pyzk` package):

    from zk import ZK
    conn = ZK(ip, port=port, timeout=10).connect()
    for a in conn.get_attendance():      # a.user_id, a.timestamp
        yield PunchRecord(str(a.user_id), a.timestamp)

Only user IDs and timestamps may be read. Never read or store fingerprint templates.
"""
from .base import BaseDeviceAdapter, DeviceConnectionError


class ZKTecoAdapter(BaseDeviceAdapter):
    key = "zkteco"
    label = "ZKTeco (not implemented yet)"

    def test_connection(self):
        raise DeviceConnectionError(
            "The ZKTeco adapter is not implemented. Identify the device model and protocol first; "
            "until then use the mock adapter or import a CSV/Excel export from the device software.")

    def fetch_logs(self, since=None):
        raise DeviceConnectionError("The ZKTeco adapter is not implemented yet.")
