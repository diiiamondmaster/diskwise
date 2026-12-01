"""Unit tests for DiskWise's smartctl parsing + scoring + updater logic.

Run:  python3 tests/test_engine.py     (from repo root; adds src/ to path)
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from diskwise import smart
from diskwise.drive import DriveSnapshot

PASS = 0
FAIL = 0


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok  {name}")
    else:
        FAIL += 1
        print(f" FAIL {name} {extra}")


# ---------------------------------------------------------------- fixtures
HEALTHY_ATA_JSON = {
    "model_family": "Western Digital Blue",
    "model_name": "WDC WD40EZAZ-00SF3B0",
    "serial_number": "WD-WX12A3B4C5D6",
    "firmware_version": "01.01A01",
    "user_capacity": {"bytes": 4000787030016},
    "rotation_rate": 5400,
    "smart_status": {"passed": True},
    "ata_smart_attributes": {"table": [
        {"id": 1, "name": "Raw_Read_Error_Rate", "value": 200, "worst": 200,
         "thres": 51, "raw": {"value": 0, "string": "0"}},
        {"id": 5, "name": "Reallocated_Sector_Ct", "value": 200, "worst": 200,
         "thres": 140, "raw": {"value": 0, "string": "0"}},
        {"id": 9, "name": "Power_On_Hours", "value": 93, "worst": 93,
         "thres": 0, "raw": {"value": 13479, "string": "13,479"}},
        {"id": 12, "name": "Power_Cycle_Count", "value": 99, "worst": 99,
         "thres": 0, "raw": {"value": 1172, "string": "1,172"}},
        {"id": 194, "name": "Temperature_Celsius", "value": 118, "worst": 96,
         "thres": 0, "raw": {"value": 32, "string": "32 (Min/Max 18/44)"}},
        {"id": 197, "name": "Current_Pending_Sector", "value": 200, "worst": 200,
         "thres": 0, "raw": {"value": 0, "string": "0"}},
    ]},
}

FAILING_ATA_JSON = {
    "model_name": "Seagate Barracuda 2TB",
    "serial_number": "ZA1ABCD2",
    "user_capacity": {"bytes": 2000398934016},
    "smart_status": {"passed": False},
    "ata_smart_attributes": {"table": [
        {"id": 5, "name": "Reallocated_Sector_Ct", "value": 85, "worst": 85,
         "thres": 36, "raw": {"value": 1368, "string": "1,368"}},
        {"id": 197, "name": "Current_Pending_Sector", "value": 99, "worst": 99,
         "thres": 0, "raw": {"value": 24, "string": "24"}},
        {"id": 198, "name": "Offline_Uncorrectable", "value": 99, "worst": 99,
         "thres": 0, "raw": {"value": 24, "string": "24"}},
    ]},
}

NVME_JSON = {
    "model_name": "Samsung SSD 970 EVO Plus 1TB",
    "serial_number": "S4EWNX0N123456",
    "firmware_version": "2B2QEXM7",
    "user_capacity": {"bytes": 1000204886016},
    "smart_status": {"passed": True},
    "nvme_smart_health_information_log": {
        "critical_warning": 0,
        "temperature": 42,
        "available_spare": 100,
        "available_spare_threshold": 10,
        "percentage_used": 17,
        "data_units_read": 12_345_678,
        "data_units_written": 23_456_789,
        "power_cycles": 987,
        "power_on_hours": 6543,
        "unsafe_shutdowns": 12,
        "media_errors": 0,
    },
}

TEXT_OUTPUT = """smartctl 7.2 2020-12-30 r5155 [x86_64-linux-5.15.0] (local build)
Copyright (C) 2002-20, Bruce Allen, Christian Franke, www.smartmontools.org

=== START OF INFORMATION SECTION ===
Model Family:     Samsung based SSDs
Device Model:     Samsung SSD 850 EVO 250GB
Serial Number:    S21PNXAG812345
Firmware Version: EMT02B6Q
User Capacity:    250,059,350,016 bytes [250 GB]
Rotation Rate:    Solid State Device

=== START OF READ SMART DATA SECTION ===
SMART overall-health self-assessment test result: PASSED

Vendor Specific SMART Attributes with Thresholds:
ID# ATTRIBUTE_NAME          FLAG     VALUE WORST THRESH TYPE      UPDATED  WHEN_FAILED RAW_VALUE
  5 Reallocated_Sector_Ct  0x0032   100   100   010    Pre-fail  Always       -       0
  9 Power_On_Hours         0x0032   099   099   000    Old_age   Always       -       8294
 12 Power_Cycle_Count      0x0032   099   099   000    Old_age   Always       -       1031
