# Troubleshooting DiskWise

## "smartctl not found"

DiskWise reads SMART data through `smartctl` from
[smartmontools](https://www.smartmontools.org/). Install it:

| OS | Command |
|---|---|
| Windows | `winget install smartmontools.smartmontools` (or the installer from smartmontools.org) |
| Debian/Ubuntu | `sudo apt install smartmontools` |
| Fedora | `sudo dnf install smartmontools` |
| Arch | `sudo pacman -S smartmontools` |
| openSUSE | `sudo zypper install smartmontools` |

On Windows, sign out and back in once after installing so the updated
PATH reaches GUI apps. On Linux, `smartctl` usually lives in
`/usr/sbin` — make sure that's on PATH, or set `DW_SMARTCTL=/path/to/smartctl`.

DiskWise checks these locations on Windows automatically:

- `C:\Program Files\smartmontools\bin\smartctl.exe`
- `C:\Program Files (x86)\smartmontools\bin\smartctl.exe`
- `C:\ProgramData\chocolatey\bin\smartctl.exe`
- anywhere on `PATH`

## "Permission denied" / cards say "no data"

SMART queries need privileges:

- **Windows**: run `DiskWise.bat` (it requests elevation via UAC) or
  right-click `DiskWise.exe` → *Run as administrator*.
- **Linux**: run with `sudo -E diskwise`, or set up a udev rule +
  sudoers entry so plain `smartctl` works without root:

```
# /etc/sudoers.d/diskwise  (visudo, adjust for your user)
youruser ALL = (root) NOPASSWD: /usr/sbin/smartctl
```

## No drives detected

- Virtual devices (`zram0`, loop devices, LVM volumes) have no SMART
  data — DiskWise skips them by design.
- USB/NVMe-over-enclosure adapters often don't forward SMART commands.
  If an external drive shows empty cards, its bridge chip is the reason.
- Software RAID members may appear twice (as `/dev/sdX` and via the
  controller). That's normal — read the physical device's card.

## A drive shows "Failing" but Windows says it's fine

DiskWise marks a drive failing when the drive's **own self-assessment**
failed (`SMART overall-health: FAILED!`) or a critical attribute is
below its threshold. Back up first, then verify with
`smartctl -a /dev/sdX` (Linux) or `smartctl -a pd0` (Windows) — the
"SMART overall-health self-assessment test result" line is the drive's
verdict, not Windows'.

## The health score differs between polls

Scores use live attribute values (temperature, pending sectors). Small
±1–2 movements are normal. A big drop means a critical attribute
changed — open the drive's detail view to see which one.

## Demo mode

Run `diskwise --demo` (or tick *Demo mode* in Settings) to browse the
UI with 8 fake drives — including one degraded HDD and one failing HDD
— without needing smartctl or real drives. Untick it and hit Refresh to
return to real drives.

## Where are my settings?

- Windows: `%APPDATA%\DiskWise\config.json`
- Linux: `~/.config/diskwise/config.json`

The file is plain JSON with `//` comment support — edit it while
DiskWise is closed, then relaunch.
