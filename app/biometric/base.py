"""Hardware-independent biometric adapter contract.

Only attendance identifiers and timestamps cross this boundary. Fingerprint images and templates are
never requested, returned or stored by BioPay HR.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from typing import Iterable, Optional


@dataclass(frozen=True)
class PunchRecord:
    device_user_id: str
    timestamp: datetime
    direction: Optional[str] = None  # "in" | "out" | None if the device does not report it


class DeviceConnectionError(Exception):
    pass


class BaseDeviceAdapter(ABC):
    #: key stored in biometric_devices.connection_type
    key = "base"
    label = "Base"
    #: True if the adapter can pull logs on its own (scheduler may call it); False for file-based imports
    supports_pull = True

    def __init__(self, device, **options):
        self.device = device
        self.options = options

    @abstractmethod
    def test_connection(self) -> str:
        """Return a short human message on success; raise DeviceConnectionError on failure."""

    @abstractmethod
    def fetch_logs(self, since: Optional[datetime] = None) -> Iterable[PunchRecord]:
        """Return punches with timestamp >= since (or everything the device holds when since is None)."""