177 Wear_Leveling_Count    0x0013   099   099   000    Pre-fail  Always       -       1
187 Uncorrectable_Error_Cnt 0x0032  100   100   000    Old_age   Always       -       0
194 Temperature_Celsius    0x0022   066   040   000    Old_age   Always       -       34 (Min/Max 20/45)
241 Total_LBAs_Written     0x0032   099   099   000    Old_age   Always       -       62,470,930,544
"""

PERMISSION_OUTPUT = "/dev/sda: Permission denied"


def snap_from(obj, text=None, rc=0):
    s = DriveSnapshot(key="t", device="/dev/t", name="t")
    payload = text if text is not None else json.dumps(obj)
    return smart.parse_smartctl(payload, rc, s)


# ------------------------------------------------------------------ tests
print("== healthy ATA JSON ==")
s = snap_from(HEALTHY_ATA_JSON)
check("model", s.model == "WDC WD40EZAZ-00SF3B0", s.model)
check("capacity", s.capacity == 4000787030016)
check("serial", s.serial == "WD-WX12A3B4C5D6")
check("rotation", s.rotation == "HDD · 5400 rpm", s.rotation)
check("temp from id194", s.temperature == 32, s.temperature)
check("hours", s.power_on_hours == 13479, s.power_on_hours)
check("cycles", s.power_cycles == 1172, s.power_cycles)
check("health verdict", s.overall_health == "healthy", s.overall_health)
check("score high", s.health_score >= 90, s.health_score)

print("== failing ATA JSON ==")
s = snap_from(FAILING_ATA_JSON)
check("smart_status FAILED", s.smart_status == "FAILED")
check("verdict failing", s.overall_health == "failing", s.overall_health)
check("score tiny", s.health_score <= 15, s.health_score)
realloc = [a for a in s.attrs if a.aid == 5][0]
check("realloc raw parsed", realloc.raw_num == 1368, realloc.raw_num)

print("== NVMe JSON ==")
s = snap_from(NVME_JSON)
check("is nvme", s.is_nvme())
check("temp", s.temperature == 42, s.temperature)
check("hours", s.power_on_hours == 6543)
check("pct used", s.nvme_health.get("percentage_used") == 17)
check("media errors", s.nvme_health.get("media_errors") == 0)
check("verdict healthy", s.overall_health == "healthy", s.overall_health)
check("rotation label", s.rotation == "NVMe")

print("== text output (no -j) ==")
s = snap_from(None, text=TEXT_OUTPUT)
check("model from text", s.model == "Samsung SSD 850 EVO 250GB", s.model)
check("ssd detected", "SSD" in s.rotation, s.rotation)
check("temp from text", s.temperature == 34, s.temperature)
check("hours from text", s.power_on_hours == 8294, s.power_on_hours)
check("passed from text", s.smart_status == "PASSED")
check("attr count", len(s.attrs) == 7, len(s.attrs))
a194 = [a for a in s.attrs if a.aid == 194][0]
check("194 raw string", a194.raw_str.startswith("34"), a194.raw_str)
a241 = [a for a in s.attrs if a.aid == 241][0]
check("241 raw num", a241.raw_num == 62470930544, a241.raw_num)

print("== permission denied ==")
s = snap_from(None, text=PERMISSION_OUTPUT, rc=2)
check("error set", "permission" in (s.error or "").lower(), s.error)
check("verdict unknown", s.overall_health == "unknown")

print("== empty output ==")
s = snap_from(None, text="", rc=1)
check("error set", bool(s.error), s.error)

print("== updater version compare ==")
from diskwise.updater import is_newer, pick_asset, version_tuple
check("1.0.0 < 1.0.1", is_newer("v1.0.1", "1.0.0"))
check("1.0.0 !< 1.0.0", not is_newer("v1.0.0", "1.0.0"))
check("1.9 < 1.10", is_newer("v1.10.0", "1.9.9"))
check("2.0 > 1.99", is_newer("v2.0.0", "1.99.99"))
check("tuple parse", version_tuple("v1.2.3") == (1, 2, 3))
rel = {"assets": [
    {"name": "DiskWise-v1.1.0-win64.zip"},
    {"name": "DiskWise-v1.1.0-linux64.zip"},
]}
check("linux picks linux", pick_asset(rel)["name"].endswith("linux64.zip"))
rel2 = {"assets": [{"name": "DiskWise-v1.1.0-win64.zip"}]}
check("fallback when no match", pick_asset(rel2)["name"].endswith("win64.zip"))

print("== fmt_size ==")
from diskwise.drive import fmt_size
check("4TB", fmt_size(4000787030016) == "4.0 TB", fmt_size(4000787030016))
check("250GB", fmt_size(250059350016).startswith("250.1 GB"), fmt_size(250059350016))

print("== demo engine ==")
metas = smart.demo_drives(8)
check("8 demo drives", len(metas) == 8)
s = smart.demo_snapshot(metas[0], 0, 1)
check("demo has temp", s.temperature is not None)
check("demo has attrs", len(s.attrs) > 0)
s2 = smart.demo_snapshot(metas[2], 2, 1)   # idx 2 = failing profile
check("demo failing drive", s2.overall_health == "failing", s2.overall_health)
# deterministic: same inputs -> same output
s3 = smart.demo_snapshot(metas[0], 0, 1)
check("demo deterministic", s.temperature == s3.temperature)

print()
print(f"PASSED {PASS}  FAILED {FAIL}")
sys.exit(1 if FAIL else 0)
