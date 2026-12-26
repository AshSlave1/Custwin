# CustMgr — Desktop Customization Manager for Windows 10

Hybrid open-source app: **Rust core** (windows-rs + PyO3) + **Python shell** (PySide6, httpx,
SQLite). Browses customization content (GitHub, WinCustomize, Yandex.Disk, VK, Telegram,
forums, DeviantArt), shows it as catalog tabs (Themes / Taskbar / Icons / Cursors / Sounds /
Wallpapers / Snapshots), applies with one click and **rolls back from a snapshot with one click**.

Full documentation, beginner build guide and troubleshooting: see **README.md** (Russian).

## Quick start

```powershell
git clone https://github.com/<you>/custmgr.git
cd custmgr
pip install -r requirements.txt
maturin develop --manifest-path core/Cargo.toml
python src/main.py
```

## Safety model

* No system change without a snapshot (recursive registry JSON dump + file backups) stored in
  `%LOCALAPPDATA%\CustMgr\snapshots\<id>\`.
* Step-by-step apply with automatic rollback on any intermediate failure.
* Compatibility gate (RtlGetVersion build/UBR/display version, DPI) before every apply:
  newer-than-system content is rejected; Windows 11 is rejected honestly.
* No third-party customization utilities are executed; no block-circumvention (proxy/VPN);
  no ctypes/winreg in Python — all system access goes through the Rust core.
* Third-party unsigned `.msstyles` are intentionally NOT applied in this build (would require
  explorer injection or WRP patching, both forbidden by project policy) — the card shows an
  honest "module unavailable" badge instead of faking success.

## License

MIT (see LICENSE). Parts of the theme-apply logic were studied from SecureUxTheme (MIT).
