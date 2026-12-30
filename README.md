# XMG Backlight Installer

> [!IMPORTANT]
> **Superseded by [XMG Control Center for Linux](https://github.com/Darayavaush-84/XMG-Control-Center-Linux)**
>
> On the **XMG NEO 15 (E20)**, the new app brings keyboard lighting, the front light bar, hardware profiles and fan monitoring together in KDE Plasma.
>
> Before switching, [check your hardware](https://github.com/Darayavaush-84/XMG-Control-Center-Linux#tested-hardware). The new app supports the ITE 8291 keyboard with USB ID `048d:6004`, revision `0003`. The other USB IDs listed below are specific to this installer.
>
> [Download the latest Control Center](https://github.com/Darayavaush-84/XMG-Control-Center-Linux/releases/latest) · [Installation guide](https://github.com/Darayavaush-84/XMG-Control-Center-Linux/blob/main/INSTALL.md)

XMG Backlight Installer deploys XMG Backlight Management, a PySide6 GUI for
ITE 8291 RGB keyboard controllers used in XMG/Tongfang laptops. Release
2.6.0-rc5 uses one user service and three capability-driven backends: TUXEDO
Control Center D-Bus, the kernel LED interface, and exclusive direct USB. It
ships its own audited driver wheel and never falls back to an unrelated
`ite8291r3-ctl` installation.

The low-level driver is derived from
[`pobrn/ite8291r3-ctl`](https://github.com/pobrn/ite8291r3-ctl) 0.4. Thanks to
Barnabás Pőcze and all upstream contributors for their work.

![XMG Backlight Management](gui.png)

## What is bundled

| Path | Purpose |
| --- | --- |
| `driver/` | Source and GPLv2 license of the bundled driver fork. |
| `vendor/` | Versioned driver and pyusb wheels plus their SHA-256 manifest. |
| `source/xmg_backlight/` | GPLv3 GUI, backend coordinator, persistence, automation, and diagnostics. |
| `installer_lib/` | Artifact, ownership, transaction, process, and udev logic. |
| `tests/` | Headless logic and integration tests. |
| `install.py` | Transactional system installer and uninstaller. |

The bundled driver currently accepts only these explicit device/revision
combinations:

| USB ID | Revision |
| --- | --- |
| `048d:6004` | `0003` |
| `048d:6006` | `0003` |
| `048d:600b` | `0003` |
| `048d:ce00` | `0003` |

An unknown product or revision is rejected rather than treated as compatible.

## Requirements

- Linux with udev, libusb, systemd user sessions, login1, and UPower D-Bus.
- Python 3.10 or newer with the `venv` module and pip.
- Root privileges for the system installation.
- Network access to install the pinned `PySide6==6.11.0` GUI dependency.

The driver and pyusb wheels are local repository artifacts and are installed
offline with `--no-index --no-deps`. Runtime packages are never installed into
the system Python.

The coordinator enforces one hardware owner. It prefers TCC D-Bus, then a
writable kernel LED interface, and uses direct USB only when neither USB
interface has a kernel owner other than the generic `usbhid` binding, which the
bundled driver detaches as upstream does. It never detaches any other driver,
and never binds, unbinds, blacklists, or loads a kernel module. A detected kernel interface without a secure write
channel is reported as blocked; direct USB is not attempted behind it.

Current TCC/kernel support covers power, brightness, static RGB, and per-key
RGB zones. Firmware animations remain stored in profiles but are not applied
until the exclusive USB backend is available. No profile is silently converted
or deleted.

Runtime architecture:

```text
GUI / tray / resume / AC-battery automation
                    |
                    v
          xmg-backlightd (user D-Bus)
                    |
       TCC D-Bus | sysfs | isolated USB driver
```

## Installation

```bash
git clone https://github.com/Darayavaush-84/xmg_backlight_installer.git
cd xmg_backlight_installer
sudo python3 install.py
```

The installer preserves a dedicated environment at:

```text
/usr/local/lib/xmg-backlight-venv
```

For every installation or upgrade it creates a fresh temporary venv, validates
the pinned GUI dependency and bundled driver, rewrites generated venv metadata
for the final path, and validates the committed environment again. The venv,
application package, wrappers, desktop entry, udev rule, and ownership manifest
are replaced through a rollback-capable filesystem transaction.
Immediately before that transaction, the installer safely identifies, closes,
and waits for any running GUI instance; unrelated Python processes are ignored.

The ownership manifest is stored at
`/var/lib/xmg-backlight/install-manifest.json`. It records exact hashes for
managed files and complete directory trees. Existing unowned or locally
modified targets are refused.

The installed USB rule is `/etc/udev/rules.d/70-xmg-backlight.rules`. It uses
`TAG+="uaccess"`, so access is granted to the active local session without a
world-writable `0666` device node.

Use `--skip-update-check` only when intentionally installing this checked-out
version without consulting the latest GitHub release metadata.

## Uninstallation

The default operation removes the managed system application and user
integrations for the invoking desktop user, while retaining the dedicated venv
and user profiles:

```bash
sudo python3 install.py --uninstall
```

Additional explicit scopes are available:

```bash
# Also remove the dedicated application venv, installer state, and logs
sudo python3 install.py --uninstall --purge

# Also remove the invoking user's profiles/settings
sudo python3 install.py --uninstall --purge-user-data

# Remove managed integrations for every desktop user, preserving profiles
sudo python3 install.py --uninstall --all-users

# Purge profiles/settings and integrations for every desktop user
sudo python3 install.py --uninstall --purge-user-data --all-users

# Full system and all-user purge
sudo python3 install.py --uninstall --purge --purge-user-data --all-users
```

Destructive flags without `--uninstall` are rejected. Before removing anything,
the uninstaller checks every requested target; a modified or unowned artifact
aborts the operation. For each selected user it stops and disables only managed
XMG Backlight services, removes their units and enablement links, and reloads
the reachable user service manager before deleting the application code.
System files and directories are removed transactionally. `--purge` also
removes safely owned installer state and logs; unknown content is preserved and
reported. There is no global-pip cleanup and no package-uninstall fallback.

## Profiles and persistence

Profiles, preferences, and AC/battery assignments live in one private,
locked document:

```text
~/.config/backlight-linux/state.json
```

Release 2.6.0-rc5 preserves the one-time migration of the older `profile.json`
and `settings.json` documents
once. Writes use a unique temporary file, `fsync`, and atomic replacement.
Profile revisions prevent stale writers from overwriting newer state. Renaming
or deleting a profile updates its power assignments in the same atomic commit.

If a power state has no assigned profile, automation performs no change; it
does not silently apply another profile.

## Coordinator, resume, and power automation

Hardware access and both automation features use one user unit:

```text
xmg-backlight.service
```

The daemon owns `org.xmg.Backlight` on the user bus, serializes every operation,
and listens to login1 `PrepareForSleep(bool)` and UPower `PropertiesChanged`.
It restores the active profile once when it starts unless AC/battery automation
is enabled; opening the GUI only reads the current backend and keyboard state.
It does not synthesize user `sleep.target` units, poll the clock, or guess that
a time jump means resume. GUI and automation never access USB, sysfs, or TCC
directly.

Useful diagnostics:

```bash
systemctl --user status xmg-backlight.service
journalctl --user -u xmg-backlight.service -b
ite8291r3-ctl query --devices
```

The GUI log export creates an atomic ZIP containing the unified state,
installer log when readable, backend probes/capabilities/state, coordinator
journal, activity buffer, and a `collection-report.json` that lists collection
errors explicitly.

## Development and verification

Run the complete headless suite from the repository root:

```bash
python3 -m unittest discover -s tests -v
python3 -m compileall -q install.py installer_lib source driver/src tests
```

The suite covers backend priority and blocked states, TCC payload validation,
sysfs batching, the usbhid-only detach invariant, persistence and migration, profile
transformations, automation events, service ownership, diagnostics, installer
transactions, artifact tampering, udev security, venv relocation, and offline
wheel installation.

To rebuild the driver wheel, build from `driver/`, replace only the matching
artifact under `vendor/`, and update its SHA-256 in `vendor/manifest.json`.

## License

- GUI and installer: GNU GPL v3.0-only; see [`LICENSE`](LICENSE).
- Bundled `ite8291r3-ctl` fork: GNU GPL v2.0-only; see
  [`driver/LICENSE`](driver/LICENSE).

The GPLv2 driver remains a separate command-line process. Only the USB backend
inside `xmg-backlightd` launches it; the GPLv3 service does not import or link
its Python package, and the GUI communicates only with the service D-Bus API.
