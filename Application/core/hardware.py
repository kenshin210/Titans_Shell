"""Quick checks for optional hardware, so features can skip missing devices
instead of waiting on tools that hang without them (bluetoothctl blocks
forever when no Bluetooth adapter exists)."""

from pathlib import Path


def bluetooth_adapter_present():
    """True when the kernel exposes at least one Bluetooth adapter (hciN)."""
    try:
        return any(Path("/sys/class/bluetooth").glob("hci*"))
    except OSError:
        return False


def wifi_adapter_present():
    """True when at least one network interface is a wireless device."""
    try:
        return any(path.joinpath("wireless").exists() or path.joinpath("phy80211").exists()
                   for path in Path("/sys/class/net").iterdir())
    except OSError:
        return False
