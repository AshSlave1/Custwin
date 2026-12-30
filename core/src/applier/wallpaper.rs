//! Обои: копирование изображения в рабочую папку +
//! SystemParametersInfo(SPI_SETDESKWALLPAPER, SPIF_UPDATEINIFILE | SPIF_SENDCHANGE).
//! Откат — возврат прежнего пути обоев тем же вызовом.
#![allow(unsafe_code)] // WinAPI: SystemParametersInfoW

use std::path::{Path, PathBuf};

use crate::error::CoreResult;
use crate::registry::{self, RegRoot, RegValue};
use crate::snapshot;

use super::scope::{self, reg_path};
use super::{broadcast_setting_change, ApplyReport, Target};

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
    apply_wallpaper_target(src, style, Target::Live)
}

/// Применить обои в выбранном режиме.
///
/// В песочнице файл кладётся в `%LOCALAPPDATA%\Veneer\sandbox\wallpapers`, а
/// реестр — под `HKCU\Software\Veneer\Sandbox`, поэтому рабочий стол не меняется.
pub fn apply_wallpaper_target(src: &Path, style: WallpaperStyle, target: Target) -> CoreResult<ApplyReport> {
    let ext = src.extension().and_then(|e| e.to_str()).unwrap_or("jpg");
    let (tile, wstyle) = style.values();
    let desktop_key = reg_path(target, DESKTOP_KEY);

    if target == Target::DryRun {
        let dest = scope::planned_dir(target, "wallpapers");
        if !src.is_file() {
            return Err(crate::error::CoreError::Validation(format!(
                "файл обоев не найден: {}",
                src.display()
            )));
        }
        return Ok(ApplyReport {
            snapshot_id: String::new(),
            steps_done: vec![
                format!("план: скопировать {} → {dest}\\current.{ext}", src.display()),
                format!("план: HKCU\\{desktop_key}\\TileWallpaper = {tile}"),
                format!("план: HKCU\\{desktop_key}\\WallpaperStyle = {wstyle}"),
                "план: SystemParametersInfoW(SPI_SETDESKWALLPAPER)".to_string(),
            ],
            auto_rolled_back: false,
            message: "План обоев построен; рабочий стол не изменялся.".into(),
        });
    }

    let dir = scope::work_dir(target, "wallpapers")?;
    let dest: PathBuf = dir.join(format!("current.{ext}"));
    let dest_reg = dest.display().to_string();

    // Снапшот: прежний путь обоев в реестре + файл current.*, если он уже был.
    let snap = scope::snapshot(
        "обои",
        "wallpaper",
        &[(RegRoot::Hkcu, desktop_key.clone())],
        std::slice::from_ref(&dest),
        target,
    )?;
    let snap_id = scope::snapshot_id(&snap);

    let mut steps: Vec<String> = Vec::new();
    let result = super::run_steps(
        &mut steps,
        |i| match i {
            0 => {
                std::fs::create_dir_all(&dir)?;
                std::fs::copy(src, &dest)?;
                Ok(format!("изображение → {}", dest.display()))
            }
            1 => {
                // Стиль заполнения (TileWallpaper/WallpaperStyle) — штатные значения.
                registry::set_value(RegRoot::Hkcu, &desktop_key, "TileWallpaper", &RegValue::Sz(tile.into()))?;
                registry::set_value(RegRoot::Hkcu, &desktop_key, "WallpaperStyle", &RegValue::Sz(wstyle.into()))?;
                Ok("стиль заполнения записан".into())
            }
            _ => {
                if target == Target::Live {
                    spi_set_wallpaper(&dest)?;
                } else {
                    // Песочница хранит путь, но рабочий стол не перерисовывает.
                    registry::set_value(RegRoot::Hkcu, &desktop_key, "Wallpaper", &RegValue::Sz(dest_reg.clone()))?;
                }
                scope::notify("Environment", target)?;
                Ok(if target == Target::Live {
                    "SPI_SETDESKWALLPAPER выполнен".into()
                } else {
                    "песочница: путь записан, рабочий стол не перерисовывается".into()
                })
            }
        },
        |done| {
            let _ = done;
            if !snap_id.is_empty() {
                snapshot::restore_snapshot(&snap_id)?;
            }
            if target == Target::Live {
                if let Some(prev) = current_wallpaper()? {
                    let _ = spi_set_wallpaper(Path::new(&prev));
                }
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
            message: if target == Target::Live {
                "Обои применены.".into()
            } else {
                "Обои применены в песочнице (рабочий стол не изменён).".to_string()
            },
        }),
        Err(e) => Err(crate::error::CoreError::Validation(if snap_id.is_empty() {
            format!("{e}")
        } else {
            format!("{e} (откат выполнен, снапшот {snap_id})")
        })),
    }
}

/// Перечитать обои по пути из реестра (после отката снапшота).
pub(crate) fn refresh() -> CoreResult<()> {
    match current_wallpaper()? {
        Some(prev) if !prev.is_empty() => {
            let _ = spi_set_wallpaper(Path::new(&prev));
        }
        // Обоев не было до применения — снимаем картинку пустым путём (штатное поведение).
        _ => {
            let _ = spi_set_wallpaper(Path::new(""));
        }
    }
    broadcast_setting_change("Environment")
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

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn wallpaper_styles_match_windows_registry_values() {
        assert_eq!(WallpaperStyle::Fill.values(), ("0", "10"));
        assert_eq!(WallpaperStyle::Fit.values(), ("0", "6"));
        assert_eq!(WallpaperStyle::Stretch.values(), ("0", "2"));
        assert_eq!(WallpaperStyle::Tile.values(), ("1", "0"));
        assert_eq!(WallpaperStyle::Center.values(), ("0", "0"));
    }

    #[test]
    fn dry_run_wallpaper_lists_steps_and_never_touches_desktop() {
        let dir = std::env::temp_dir().join(format!("veneer-wp-plan-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let src = dir.join("image.jpg");
        std::fs::write(&src, b"jpeg").unwrap();

        let report = apply_wallpaper_target(&src, WallpaperStyle::Tile, Target::DryRun)
            .expect("план обоев");
        assert!(report.snapshot_id.is_empty());
        assert_eq!(report.steps_done.len(), 4);
        assert!(report.steps_done[1].contains("TileWallpaper = 1"));
        assert!(report.steps_done[2].contains("WallpaperStyle = 0"));
        assert!(report.steps_done[3].contains("SPI_SETDESKWALLPAPER"));
        assert!(report.message.contains("не изменялся"));
        // План не создаёт файлов рядом с источником.
        assert_eq!(std::fs::read_dir(&dir).unwrap().count(), 1);

        let _ = std::fs::remove_dir_all(dir);
    }

    #[test]
    fn dry_run_wallpaper_rejects_missing_source() {
        let err = apply_wallpaper_target(
            Path::new("C:\\nope\\missing.jpg"),
            WallpaperStyle::Fill,
            Target::DryRun,
        )
        .unwrap_err();
        assert!(err.to_string().contains("не найден"), "{err}");
    }
}
