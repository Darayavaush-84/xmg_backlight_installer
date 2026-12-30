# Changelog

## v2.6.0 (2026-12-30)

> [!IMPORTANT]
> **Superseded by [XMG Control Center for Linux](https://github.com/Darayavaush-84/XMG-Control-Center-Linux) on the XMG NEO 15 (E20).**
>
> The new app supports the ITE 8291 keyboard with USB ID `048d:6004`, revision `0003`. [Check your hardware](https://github.com/Darayavaush-84/XMG-Control-Center-Linux#tested-hardware) before switching. [Download the latest Control Center](https://github.com/Darayavaush-84/XMG-Control-Center-Linux/releases/latest).

This stable release has the same functionality as v2.6.0-rc5.

### Changes since v2.1.0

* One user service handles keyboard lighting, resume and AC/battery profiles. It checks TUXEDO Control Center first, then the kernel LED interface, then direct USB.
* The bundled driver adds support for `048d:600b` revision `0003` and only detaches generic `usbhid`.
* Opening the window leaves the keyboard unchanged. Saved effects are preserved when the active backend cannot apply them.
* Fixed a profile watcher loop that could keep a CPU core busy. Improved upgrades, autostart, diagnostics and removal.

All 95 automated tests passed on the release archive. This version was not retested on physical keyboards.

## v2.6.0-rc5 – 2026-08-17

- Fixed autostart ownership validation for the managed disabled desktop-entry
  representation written by desktop environments (`Hidden=true` and
  `X-GNOME-Autostart-enabled=false`). It can now be safely enabled or removed,
  while unrelated same-name files remain protected.

## v2.6.0-rc4 – 2026-08-17

- Made GUI configuration strictly capability-driven. Unsupported firmware
  effects can no longer be selected, a single supported mode locks the effect
  selector, and brightness, power, color, and Apply controls follow the active
  backend's declared capabilities.
- Preserved unsupported modes in saved profiles without silently converting or
  deleting them when TCC is active.

## v2.6.0-rc3 – 2026-08-17

- Made GUI startup read-only: opening the window no longer reapplies the active
  profile or rewrites all TCC keyboard zones.
- Moved the one-time active-profile restore to coordinator startup. When
  AC/battery automation is enabled it remains authoritative, with no fallback
  to the active profile when the current power state has no assignment.
- Installer upgrades now pause only an already-running managed coordinator and
  restart it after commit, or after rollback on failure, so new service code is
  activated without a reboot.

## v2.6.0-rc2 – 2026-08-17

- Fixed a GUI event loop that could consume an entire CPU core and drive the
  cooling fans at full speed. Profile changes now watch only the atomic state
  file instead of the configuration directory containing the app's own lock
  files.
- Added regression coverage for exact-file watching and stable watcher reuse.

## v2.6.0-rc1 – 2026-08-16

- Added one authoritative `xmg-backlightd` user D-Bus service; GUI, tray,
  resume, and AC/battery automation are clients and no longer access hardware.
- Added capability-driven TCC D-Bus, kernel sysfs, and exclusive USB backends
  with strict blocked states and no unsafe backend traversal.
- Restricted kernel detach to the generic `usbhid` binding that every stock
  system attaches to the controller. The bundled 0.4.post2 driver refuses any
  other kernel owner (such as `ite_8291`) and releases libusb resources
  explicitly.
- Added TCC static/per-key RGB and brightness mapping, sysfs numeric zone
  discovery with buffered frames, and non-destructive unsupported-effect
  handling.
- Removed the old CLI execution layer, restore helper, and separate automation
  daemon from the application package.
- Added backend status/redetection to the GUI and backend state to diagnostic
  exports.
- Expanded tests for backend priority, kernel-owner blocking, TCC JSON, sysfs
  batching/finalization, and the wheel-level usbhid-only detach invariant.
- Made uninstall stop and disable the new coordinator and legacy user services
  before removing their units, reload reachable user managers, support
  all-user integration cleanup without forced profile deletion, and remove
  safely owned installer metadata during a full purge.

## v2.5.0-rc1 – 2026-07-20

- Bundled and verified the authoritative `ite8291r3-ctl` 0.4.post1 driver with explicit `048d:600b` revision `0003` support and no driver fallback to PyPI.
- Rebuilt installation and uninstallation around a staged dedicated venv, atomic filesystem transactions, full ownership hashes, correct runtime permissions, safe automatic GUI shutdown, and secure `uaccess` udev rules.
- Replaced polling and synthetic sleep targets with one event-driven login1/UPower automation service.
- Unified settings, profiles, and power assignments in locked atomic state with migration and conflict detection.
- Serialized and bounded hardware work, corrected zero-brightness/state verification, and made GUI results reflect completed commands.
- Added substantial headless logic/integration coverage, atomic diagnostics, and assorted minor GUI, reliability, packaging, and maintenance fixes.

## v2.1.0 – 2026-05-11
### Installer
- Fixed udev device ID parsing for `ite8291r3-ctl query --devices` output like `048d:6004 ...`, restoring automatic udev rule setup.
- Updated installer deployment and launchers to run the application package via Python modules instead of top-level scripts.

### Maintenance
- Split installer version parsing and udev helpers into small `installer_lib` modules to make future changes easier to test and review.
- Reorganized the GUI, restore helper, power monitor, translations, and shared helpers into a proper `xmg_backlight` application package.
- Split the GUI window behavior into focused mixins for language, activity log, tray, device sync, theme, profiles, automation, and effects handling.
- Added `unittest` coverage for version parsing, udev parsing/rule generation, and restore command construction.

### Documentation
- Added a distribution support matrix covering Fedora/RHEL-like, Arch-like/CachyOS, Debian/Ubuntu-like, and other systemd-based distributions.

## v2.0.0 – 2026-01-24
### Installer
- Added experimental support for Ubuntu
- Update check is now notify-only: show a readable changelog, link to the repo, and prompt whether to continue. Auto-download/execution of the updated installer has been removed for safety.
- Install dependencies into a dedicated virtual environment under /usr/local/lib/xmg-backlight-venv, avoiding nesting virtual environments when the installer runs inside a venv.
- Add a driver wrapper at /usr/local/bin/ite8291r3-ctl that runs the venv CLI.
- Detect legacy global ite8291r3-ctl/pyusb/PySide6 installs, list files, and prompt before removal.
- Save installer metadata to /var/lib/xmg-backlight/installer-state.json for future upgrades/uninstalls.
- Automatically attempt to install venv prerequisites on Ubuntu (python3-venv/python3-pip) and Fedora/RHEL-like (python3-pip) if missing.
- Ensure consistent abort-by-default prompt when no compatible hardware is detected.
- Harden the update extractor against symlinks and unsupported archive entries.
- Uninstall is best-effort; file removal errors are logged and won't abort.

### GUI
- Log export now uses the resolved ite8291r3-ctl path when collecting driver version info.

## v1.7.0 – 2026-01-10
### GUI
- Effect/color/brightness changes are now preview-only and revert when the window is closed and minimized unless saved.
- Added an Apply button to save changes directly from the Effects & colors section.
- You can save the new profile via the Save button in Quick profiles.
- Unsaved changes are flagged on the Save button and prompt on profile switch.
- Added a language selector (EN/IT/DE/ES/FR) with automatic system-language detection and English fallback.
- Moved UI strings into translation files to support localized labels, dialogs, and notifications.

## v1.6.0 – 2026-01-06
### Installer
- Added a pre-install update check that detects newer GitHub releases and can download and run the updated installer.
- Added automatic udev rule setup to grant non-root access to the keyboard device (fixes "unknown hardware" in the GUI)

## v1.5.0 – 2026-01-05
### GUI
- Cosmetic polish across the main layout and cards.
- Moved power-based profiles to the left column to optimize space.
- Activity log now opens in a floating window that auto-sizes.
- Activity log keeps the last 100 lines in memory and includes them in exports.
- Power monitor now applies the correct AC/battery profile at startup, not only on transitions.

## v1.4.0 – 2026-01-04
### Installer
- Resume restore now uses the GUI-managed user service only (system-level hooks are no longer installed).
- Partial uninstall now removes per-user services and autostart entries to avoid stale launchers.
- The installer now closes any running GUI instance before install/uninstall.
- The installer now saves logs to `/var/log/xmg-backlight/installer.log`.
- Launcher/autostart now use the same Python interpreter used to run the installer.
- Pip dependencies are installed only if missing (no forced upgrades).

### GUI
- Log exports now include the installer log when available.
- Sync device state when opening/activating the GUI or interacting with the system tray (click/menu), logging the result in the activity log.
- Enabling resume restore no longer triggers an immediate profile restore.

## v1.3.0 – 2026-01-03
### Installer
- Added `--purge` flag for `--uninstall` to also remove pip packages (ite8291r3-ctl, PySide6, shiboken6).
- Added `--purge-user-data` flag to remove user profiles, systemd user services, and autostart entries.
- Interactive uninstall: when run without flags, prompts user to choose between partial or full removal.
- Full uninstall now removes all user-created files: `~/.config/backlight-linux/`, `~/.config/systemd/user/keyboard-backlight-*`, and `~/.config/autostart/keyboard-backlight-*`.
- Increased resume hook delay from 5s to 8s for better USB stability after suspend.

### GUI
- Added "Export logs" button to collect all logs (resume hook, power monitor, config files) into a ZIP file for easy troubleshooting.

## v1.2.1 – 2026-01-02
### GUI
- Added a GitHub shortcut button in the hero card linking to the repository.
- Unified power monitor log messages to English for consistent diagnostics.

## v1.2.0 – 2026-01-02
### New features
- **Profiles menu in system tray**: Switch between profiles directly from the tray icon without opening the GUI.
- **Power-based profiles**: Configure different profiles for AC and battery power. The power monitor automatically switches to the appropriate profile when the power source changes.
- **New profile button**: Added "New…" button to create a fresh profile with default settings.

### GUI
- Added "On AC" and "On Battery" dropdowns in the Smart automations section to assign profiles per power source.
- Tray menu now shows all available profiles with a checkmark on the active one.
- Dark mode now applies consistently to all dialogs (QMessageBox, QInputDialog).

### Fixes
- Fixed `restore_profile.py` not reading the active profile correctly from the new multi-profile JSON structure.

## v1.1.1 – 2026-01-02
### Installer
- Added `--uninstall` option to cleanly remove all installed files and configurations.
- Implemented log rotation for `/tmp/xmg-backlight-resume.log` (auto-truncates at 512 KB).

### GUI stability fixes
- Fixed lock file not being released on application exit (could cause "already running" errors after crash).
- Fixed race condition in profile file watcher (check for ignore flag before re-watching).
- Wrapped main execution in `if __name__ == "__main__":` guard for safe module imports.
- Added cleanup of orphan `.tmp` files when profile/settings write fails.
- Removed unused `label_text` variables in refresh functions.
- Added error handling in `on_profile_file_changed` and `on_profile_directory_changed`.

## v1.1 – 2026-01-01
- Updated installer with smarter file deployment, hardware probing, and cleanup when aborted.
- Added system tray icon with quick actions and notification controls in the GUI.

## v1.0 – 2026-01-01
- Initial public release.
