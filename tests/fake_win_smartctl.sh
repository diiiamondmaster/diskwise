#!/bin/sh
# Fake Windows smartctl for testing DiskWise's Windows code paths on Linux.
# Emulates: --scan / --scan-open (including the '# ... open failed' comment
# lines real smartctl prints for drives it cannot open), -a queries on
# pd0 (ATA HDD), pd1 (NVMe), pd2 (USB bridge needing -d auto), and the
# "Unable to detect device type" error when no -d is given for pd2.
#
# Env knobs:
#   FAKE_NO_SCAN=1      -> scans return nothing (non-elevated Windows)
#   FAKE_NO_SMARTCTL=1  -> exit 127 for everything (not installed case)
#   FAKE_BUSY_PD2=1     -> pd2 exists but is BUSY: scan-open reports it as
#                          an open-failed comment line (merge-logic test)

if [ "$FAKE_NO_SMARTCTL" = "1" ]; then exit 127; fi

args="$*"

# ---- scan -----------------------------------------------------------------
case "$args" in
  *--scan-open*)
    if [ "$FAKE_NO_SCAN" = "1" ]; then
      # non-elevated: nothing opens at all
      exit 0
    fi
    echo '/dev/pd0 -d ata # /dev/pd0, ATA device'
    echo '/dev/pd1 -d nvme # /dev/pd1, NVMe device'
    if [ "$FAKE_BUSY_PD2" = "1" ]; then
      echo '# /dev/pd2 -d usbjmicron # /dev/pd2, ATA device open failed: Permission denied'
    else
      echo '/dev/pd2 -d usbjmicron # /dev/pd2, ATA device'
    fi
    exit 0
    ;;
  *--scan*)
    if [ "$FAKE_NO_SCAN" = "1" ]; then
      exit 0
    fi
    echo '/dev/pd0 -d ata # /dev/pd0, ATA device'
    echo '/dev/pd1 -d nvme # /dev/pd1, NVMe device'
    echo '/dev/pd2 -d usbjmicron # /dev/pd2, ATA device'
    exit 0
    ;;
esac

# ---- query ----------------------------------------------------------------
case "$args" in
  *" pd0"*|*"pd0 "*|*pd0*)
    cat <<'OUT'
{
  "model_family": "Seagate Barracuda",
  "model_name": "ST4000DM004-2CV104",
  "serial_number": "ZCT4AFLK",
  "firmware_version": "0001",
  "user_capacity": {"bytes": 4000787030016},
  "rotation_rate": 5425,
  "smart_status": {"passed": true},
  "ata_smart_attributes": {"table": [
    {"id": 5,  "name": "Reallocated_Sector_Ct", "value": 100, "worst": 100, "thres": 10,  "raw": {"value": 0, "string": "0"}},
    {"id": 9,  "name": "Power_On_Hours",        "value": 99,  "worst": 99,  "thres": 0,   "raw": {"value": 23412, "string": "23,412"}},
    {"id": 12, "name": "Power_Cycle_Count",     "value": 99,  "worst": 99,  "thres": 0,   "raw": {"value": 421, "string": "421"}},
    {"id": 194,"name": "Temperature_Celsius",   "value": 118, "worst": 96,  "thres": 0,   "raw": {"value": 34, "string": "34 (Min/Max 20/48)"}},
    {"id": 197,"name": "Current_Pending_Sector","value": 100, "worst": 100, "thres": 0,   "raw": {"value": 0, "string": "0"}}
  ]}
}
OUT
    exit 0
    ;;
  *" pd1"*|*"pd1 "*|*pd1*)
    cat <<'OUT'
{
  "model_name": "Samsung SSD 990 PRO 1TB",
  "serial_number": "S6Z1NJ0R123456",
  "firmware_version": "1B2QJXA7",
  "user_capacity": {"bytes": 1000204886016},
  "smart_status": {"passed": true},
  "nvme_smart_health_information_log": {
    "critical_warning": 0,
    "temperature": 41,
    "available_spare": 100,
    "available_spare_threshold": 10,
    "percentage_used": 9,
    "data_units_written": 3145728,
    "data_units_read": 6291456,
    "power_cycles": 512,
    "power_on_hours": 4100,
    "unsafe_shutdowns": 8,
    "media_errors": 0
  }
}
OUT
    exit 0
    ;;
  *" pd2"*|*"pd2 "*|*pd2*)
    if [ "$FAKE_BUSY_PD2" = "1" ]; then
      echo "smartctl: open device: /dev/pd2 failed: Permission denied" >&2
      exit 2
    fi
    # USB bridge: plain query fails like real smartctl does, -d auto works
    case "$args" in
      *"-d auto"*|*"-d usbjmicron"*)
        cat <<'OUT'
{
  "model_family": "Western Digital Elements",
  "model_name": "WDC WD20 Elements 2TB",
  "serial_number": "WX1D4A9977RT",
  "user_capacity": {"bytes": 2000398934016},
  "rotation_rate": 5400,
  "smart_status": {"passed": true},
  "ata_smart_attributes": {"table": [
    {"id": 5,  "name": "Reallocated_Sector_Ct", "value": 134, "worst": 134, "thres": 140, "raw": {"value": 66, "string": "66"}},
    {"id": 9,  "name": "Power_On_Hours",        "value": 90,  "worst": 90,  "thres": 0,   "raw": {"value": 18811, "string": "18,811"}},
    {"id": 194,"name": "Temperature_Celsius",   "value": 112, "worst": 100, "thres": 0,   "raw": {"value": 38, "string": "38"}},
    {"id": 197,"name": "Current_Pending_Sector","value": 100, "worst": 100, "thres": 0,   "raw": {"value": 12, "string": "12"}}
  ]}
}
OUT
        exit 0
        ;;
      *)
        echo "/dev/pd2: Unable to detect device type" >&2
        echo "Please specify device type with the -d option." >&2
        echo
        echo "Use smartctl -h to get a usage summary" >&2
        exit 1
        ;;
    esac
    ;;
esac
exit 0
