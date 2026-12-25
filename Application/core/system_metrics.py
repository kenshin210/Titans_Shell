"""Read CPU, GPU, memory and network figures of this PC."""

import csv
import shutil
import subprocess
from pathlib import Path

from Application.ui.Settings.DebugLogging import log_warning


def read_cpu_counters():
    """Read per-CPU jiffy counters from /proc/stat.

    Returns a mapping of CPU name ("cpu" or "cpuN") to (total, idle) tuples,
    counting iowait as idle, for later usage-percentage deltas.
    """
    counters = {}
    try:
        lines = Path("/proc/stat").read_text(encoding="utf-8").splitlines()
    except OSError as error:
        log_warning(f"Could not read CPU usage: {error}")
        return counters

    for line in lines:
        fields = line.split()
        if not fields or not (fields[0] == "cpu" or fields[0].startswith("cpu") and fields[0][3:].isdigit()):
            continue
        try:
            values = [int(value) for value in fields[1:]]
        except ValueError:
            continue
        if len(values) < 4:
            continue
        idle = values[3] + (values[4] if len(values) > 4 else 0)
        total = sum(values[:8]) if len(values) > 8 else sum(values)
        counters[fields[0]] = (total, idle)
    return counters


def cpu_percentages(previous, current):
    """Compute per-CPU usage percentages from two consecutive counter snapshots,
    clamping to 0-100 and returning 0.0 when no time has elapsed."""
    percentages = {}
    for name, (total, idle) in current.items():
        old_total, old_idle = previous.get(name, (total, idle))
        total_delta = total - old_total
        idle_delta = idle - old_idle
        percentages[name] = (
            round(max(0.0, min(100.0, (total_delta - idle_delta) / total_delta * 100)), 1)
            if total_delta > 0 else 0.0
        )
    return percentages


def memory_info():
    """Return (total, used, available, percent_used) memory figures in bytes
    from /proc/meminfo, or None when it cannot be read."""
    try:
        memory = {}
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            key, separator, value = line.partition(":")
            if separator:
                memory[key] = int(value.strip().split()[0]) * 1024
        total = memory["MemTotal"]
        available = memory.get("MemAvailable", 0)
    except (OSError, ValueError, IndexError, KeyError) as error:
        log_warning(f"Could not read memory usage: {error}")
        return None

    used = max(0, total - available)
    return total, used, available, round(used / total * 100, 1) if total else 0.0


def network_totals():
    """Return cumulative (sent, received) byte counts summed over all
    interfaces from /proc/net/dev, or None on read failure."""
    received = 0
    sent = 0
    try:
        lines = Path("/proc/net/dev").read_text(encoding="utf-8").splitlines()[2:]
        for line in lines:
            _, separator, counters = line.partition(":")
            if not separator:
                continue
            values = counters.split()
            if len(values) >= 9:
                received += int(values[0])
                sent += int(values[8])
    except (OSError, ValueError, IndexError) as error:
        log_warning(f"Could not read network usage: {error}")
        return None
    return sent, received


def read_gpu_sysfs():
    """Collect GPU usage, VRAM, and temperature from /sys/class/drm sysfs.

    Averages usage across cards, sums memory, and takes the hottest sensor;
    returns None when no card exposes any metric.
    """
    devices = []
    for device_path in sorted(Path("/sys/class/drm").glob("card[0-9]*")):
        device = device_path / "device"
        if not device.exists():
            continue

        values = {}
        for key, filename in (
            ("usage", "gpu_busy_percent"),
            ("memory_used", "mem_info_vram_used"),
            ("memory_total", "mem_info_vram_total"),
        ):
            try:
                values[key] = int((device / filename).read_text(encoding="utf-8").strip())
            except (OSError, ValueError):
                pass

        temperatures = []
        for input_path in sorted(device.glob("hwmon/hwmon*/temp*_input")):
            try:
                temperature = int(input_path.read_text(encoding="utf-8").strip())
            except (OSError, ValueError):
                continue
            if temperature > 0:
                temperatures.append(temperature / 1000)
        if temperatures:
            values["temperature"] = max(temperatures)

        if values:
            devices.append(values)
    if not devices:
        return None

    usages = [device["usage"] for device in devices if "usage" in device]
    temperatures = [device["temperature"] for device in devices if "temperature" in device]
    memory_used = [device["memory_used"] for device in devices if "memory_used" in device]
    memory_total = [device["memory_total"] for device in devices if "memory_total" in device]
    return {
        "usage": sum(usages) / len(usages) if usages else None,
        "temperature": max(temperatures) if temperatures else None,
        "memory_used": sum(memory_used) if memory_used else None,
        "memory_total": sum(memory_total) if memory_total else None,
    }


