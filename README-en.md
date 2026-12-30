# Veneer — a calmer way to customize Windows 10

Veneer helps you find themes and other Windows customizations, apply them, and undo the changes when you want to. It saves the system state before changing anything and rolls back failed applications when possible.

## Download

[Open the latest Veneer release](https://github.com/AshSlave1/Veneer/releases/latest)

Choose the `.exe` installer or the portable `.zip` build. Python and Rust are not needed to run the app. The installer works without administrator rights.

The app is not code-signed, so Windows SmartScreen or antivirus software may show a warning. Updates come from GitHub and are checked against the published SHA-256 hash.

## What you can customize

Veneer has seven sections: themes, taskbar, icons, cursors, sounds, wallpapers, and snapshots. Search the catalog, inspect the source and compatibility, then apply a package when it fits your system. Some sources are view-only.

The interface is available in Russian and English. Choose a dark or light appearance and one of four palettes: Neon, Aurora, Ember, or Graphite.

### Apply and undo

Veneer creates a snapshot before making changes. If an application fails, it tries to undo the steps that already ran. You can also restore a saved state from the Snapshots tab.

The **Remove** button on an installed card returns the system to the state from before that package was applied. A local journal keeps the action history.

Unsigned `.msstyles` files can use the optional theme hook. Installing it requires administrator rights and a reboot.

## Good to know

- Supported system: **Windows 10 x64**, build 1903 or newer. Windows 11 is not supported.
- The catalog needs an internet connection; downloaded packages can be applied offline.
- Some formats and packages cannot be applied. Veneer explains why.
- Some sources, such as VK, need their own settings or token. Without them, the source is skipped. Veneer does not bypass blocks.
- Settings, history, logs, and snapshots are stored in `%LOCALAPPDATA%\Veneer`.

## Build from source

Development requires Python 3.11+, Rust, and Visual Studio Build Tools with the C++ workload.

```powershell
git clone https://github.com/AshSlave1/Veneer.git
cd Veneer
pip install -r requirements.txt
maturin develop --manifest-path core/Cargo.toml
python src/main.py
```

Build, QA, and theme-hook details are available in the [`docs`](docs/) folder. Builds are not code-signed.

## License

The main project is MIT licensed. The theme-hook component in `native/` is based on SecureUxTheme and is licensed under LGPL-2.1. See [`LICENSE`](LICENSE), [`native/README.md`](native/README.md), and `THIRD-PARTY-NOTICES.md`.
