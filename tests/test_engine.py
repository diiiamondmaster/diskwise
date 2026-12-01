"""Unit tests for DiskWise's smartctl parsing + scoring + updater logic.

Run:  python3 tests/test_engine.py     (from repo root; adds src/ to path)
"""
import json
import os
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
# stable serial across runs (so hidden demo drives stay hidden)
sa = smart.demo_snapshot(metas[5], 5, 1)
sb = smart.demo_snapshot(metas[5], 5, 77)
check("demo serial stable", sa.serial == sb.serial, (sa.serial, sb.serial))
check("demo meta has directive", "directive" in metas[0])

print("== problems() plain-English ==")
p = s2.problems(45, 55)
check("failing drive has problems", len(p) >= 1, p)
check("self-test headline", any("FAILED" in h for h, _ in p),
      [h for h, _ in p])
check("reallocated explained", any("reallocated" in h.lower() for h, _ in p))
check("explanations nonempty", all(len(d) > 20 for _, d in p))
# healthy demo drive: no problems
ph = smart.demo_snapshot(metas[6], 6, 1).problems(45, 55)
check("healthy drive clean", ph == [], ph)
# hot drive gets a temp problem
hot = smart.demo_snapshot(metas[0], 0, 1)
hot.temperature = 57.0
check("hot drive flagged", any("Hot" in h for h, _ in hot.problems(45, 55)))

print()
print(f"PASSED {PASS}  FAILED {FAIL}")

# ==================================================================== windows
# End-to-end test of the Windows scan/query code paths using a fake
# smartctl that emulates Windows device naming (pd0, pd1, pd2), the
# usbjmicron directive, and the "Unable to detect device type" error that
# triggers the -d auto retry. Skipped when the fixture is not runnable.
import shutil as _sh

FAKE = str(Path(__file__).parent / "fake_win_smartctl.sh")
if _sh.which(FAKE) or os.access(FAKE, os.X_OK):
    os.environ["DW_SMARTCTL"] = FAKE
    # re-import fresh (module caches the path)
    import importlib
    smart2 = importlib.reload(smart)
    print("== windows paths (fake smartctl) ==")
    found = smart2.scan_drives(None)
    check("win scan finds 3", len(found) == 3, found)
    check("win scan carries directive",
          found[2]["directive"] == "usbjmicron", found[2])
    check("win nvme interface", found[1]["interface"] == "nvme")

    s = smart2.query_drive(found[0]["device"], "pd0",
                           found[0]["interface"], found[0]["directive"])
    check("win pd0 ATA model", s.model.startswith("ST4000"), s.model)
    check("win pd0 temp", s.temperature == 34, s.temperature)
    check("win pd0 healthy", s.overall_health == "healthy", s.overall_health)

    s = smart2.query_drive(found[1]["device"], "pd1",
                           found[1]["interface"], found[1]["directive"])
    check("win pd1 NVMe", s.is_nvme())
    check("win pd1 wear", s.nvme_health.get("percentage_used") == 9)

    s = smart2.query_drive(found[2]["device"], "pd2",
                           found[2]["interface"], found[2]["directive"])
    check("win pd2 resolves via directive", s.model.startswith("WDC"),
          s.model)
    check("win pd2 failing (attr5<thresh)", s.overall_health == "failing",
          (s.overall_health, s.health_score))
    probs = s.problems()
    check("win pd2 problems listed", len(probs) >= 2, probs)
    check("win pd2 reallocated explained",
          any("reallocated" in h.lower() for h, _ in probs))

    # plain query without directive fails -> retry path with -d auto
    s = smart2.query_drive("pd2", "pd2", "ata", "")
    check("win pd2 -d auto retry works", s.model.startswith("WDC"), s.model)

    # non-elevated: scan returns nothing at all. On Linux a glob fallback
    # then reports any REAL disks on the test machine (CI runners have an
    # NVMe drive), so emptiness is only guaranteed on Windows where the
    # pd-probe uses the (failing) fake smartctl.
    os.environ["FAKE_NO_SCAN"] = "1"
    found2 = smart2.scan_drives(None)
    if sys.platform == "win32":
        check("win non-elevated scan empty", found2 == [], found2)
    else:
        check("win non-elevated scan falls back to glob",
              all(f["device"].startswith("/dev/") for f in found2), found2)
    del os.environ["FAKE_NO_SCAN"]

    # busy drive: scan-open prints pd2 as an open-failed comment line,
    # plain --scan lists it normally - the merged result must keep it
    # (this was the "some of my drives are not showing up" bug)
    os.environ["FAKE_BUSY_PD2"] = "1"
    found3 = smart2.scan_drives(None)
    check("win busy drive still listed", len(found3) == 3, found3)
    pd2 = [f for f in found3 if f["device"].endswith("pd2")]
    check("win busy drive kept", len(pd2) == 1, found3)
    check("win busy drive keeps directive",
          pd2 and pd2[0]["directive"] == "usbjmicron", pd2)
    # its query fails with permission denied -> card shows the error,
    # it does NOT vanish from the dashboard
    s = smart2.query_drive(pd2[0]["device"], "pd2", "ata",
                           pd2[0]["directive"])
    check("win busy drive query errors visibly", bool(s.error), s.error)
    del os.environ["FAKE_BUSY_PD2"]

    # updater: zip validation rejects corrupt/missing-exe zips
    print("== updater zip validation ==")
    import zipfile as _zf
    import tempfile as _tf
    from diskwise import updater as upmod
    with _tf.TemporaryDirectory() as td:
        badzip = Path(td) / "bad.zip"
        badzip.write_bytes(b"not a zip at all")
        okzip = Path(td) / "ok.zip"
        with _zf.ZipFile(okzip, "w") as zf:
            zf.writestr("DiskWise.exe", b"MZ" + b"\0" * 64)
        good = upmod._extract_new_exe(str(okzip), Path(td))
        bad = upmod._extract_new_exe(str(badzip), Path(td))
        check("updater extracts exe", good is not None and good.name == "DiskWise.exe", good)
        check("updater rejects corrupt zip", bad is None, bad)
    check("updater version compare", upmod.is_newer("v1.2.0", "1.1.0"))
    check("updater version not newer", not upmod.is_newer("v1.1.0", "1.1.0"))
    check("updater asset pick win", upmod.pick_asset(
        {"assets": [{"name": "DiskWise-win64.zip"},
                    {"name": "DiskWise-linux64.zip"}]})["name"]
        == ("DiskWise-win64.zip" if sys.platform == "win32"
            else "DiskWise-linux64.zip"))

    del os.environ["DW_SMARTCTL"]
    print(f"PASSED {PASS}  FAILED {FAIL}")
else:
    print("(fake smartctl not executable - windows path tests skipped)")

sys.exit(1 if FAIL else 0)
