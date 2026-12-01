# The DiskWise update system

DiskWise updates itself from this repository's GitHub Releases — no
reinstall, no download page.

## How it works

1. The **⤓ Update** button in the header (or *Settings → Behavior →
   Check for updates on launch*) calls
   `GET /repos/diiiamondmaster/diskwise/releases/latest` on the public
   GitHub API — read-only, no authentication, no telemetry.
2. The response's `tag_name` (e.g. `v1.1.0`) is compared with the
   running version using proper semver tuple comparison
   (`v1.10.0 > v1.9.0`, not string compare).
3. If newer, DiskWise picks the asset for the platform it's running on
   (`DiskWise-win64.zip` on Windows, `DiskWise-linux64.zip` on Linux)
   and shows a toast. Click ⤓ again to download (progress shows on the
   button) and apply.
4. **Apply + restart:**
   - **Packaged build (DiskWise.exe / DiskWise binary):** DiskWise
     writes a tiny helper script next to the executable, exits, the
     helper waits 2 seconds, extracts the new zip over the install
     folder, relaunches DiskWise, and deletes itself and the zip.
   - **Running from source:** the zip is extracted over the checkout
     (skipping `.git`, `.github`, `docs`) and the app restarts.
5. If anything fails (offline, rate-limited, no asset), a toast shows
   the reason and the app keeps running normally — an update is never
   forced.

## Security notes

- Downloads come over TLS from `github.com`/`objects.githubusercontent.com`.
- The updater only **replaces files** — it never runs code from the
  release body.
- Nothing is sent anywhere: the check is one anonymous GET.
- If you'd rather update manually, grab the zip from
  [Releases](https://github.com/diiiamondmaster/diskwise/releases) and
  extract it over your install — the updater is a convenience, not a
  requirement.

## For maintainers: cutting a release

1. Bump `VERSION` in `src/diskwise/__init__.py`.
2. Commit, then tag: `git tag v1.X.Y && git push --tags`.
3. The `release` GitHub Actions workflow runs the test suite, builds
   both platform zips with PyInstaller, smoke-runs the Linux binary in
   Xvfb, and attaches both zips to a new GitHub Release.
4. Users' ⤓ buttons light up on their next check.
