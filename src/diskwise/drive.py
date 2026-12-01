"""Data model for one drive's SMART snapshot.

Everything the UI shows is derived from these dataclasses so the polling
thread and the UI thread only ever exchange plain Python objects.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field


@dataclass
class SmartAttr:
    """One SMART attribute row (id 5 raw value, 194 temp ...)."""
    aid: int
    name: str
    value: int          # normalized value
    worst: int
    thresh: int
    raw_str: str        # raw value column, as smartctl prints it
    raw_num: int        # leading integer of raw_str (best effort)
    id_str: str         # "05" style padded id

    @property
    def failing(self) -> bool:
        """Value below threshold => attribute is failing now."""
        return self.thresh > 0 and self.value < self.thresh


@dataclass
class DriveSnapshot:
    """Full SMART picture of one drive at one point in time."""
    key: str                    # unique key: device name e.g. /dev/sda or pd0
    device: str                 # what we pass to smartctl
    name: str                   # short display name: sda, C:, nvme0n1
    model: str = ""
    family: str = ""
    serial: str = ""
    capacity: int = 0           # bytes
    rotation: str = ""          # "SSD" / "HDD" / "NVMe" / ""
    firmware: str = ""
    smart_status: str = "UNKNOWN"   # PASSED / FAILED / UNKNOWN
    overall_health: str = "unknown"  # healthy | warning | failing | unknown
    health_score: int = 100     # 0..100 our own composite score
    temperature: float = None   # Celsius (None if unknown)
    power_on_hours: int | None = None
    power_cycles: int | None = None
    attrs: list[SmartAttr] = field(default_factory=list)
    nvme_health: dict = field(default_factory=dict)  # NVMe: pct_used, unsafe_shutdowns...
    interface: str = ""         # sata | nvme | ata
    wwn: str = ""
    error: str = ""             # non-empty if the query failed
    measured_at: float = field(default_factory=time.time)
    # live history (most recent last)
    temp_history: list[float] = field(default_factory=list)

    # ------------------------------------------------------------------ helpers
    @property
    def capacity_str(self) -> str:
        return fmt_size(self.capacity)

    def status_word(self) -> str:
        if self.error:
            return "no data"
        return {
            "healthy": "Healthy",
            "warning": "Warning",
            "failing": "Failing",
            "unknown": "Unknown",
        }.get(self.overall_health, self.overall_health)

    def is_nvme(self) -> bool:
        return self.interface == "nvme" or "nvme" in self.key.lower()

    def worst_attrs(self, n: int = 3) -> list[SmartAttr]:
        """The n most concerning attributes for the card detail chips."""
        key_attrs = [a for a in self.attrs if a.aid in CRITICAL_ATTRS]
        # failing first, then lowest normalized value vs threshold
        scored = sorted(
            key_attrs,
            key=lambda a: (not a.failing, a.value - max(a.thresh, 1)),
        )
        return scored[:n]

    def friendly_attr_name(self, a: "SmartAttr") -> str:
        """Human label for an attribute chip (no raw smartctl strings)."""
        return FRIENDLY_ATTRS.get(a.aid) or a.name.replace("_", " ").title()


FRIENDLY_ATTRS = {
    5: "Reallocated sectors",
    187: "Uncorrectable errors",
    188: "Command timeouts",
    190: "Airflow temp",
    194: "Temperature",
    196: "Realloc events",
    197: "Pending sectors",
    198: "Uncorrectable",
    9: "Powered on",
    10: "Spin retries",
    12: "Power cycles",
    170: "Reserved space",
    171: "Program fails",
    172: "Erase fails",
    173: "Wear leveling",
    174: "Power losses",
    177: "Wear range",
    231: "SSD life left",
    232: "Endurance",
    233: "NAND used",
    241: "Host writes",
    242: "Host reads",
}


CRITICAL_ATTRS = {
    5: "Reallocated sectors",
    187: "Uncorrectable errors",
    188: "Command timeouts",
    196: "Reallocated events",
    197: "Pending sectors",
    198: "Offline uncorrectable",
    9: "Power-on hours",
    10: "Spin retry",
    12: "Power cycles",
    170: "Reserved space",
    171: "Program fails",
    172: "Erase fails",
    173: "Wear leveling",
    174: "Unexpected power loss",
    177: "Wear range delta",
    231: "SSD life left",
    233: "NAND writes",
    241: "Total LBA written",
    242: "Total LBA read",
    190: "Airflow temp",
    194: "Temperature",
}


def fmt_size(nbytes: float) -> str:
    """Bytes -> human string (SI units, 2 decimals below 100)."""
    if not nbytes:
        return ""
    units = ["B", "KB", "MB", "GB", "TB", "PB"]
    f = float(nbytes)
    for u in units:
        if f < 1000 or u == units[-1]:
            return f"{f:.0f} {u}" if u == "B" else f"{f:.1f} {u}"
        f /= 1000.0
    return f"{f:.1f} PB"
