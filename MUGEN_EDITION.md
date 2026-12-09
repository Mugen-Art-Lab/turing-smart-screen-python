# Turing System Monitor — Mugen Art Lab Edition 0.1.0 preview

An independent community fork of **turing-smart-screen-python**, originally created by Matthieu Houdebine (mathoudebine) and its contributors. The original source headers, AUTHORS, COPYRIGHT and GPL-3.0-or-later license are retained. The additions in this preview are also GPL-3.0-or-later. This is not an official upstream release or manufacturer product.

- Upstream: https://github.com/mathoudebine/turing-smart-screen-python
- Fork: https://github.com/Mugen-Art-Lab/turing-smart-screen-python
- Pinned integration base: `fix/usb-location-binding-resume`, `2610659f214d2e7255d61db49f920dafea6c55be` (2026-11-06)
- Proposed working branch: `fix/usb-disconnect-recovery`
- Edition version: `0.1.0` preview (separate from upstream version numbering).

## Optional connection recovery

In **USB settings...**, enable the existing physical USB connector binding and select **Keep running when display is disconnected**. Save the main configuration. The option defaults to off and applies only on Windows with Rev.A and a non-empty bound USB location. No other COM is used as fallback.

The monitor retains its tray process while the screen is missing. A single recovery worker owns serial operations. It tries the bound connector about every three seconds, checks the currently resolved COM while connected, uses finite read/write timeouts, drops stale queued work and reinitializes the scene before restarting live sensor rendering. The first connection and connection loss can trigger a single hardware reset per outage, respecting RESET_ON_STARTUP. Ordinary resume without serial faults restores the scene without an additional reset. Shutdown and sleep interrupt the retry/reset delay and attempt screen-off only when the bound connection is available. If Windows suspends before the display accepts screen-off, the application cannot guarantee darkness.

The optional key, written by Configure on save, is:

```yaml
display:
  KEEP_RUNNING_ON_DISCONNECT: true
```

This is an addition to the existing `display:` mapping, not a replacement for it. The builder does not edit the existing configuration. The default is false when absent.

Tray status: amber = Waiting for display; blue = Reconnecting; green = Connected; grey = Suspended/Stopping. Connected means the bound serial port was opened and the initialization and static redraw writes completed without a reported transport error. Classic Turing Rev.A hardware does not acknowledge HELLO, so it is not proof of firmware-level rendering. A hardware fault may still require physically unplugging/replugging the cable. The application is intended to recover automatically after this.

## Verification

The developer-side tests use fake hardware and include startup without display, COM change, stale queue prevention, long-interval sensor refresh, serial timeout, suspend/resume and shutdown during a reset. The build kit validates the exact source blob IDs and compiles the patched Python syntax, runs the core and mocked transport tests, and then builds with the fork's Windows PyInstaller spec. A real Windows build and hardware tests are still required before treating this preview as stable.

## GitHub edition builds

`MAL_VERSION` is the canonical edition version (currently `0.1.0-preview.2`).
The Windows workflow builds normal and debug portable ZIPs, an isolated normal
installer and SHA256 manifests. It runs on pushes to `edition/**`, `main` and
`fix/usb-disconnect-recovery`, or manually once on the default branch. The first
build is an artifact, not a public release. The installer uses a different AppId
and installation directory from upstream. No local configuration is published.

After hardware validation and merging the edition into `main`, explicitly create
and publish a pre-release with tag `mal-v0.1.0-preview.2` at the validated commit.
The workflow checks the tag against `MAL_VERSION`, rebuilds the exact commit, and
attaches the assets only if both variants succeed. Inherited upstream release
workflows skip `mal-v` tags. No release is created automatically.

For upstream contributions, create a new topic branch from the current upstream
base, cherry-pick or adapt only the relevant commits, and open a focused PR. Keep
existing external PR branches unchanged. Original upstream documentation remains
in README.md below the edition introduction.

## Edition appearance and CI maintenance

The lavender monitor icon is a colour adaptation of Anu Rocks' original
CC BY 3.0 icon (see res/icons/monitor-icon-17865/AUTHOR.md and LICENSE).
The original files remain intact. The Windows build generates derivative
PNG/BMP/ICO files with attribution in res/icons/mal-monitor using
`python -m tools.prepare_mal_icons`. Status indicator colours are unchanged.
Portable and installer downloads are separate artifacts. Theme examples
are excluded from packaged binaries, as in the original upstream workflow.

The config guard permits only unchanged YAML values or explicitly approved
inert schema additions; manually review comments and other files for secrets.
Dependency Review still requires the fork's Dependency graph to be enabled and
accessible. It runs for dependency manifest changes, not unrelated source PRs.
Linux compatibility checks retain Python 3.9 and 3.14 on Ubuntu 24.04.
