from .base import DeviceConnectionError
from .mock import MockAdapter
from .zkteco import ZKTecoAdapter
from .file_import import FileImportAdapter

ADAPTERS = {c.key: c for c in (MockAdapter, FileImportAdapter, ZKTecoAdapter)}


def get_adapter(device, key=None, **options):
    key = key or device.connection_type
    cls = ADAPTERS.get(key)
    if cls is None:
        raise DeviceConnectionError(f"Unknown connection type '{key}'.")
    return cls(device, **options)
