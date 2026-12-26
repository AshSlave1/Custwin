//! Обои: копирование изображения в рабочую папку +
//! SystemParametersInfo(SPI_SETDESKWALLPAPER, SPIF_UPDATEINIFILE | SPIF_SENDCHANGE).
//! Откат — возврат прежнего пути обоев тем же вызовом.
#![allow(unsafe_code)] // WinAPI: SystemParametersInfoW

use std::path::{Path, PathBuf};

use crate::error::CoreResult;
use crate::registry::{self, RegRoot, RegValue};
use crate::snapshot;

use super::{broadcast_setting_change, cust_subdir, ApplyReport};

const DESKTOP_KEY: &str = r"Control Panel\Desktop";

/// Прочитать текущий путь обоев (HKCU\Control Panel\Desktop\Wallpaper).
pub fn current_wallpaper() -> CoreResult<Option<String>> {
    match registry::read_value(RegRoot::Hkcu, DESKTOP_KEY, "Wallpaper")? {
        Some(RegValue::Sz(s)) | Some(RegValue::ExpandSz(s)) => Ok(Some(s)),
        _ => Ok(None),
    }
}

/// Применить обои из файла (png/jpg/bmp). Возвращает отчёт с id снапшота.
pub fn apply_wallpaper(src: &Path, style: WallpaperStyle) -> CoreResult<ApplyReport> {
    let dir = cust_subdir("wallpapers")?;
    let ext = src.extension().and_then(|e| e.to_str()).unwrap_or("jpg");
    let dest: PathBuf = dir.join(format!("current.{ext}"));

    // Снапшот: прежний путь обоев в реестре + файл current.*, если он уже был.
    let snap = snapshot::create_snapshot(
        "обои",
        "wallpaper",
        &[(RegRoot::Hkcu, DESKTOP_KEY.to_string())],
        &[dest.clone()],
    )?;
    let snap_id = snap.id.clone();

    let mut steps: Vec<String> = Vec::new();
    let result = super::run_steps(
        &mut steps,
        |i| match i {
            0 => {
                std::fs::copy(src, &dest)?;
                Ok(format!("изображение → {}", dest.display()))
            }
            1 => {
                // Стиль заполнения (TileWallpaper/WallpaperStyle) — штатные значения.
                let (tile, wstyle) = style.values();
                registry::set_value(RegRoot::Hkcu, DESKTOP_KEY, "TileWallpaper", &RegValue::Sz(tile.into()))?;
                registry::set_value(RegRoot::Hkcu, DESKTOP_KEY, "WallpaperStyle", &RegValue::Sz(wstyle.into()))?;
                Ok("стиль заполнения записан".into())
            }
            _ => {
                spi_set_wallpaper(&dest)?;
                broadcast_setting_change("Environment")?;
                Ok("SPI_SETDESKWALLPAPER выполнен".into())
            }
        },
        |done| {
            let _ = done;
            snapshot::restore_snapshot(&snap_id)?;
            if let Some(prev) = current_wallpaper()? {
                let _ = spi_set_wallpaper(Path::new(&prev));
            }
            Ok(())
        },
        3,
    );

    match result {
        Ok(steps) => Ok(ApplyReport {
            snapshot_id: snap_id,
            steps_done: steps,
            auto_rolled_back: false,
            message: "Обои применены.".into(),
        }),
        Err(e) => Err(crate::error::CoreError::Validation(format!(
            "{e} (откат выполнен, снапшот {snap_id})"
        ))),
    }
}

/// Штатные стили заполнения обоев Windows.
#[derive(Debug, Clone, Copy)]
pub enum WallpaperStyle {
    /// Заполнение (Fill): TileWallpaper=0, WallpaperStyle=10
    Fill,
    /// По размеру (Fit): 0/6
    Fit,
    /// Растянуть (Stretch): 0/2
    Stretch,
    /// Замостить (Tile): 1/0
    Tile,
    /// По центру (Center): 0/0
    Center,
}

impl WallpaperStyle {
    fn values(self) -> (&'static str, &'static str) {
        match self {
            Self::Fill => ("0", "10"),
            Self::Fit => ("0", "6"),
            Self::Stretch => ("0", "2"),
            Self::Tile => ("1", "0"),
            Self::Center => ("0", "0"),
        }
    }
}

#[cfg(windows)]
fn spi_set_wallpaper(path: &Path) -> CoreResult<()> {
    use windows::Win32::UI::WindowsAndMessaging::{
        SystemParametersInfoW, SPI_SETDESKWALLPAPER, SPIF_SENDCHANGE, SPIF_UPDATEINIFILE,
    };
    let mut wide: Vec<u16> = path
        .display()
        .to_string()
        .encode_utf16()
        .chain(std::iter::once(0))
        .collect();
    // SAFETY: pvParam для SPI_SETDESKWALLPAPER — указатель на нуль-терминированную
    // строку пути; wide живёт до возврата функции.
    unsafe {
        SystemParametersInfoW(
            SPI_SETDESKWALLPAPER,
            0,
            Some(wide.as_mut_ptr() as *mut std::ffi::c_void),
            SPIF_UPDATEINIFILE | SPIF_SENDCHANGE,
        )
    }
    .map_err(|e| crate::error::from_win(e, "SystemParametersInfoW(SPI_SETDESKWALLPAPER)"))
}

#[cfg(not(windows))]
fn spi_set_wallpaper(_path: &Path) -> CoreResult<()> {
    Ok(())
}
