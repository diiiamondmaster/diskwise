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

    # ------------------------------------------------------------ problems
    def problems(self, warn_temp: float = 45.0,
                 crit_temp: float = 55.0) -> list[tuple[str, str]]:
        """Plain-English health problems: [(headline, explanation)], worst first.

        Empty list == nothing concerning. Written for non-technical users:
        every entry says what the number is and what it means for the
        drive. Covers HDDs (bad sectors, spin retries), SSDs (wear,
        reserve) and NVMe (controller stats) alike.
        """
        out: list[tuple[str, str]] = []
        if self.error:
            out.append(("No SMART data",
                        self.error + " - DiskWise cannot read this drive."))
            return out
        if self.smart_status == "FAILED":
            out.append(("Drive self-test FAILED",
                        "The drive's own firmware reports it is failing. "
                        "Back up your data now and plan a replacement."))
        by_id = {a.aid: a for a in self.attrs}

        def raw_of(aid: int) -> int:
            a = by_id.get(aid)
            return (a.raw_num or 0) if a else 0

        # --- data integrity (HDDs mostly, SSDs too) ------------------------
        if raw_of(5) > 0:
            n = raw_of(5)
            out.append((
                f"{n:,} reallocated sectors",
                "The drive retired bad spots and moved the data elsewhere. "
                "A handful on an old drive is aging; a count that grows "
                "means the surface is failing - keep backups current."))
        if raw_of(197) > 0:
            n = raw_of(197)
            out.append((
                f"{n:,} pending sectors",
                "Sectors the drive could not read and queued for repair - "
                "the classic early death sign on hard drives. Back up now."))
        if raw_of(198) > 0:
            n = raw_of(198)
            out.append((
                f"{n:,} uncorrectable sectors",
                "Sectors the drive gave up on. Data there is likely lost; "
                "plan to replace the drive."))
        if raw_of(187) > 0:
            n = raw_of(187)
            out.append((
                f"{n:,} uncorrectable errors",
                "Errors that could not be recovered by the drive. Often "
                "comes with bad sectors; occasionally it is just a bad "
                "cable."))
        if raw_of(196) > 0 and raw_of(5) == 0:
            n = raw_of(196)
            out.append((
                f"{n:,} remap events",
                "The drive attempted to relocate data. Alone this is "
                "usually harmless; alongside reallocated sectors it is a "
                "warning sign."))
        if raw_of(188) >= 10:
            n = raw_of(188)
            out.append((
                f"{n:,} command timeouts",
                "The drive dropped commands. Very often a bad SATA cable "
                "or port rather than the drive itself - try reseating "
                "the cable before panicking."))
        a10 = by_id.get(10)
        if a10 and a10.raw_num and a10.raw_num > 0 and a10.thresh:
            out.append((
                f"{a10.raw_num} spin retries",
                "The drive had trouble spinning up. Repeated retries on "
                "an HDD point at motor or bearing wear."))

        # --- SSD / NVMe wear -------------------------------------------------
        a231 = by_id.get(231)
        if a231 and a231.raw_num is not None and 0 < a231.raw_num < 20:
            out.append((
                f"SSD life left: {a231.raw_num}%",
                "The flash is near its write-endurance limit. Reads stay "
                "fine, but plan the replacement."))
        if self.is_nvme() and self.nvme_health:
            pct = self.nvme_health.get("percentage_used")
            if pct is not None and pct >= 80:
                out.append((
                    f"NVMe wear at {pct}%",
                    "The controller has consumed most of the rated "
                    "endurance. Data is safe today; replacement is due "
                    "soon."))
            spare = self.nvme_health.get("available_spare")
            sthr = self.nvme_health.get("available_spare_threshold") or 10
            if spare is not None and spare <= sthr:
                out.append((
                    f"Spare blocks critical: {spare}%",
                    "The reserved flash for future remapping is nearly "
                    "gone. Replace this drive soon."))
            me = self.nvme_health.get("media_errors") or 0
            if me > 0:
                out.append((
                    f"{me:,} media errors",
                    "The controller found unreadable flash areas. Back up "
                    "and watch this drive closely."))

        # --- temperature ------------------------------------------------------
        if self.temperature is not None:
            if self.temperature >= crit_temp:
                out.append((
                    f"Hot: {self.temperature:.0f}°C",
                    "Above the critical threshold. Sustained heat kills "
                    "drives - check airflow, fans and drive spacing."))
            elif self.temperature >= warn_temp:
                out.append((
                    f"Warm: {self.temperature:.0f}°C",
                    "Above the warning threshold. Fine in bursts, but "
                    "running this warm constantly shortens drive life."))

        # --- fallbacks so a verdict never shows without a reason -------------
        if self.overall_health == "failing" and not out:
            out.append(("Health score critical",
                        "Several SMART values are far below their "
                        "thresholds. Back up and replace this drive."))
        elif self.overall_health == "warning" and not out:
            out.append(("Some SMART values degraded",
                        "Nothing acutely wrong, but this drive is aging. "
                        "Keep backups current."))
        return out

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