def gpu_info():
    """Return aggregated GPU usage/temperature/memory metrics.

    Prefers nvidia-smi CSV output when available and falls back to the
    vendor-neutral sysfs reader otherwise.
    """
    nvidia_smi = shutil.which("nvidia-smi")
    if nvidia_smi:
        try:
            result = subprocess.run(
                [
                    nvidia_smi,
                    "--query-gpu=utilization.gpu,temperature.gpu,memory.used,memory.total",
                    "--format=csv,noheader,nounits",
                ],
                capture_output=True,
                text=True,
                timeout=1,
                check=False,
            )
            if result.returncode == 0:
                devices = []
                for row in csv.reader(result.stdout.splitlines()):
                    if len(row) != 4:
                        continue
                    values = []
                    for field in row:
                        try:
                            values.append(float(field.strip()))
                        except ValueError:
                            values.append(None)
                    if any(value is not None for value in values):
                        devices.append(values)
                if devices:
                    usages = [device[0] for device in devices if device[0] is not None]
                    temperatures = [device[1] for device in devices if device[1] is not None]
                    memory_used = [device[2] for device in devices if device[2] is not None]
                    memory_total = [device[3] for device in devices if device[3] is not None]
                    return {
                        "usage": sum(usages) / len(usages) if usages else None,
                        "temperature": max(temperatures) if temperatures else None,
                        "memory_used": sum(memory_used) * 1024**2 if memory_used else None,
                        "memory_total": sum(memory_total) * 1024**2 if memory_total else None,
                    }
        except (OSError, subprocess.SubprocessError) as error:
            log_warning(f"Could not read NVIDIA GPU metrics: {error}")

    return read_gpu_sysfs()


def cpu_temperature():
    """Return the CPU temperature as a formatted string.

    Gathers thermal-zone and hwmon sensors, preferring ones whose names look
    CPU-related (core, package, tctl, ...), and reports "Unavailable" when
    no sensor can be read.
    """
    sensor_values = []
    thermal_zones = sorted(Path("/sys/class/thermal").glob("thermal_zone*/temp"))
    for temperature_path in thermal_zones:
        try:
            zone_type = (temperature_path.parent / "type").read_text(encoding="utf-8").strip().lower()
            temperature = int(temperature_path.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            continue
        if temperature <= 0:
            continue
        sensor_values.append((zone_type, temperature))

    for input_path in sorted(Path("/sys/class/hwmon").glob("hwmon*/temp*_input")):
        sensor_index = input_path.stem[:-6]
        try:
            sensor_name_path = input_path.parent / f"{sensor_index}_label"
            sensor_name = (
                sensor_name_path.read_text(encoding="utf-8").strip().lower()
                if sensor_name_path.exists()
                else (input_path.parent / "name").read_text(encoding="utf-8").strip().lower()
            )
            temperature = int(input_path.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            continue
        if temperature > 0:
            sensor_values.append((sensor_name, temperature))

    if not sensor_values:
        return "Unavailable"

    preferred_sensors = [
        temperature for name, temperature in sensor_values
        if any(cpu_name in name for cpu_name in ("cpu", "core", "package", "tctl", "tdie", "k10temp", "x86"))
    ]
    value = (preferred_sensors or [sensor_values[0][1]])[0] / 1000
    return f"{value:.1f} °C"
