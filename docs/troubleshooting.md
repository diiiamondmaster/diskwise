# Troubleshooting DiskWise

## Windows shows no drives (or an empty card grid)

Three common causes, in order of likelihood — DiskWise surfaces each one
in a banner at the top of the window:

1. **smartmontools not installed.** DiskWise reads SMART through
   `smartctl`. If it's missing you'll see a banner with an **Install
   smartmontools** button — click it. It downloads the official
   `smartmontools-7.5.win32-setup.exe` from the smartmontools GitHub
   release and runs it silently. No winget needed, so this works on
   Tiny11 and other stripped-down Windows builds. (Manual alternative:
   `winget install smartmontools.smartmontools`, or the installer from
   [smartmontools.org](https://www.smartmontools.org/wiki/Download).)
   After installing, click ↻ Refresh; if the banner persists, restart
   DiskWise so the updated PATH is picked up.
2. **Not elevated.** SMART passthrough needs an admin handle on Windows.
   Since v1.2.0 `DiskWise.exe` carries a `requireAdministrator` manifest,
   so Windows asks for admin at launch and the app always starts
   elevated. If you run from source (`python -m diskwise`), DiskWise
   relaunches itself elevated automatically; if you decline the UAC
   prompt, a banner with **Restart as Administrator** stays available.
3. **USB / bridge drives.** Drives behind some USB enclosures don't
   answer plain queries (`Unable to detect device type`). DiskWise
   carries each drive's `-d` directive from the scan and retries with
   `-d auto`; if a specific bridge still fails, that enclosure does not
   pass SMART commands at all — try a different port/enclosure.

For discovery, DiskWise merges the results of `smartctl --scan` and
`smartctl --scan-open` — including drives the latter reports as
"open failed" (busy or permission-blocked, which plain tools silently
drop) — and also probes `pd0`…`pd31` directly on Windows. A drive whose
query fails still gets a card with the error shown; it never silently
vanishes.

## Updating DiskWise

Click **⤓ Update** in the header. If a newer release exists, clicking
again downloads it and installs **in place**: DiskWise exits, a helper
swaps in the new `DiskWise.exe`, and the new version relaunches (the
helper runs elevated on Windows, so the swap works even in
Program-Files-style locations — one UAC prompt). The download is
verified as a valid zip containing `DiskWise.exe` before anything is
replaced. If you'd rather install by hand, grab the zip from the
[Releases](https://github.com/diiiamondmaster/diskwise/releases) page.

## "smartctl not found"

| OS | Command |
|---|---|
| Windows | use the in-app **Install smartmontools** button, or `winget install smartmontools.smartmontools` |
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
- `%LOCALAPPDATA%\Programs\smartmontools\bin\smartctl.exe` (per-user install)
- `C:\ProgramData\chocolatey\bin\smartctl.exe`
- anywhere on `PATH`

## The UI looks pixelated / blurry

DiskWise enables Windows per-monitor DPI awareness before the UI starts
and auto-scales fonts to your display (150% scaling → 1.5× fonts). If it
still looks off: Settings → UI scale, and set an explicit value. On very
old GPU/driver combinations Tk may still rasterize some glyphs at 96 DPI
— a driver update fixes that.

## Hiding drives

Click the **⨯** in the top-right corner of any drive card to hide it —
handy for card readers, USB sticks you never want to see, or a drive you
already know is dying. Hiding is stored **by drive serial number**
(falling back to WWN, then device name), so a hidden USB drive stays
hidden when you replug it, move it to another port, or its drive letter
changes. Undo in **Settings → Hidden drives → Unhide**. Hidden drives
are still polled; unhide to see them again.

## "Permission denied" / cards say "no data"

SMART queries need privileges:

- **Windows**: run `DiskWise.bat` (it requests elevation via UAC), use
  the in-app *Restart as Administrator* button, or right-click
  `DiskWise.exe` → *Run as administrator*.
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
verdict, not Windows'. The detail view's **What's wrong** panel explains
every problem DiskWise found, in plain English.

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
