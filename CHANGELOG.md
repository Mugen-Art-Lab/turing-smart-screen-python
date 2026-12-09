# Mugen Art Lab Edition changelog

Edition versioning is independent of the upstream project. The upstream authors,
source notices, AUTHORS, COPYRIGHT and GPL-3.0-or-later license remain intact.

## 0.1.0-preview.1 — unreleased

### Integrated from the fork

- Restore Rev.A orientation and the static scene after Windows resume.
- Optional Windows physical USB connector binding with safe COM resolution.
- Separate USB settings dialog and guarded fallback COM selection.
- CPU clock/temperature/percentage resilience and periodic task diagnostics.
- Bounded post-resume scene replay after serial write errors.

### New in the edition preview

- Optional keep-running/reconnect mode for physically bound Windows Rev.A displays.
- Wait for a missing connector; restore the scene and current sensor values on reconnect.
- Bound the queue and discard stale-generation jobs; report connection status in the tray.
- Separate edition branding and installer identity.
- Windows x64 GitHub Actions: core/regression tests, normal and debug portable packages,
  isolated installer and SHA256 checksums. Release assets attach only on a published MAL tag.

### Validation status

Preview, not a stable release. The GitHub Windows build and real hardware tests must
pass before promotion to stable. The classic Rev.A protocol does not acknowledge HELLO;
connection status is not a firmware-level guarantee of rendering.
