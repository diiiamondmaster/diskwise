# DiskWise

# [Download the latest release](https://github.com/diiiamondmaster/diskwise/releases)

Grab **`DiskWise-win64.zip`** (Windows) or **`DiskWise-linux64.zip`** (Linux)
from the Releases page — just the runnable files, no git needed. Extract and
run **`DiskWise.bat`** (Windows) / **`diskwise.sh`** (Linux).

**DiskWise** is a sleek SMART disk-health dashboard for Windows and Linux.
It shows every drive's health score, temperature, and critical SMART
attributes in one customizable window — with live updates and a built-in
updater.

![DiskWise dashboard](docs/screenshot-dashboard.png)

## Features

- **All your drives at a glance** — HDDs, SSDs and NVMe drives in a
  responsive card grid that reflows to any window size or aspect ratio
  (works from 560×420 to 4K ultrawide).
- **Live telemetry** — temperature, health score, critical attributes
  (reallocated sectors, pending sectors, wear, spare space …) polled
  every few seconds with rolling temperature sparklines.
- **Health scoring** — a 0–100 composite score from SMART thresholds plus
  raw error counts, not just pass/fail. Click any card for the full
  attribute table and NVMe controller stats.
- **Fully customizable** — 5 themes (Midnight, Graphite, Daylight,
  Solarized, Rosewood), custom accent color, font picker, UI scale
  (0.75×–1.5×), compact/comfortable/spacious density, °C/°F, poll
  interval, temperature thresholds, drive sort order.
- **In-app updater** — the ⤓ Update button checks this repo's Releases,
  downloads the new version and restarts DiskWise. No reinstall needed.
- **Demo mode** — run with `--demo` to see the UI with 8 fake drives
  (including a failing one) — great for trying themes without drives.

## Quick start

### Windows

1. Install [Python 3.9+](https://www.python.org/downloads/) if you don't
   have it (tick **Add python.exe to PATH**).
2. Install smartmontools (needed to read SMART data):
   `winget install smartmontools.smartmontools`
3. Download **`DiskWise-win64.zip`** from
   [Releases](https://github.com/diiiamondmaster/diskwise/releases),
   extract, run **`DiskWise.bat`** (it asks for admin — SMART data
   needs it).

Or the one-liner in PowerShell (installs Python deps, smartmontools if
missing, the app, and a Start Menu shortcut):

```powershell
irm https://raw.githubusercontent.com/diiiamondmaster/diskwise/main/installer/install-windows.ps1 | iex
```

### Linux

1. You need `python3` with tkinter (`sudo apt install python3 python3-tk`),
   `curl`, `unzip`, and `smartmontools`.
2. Download **`DiskWise-linux64.zip`** from
   [Releases](https://github.com/diiiamondmaster/diskwise/releases),
   extract, run **`diskwise.sh`** (it re-execs with sudo — SMART data
   needs root).

Or the one-liner in a terminal:

```bash
curl -fsSL https://raw.githubusercontent.com/diiiamondmaster/diskwise/main/installer/install-linux.sh | sh
```

### Running from source (developers)

```bash
git clone https://github.com/diiiamondmaster/diskwise.git
cd diskwise
python3 -m diskwise --demo     # fake drives, no smartctl needed
python3 -m diskwise            # real drives (needs smartctl; sudo on Linux)
```

The green `<> Code` → `Download ZIP` path also works — extract it and
run `launcher.sh` (Linux) or `launcher.bat` (Windows) inside.

## Screenshots

| Dashboard | Detail view | Settings |
|---|---|---|
| ![Dashboard](docs/screenshot-dashboard.png) | ![Detail](docs/screenshot-detail.png) | ![Settings](docs/screenshot-settings.png) |

## Why admin/root?

SMART data is exported by the drive firmware to a privileged interface:
raw ATA/NVMe passthrough on Windows needs an elevated handle, and
`/dev/sdX` device nodes on Linux are root-owned. DiskWise reads
through `smartctl` — the same battle-tested tool from
[smartmontools](https://www.smartmontools.org/) — and never writes to
your drives.

## Troubleshooting

- **"smartctl not found"** — install smartmontools (see Quick start), then
  restart DiskWise. On Windows, log out/in once after installing so PATH
  updates.
- **"No drives detected" / empty cards** — run elevated (Windows: allow
  the UAC prompt; Linux: `sudo -E diskwise`). Virtual drives (zram, loop)
  have no SMART data; that's normal.
- **USB / external drives** — some USB adapters don't pass SMART through.
  If a drive shows no attributes, try a different port/enclosure.
- **The updater says "no matching asset"** — the Release for your
  platform is still uploading; retry in a minute.

More in [docs/](docs/) — [troubleshooting](docs/troubleshooting.md),
[the update system](docs/updates.md), and
[the health score explained](docs/health-score.md).

## Development

```bash
python3 tests/test_engine.py      # parser + scoring + updater tests (45 checks)
python3 tests/test_packaging.py   # packaging invariants
python3 tests/ui_harness.py tests/script_layout.py   # headless UI layout tests (Xvfb)
```

Layout is verified at 10 window sizes (560×420 → 3840×1600) with 8 drives.

## License

[MIT](LICENSE) — DiskWise reads SMART data via smartmontools' `smartctl`
and ships no part of it.
