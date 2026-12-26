# Veneer — Desktop Customization Manager for Windows 10

Browses themes, cursors, icons, sounds, wallpapers and taskbar tweaks from open sources,
applies them in one click and **rolls back from a snapshot in one click**.
Rust core (windows-rs, PyO3) + Python UI (PySide6, httpx, SQLite). No third-party
customization tools are launched or required.

## Download

**Release:** [Veneer v0.2.0](https://github.com/AshSlave1/Veneer/releases/latest)

| File | Size | What it is |
|---|---|---|
| [`Veneer-0.2.0-win-x64-setup.exe`](https://github.com/AshSlave1/Veneer/releases/latest) | ~39 MB | Installer for Windows 10 x64 (recommended) |
| `Veneer-v0.2.0-win-x64.zip` | 50.5 MB (unpacked ~125 MB) | Portable build, no installation |

The SHA-256 is in the release notes; the app only installs an update whose hash matches
the one published with the release.

**Installer:** run `Veneer-0.2.0-win-x64-setup.exe`. It installs into
`%LOCALAPPDATA%\Programs\Veneer` **without an admin prompt** — that is what lets silent
self-updates work without UAC. Your data (snapshots, journal, `config.json`) lives
separately in `%LOCALAPPDATA%\Veneer` and is left untouched on update.

**Portable build:** unzip anywhere and run `Veneer\Veneer.exe`. No Python or Rust needed.
The exe is unsigned, so SmartScreen/antivirus may warn; that is expected.

### Updates

* Veneer checks the latest GitHub release on startup (quietly: just a status-bar line)
  and on demand via the **↻** button in the header.
* The installer is downloaded only when its SHA-256 matches the one published with the
  release; it then runs silently (`/SILENT /CLOSEAPPLICATIONS`), the app closes and the
  files are replaced.
* Startup checks can be disabled with `"check_updates": false` in `config.json`.

**Requirements:** Windows 10 x64, build 1903 (18362) or newer (tested on 19045 / 22H2).
Windows 11 is not supported — the app refuses honestly. Network is only needed for the
catalog; applying packages works offline.

**Four UI palettes** — switchable in the header, each in a dark and a light variant:

| Neon (default) | Aurora |
|---|---|
| ![Dark, Neon palette](docs/screenshot.png) | ![Dark, Aurora palette](docs/screenshot-aurora.png) |

| Ember | Graphite |
|---|---|
| ![Dark, Ember palette](docs/screenshot-ember.png) | ![Dark, Graphite palette](docs/screenshot-graphite.png) |

![Light theme](docs/screenshot-light.png)

## Features

* 7 tabs: Themes, Taskbar, Icons, Cursors, Sounds, Wallpapers, Snapshots.
* SQLite catalog: GitHub, WinCustomize, Yandex.Disk, VK, Telegram, forums, DeviantArt
  (some sources are view-only).
* Catalog search, cards with previews, author, source and a compatibility badge.
* Compatibility check before every apply (OS build/UBR/display version and package format).
* Four UI palettes (Neon, Aurora, Ember, Graphite), each in dark and light variants;
  the choice is remembered.
* Dark / light / system UI theme.
* **Russian and English UI:** the “Language” switcher in the header (or the `language`
  field in `config.json`: `system` / `ru` / `en`). Defaults to the system locale: a Russian
  locale gives Russian, anything else gives English.
* **About** screen (the "i" button in the header): version, licenses (MIT; LGPL-2.1 for
  the `.msstyles` hook) and links to the repository and license texts.
* Apply + rollback journal: `%LOCALAPPDATA%\Veneer\journal.jsonl`.
* All app data lives in `%LOCALAPPDATA%\Veneer` (journal, snapshots, `config.json`, logs).

## Safety and rollback

* No system change without a snapshot: recursive JSON dump of the affected HKCU registry
  keys + backups of modified files, stored in `%LOCALAPPDATA%\Veneer\snapshots\<id>\`.
* Automatic rollback of already-applied steps if any step fails.
* Manual rollback: Snapshots tab → pick a snapshot → Restore.
* Content newer than your OS is rejected; Windows 11 is refused honestly.
* Tokens (GitHub, VK, …) live only in `%LOCALAPPDATA%\Veneer\config.json`, never in code.
* No block-circumvention: unavailable sources are reported as unavailable.

## Known limitations of v0.2.0

* Third-party unsigned `.msstyles` apply through an opt-in theme hook (`native/`, a
  SecureUxTheme v4 fork, LGPL-2.1): install it from the apply dialog, needs administrator
  rights, then a reboot. A live run replacing an already-installed upstream hook has not
  been done yet — see `docs/THEMES.md`.
* Apply cancellation is only honoured during package download, not inside the Rust core call.
* Some catalog cards (macOS zips, Obsidian plugins, exe installers) are rejected with an explanation.
* Sound packs apply only if the `.wav` names match Windows system events.
* Themes for Windows 11 / other OS versions are not applied.
* The live apply+rollback run was done for cursors only (`BlueArchive-Cursors`, see `docs/QA-REPORT.md`).
* VK crawler needs a user token in `config.json`; otherwise the source is marked unavailable.
* The code is unsigned, so the installer and exe trigger SmartScreen warnings. Updates are
  verified against the SHA-256 published with the release, not against a publisher signature.

## Build from source

Requires Rust (rustup, stable MSVC), Python 3.11+ and VS Build Tools with
"Desktop development with C++" (MSVC + Windows SDK).

```powershell
git clone https://github.com/AshSlave1/Veneer.git
cd Veneer
pip install -r requirements.txt
maturin develop --manifest-path core/Cargo.toml
python src/main.py
```

Single-folder distribution: `pyinstaller veneer.spec` → `dist/Veneer/`.

The installer and the zip are built by one command (requires Inno Setup 6,
`winget install -e --id JRSoftware.InnoSetup`); the version comes from `strings.APP_VERSION`:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_installer.ps1
```

It produces `dist\Veneer-<version>-win-x64-setup.exe`, `dist\Veneer-v<version>-win-x64.zip`
and prints the SHA-256 of both. The script publishes nothing.

Full docs and troubleshooting are in **README.md** (Russian).

## License

Project code: MIT (see `LICENSE`). The `native/` folder is a derivative of
[SecureUxTheme 4.0.0](https://github.com/namazso/SecureUxTheme) under **LGPL-2.1**
(see `native/COPYING.LGPL-2.1` and `native/README.md`). In a built distribution
the notices are in `_internal\licenses\` (`THIRD-PARTY-NOTICES.md`).
