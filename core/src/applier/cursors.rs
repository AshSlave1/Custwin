//! Курсоры: .cur/.ani → %LOCALAPPDATA%\CustMgr\cursors\<scheme>\,
//! затем HKCU\Control Panel\Cursors + SystemParametersInfo(SPI_SETCURSORS)
//! + WM_SETTINGCHANGE. Логика повторяет штатный механизм Windows — сторонние
//! утилиты не нужны.
#![allow(unsafe_code)] // WinAPI: SystemParametersInfoW

use std::path::PathBuf;

use crate::error::CoreResult;
use crate::registry::{self, RegRoot, RegValue};
use crate::snapshot;

use super::{broadcast_setting_change, cust_subdir, ApplyReport};

const CURSORS_KEY: &str = r"Control Panel\Cursors";

/// Известные имена курсоров в схеме (стандартный набор Windows).
pub const CURSOR_ROLES: [&str; 16] = [
    "Arrow", "Help", "AppStarting", "Wait", "Crosshair", "IBeam", "NWPen", "No",
    "SizeNS", "SizeWE", "SizeNWSE", "SizeNESW", "SizeAll", "UpArrow", "Hand", "Person",
];

/// Применить схему курсоров.
/// `files`: пары (роль из CURSOR_ROLES, путь к .cur/.ani в пакете).
pub fn apply_cursor_scheme(scheme_name: &str, files: &[(String, PathBuf)]) -> CoreResult<ApplyReport> {
    // Шаг 0 (до любых изменений): снапшот ветки Cursors + целевых файлов.
    let dest_dir = cust_subdir("cursors")?.join(sanitize(scheme_name));
    // Расширение — как у исходника (.cur или .ani): откат должен знать про .ani тоже,
    // иначе файл, которого не было до применения, останется лежать.
    let touched: Vec<PathBuf> = dest_paths(&dest_dir, files);
    let destinations = touched.clone();
    let snap = snapshot::create_snapshot(
        &format!("курсоры: {scheme_name}"),
        "cursors",
        &[(RegRoot::Hkcu, CURSORS_KEY.to_string())],
        &touched,
    )?;
    let snap_id = snap.id.clone();

    let mut steps: Vec<String> = Vec::new();
    let rollback = |done: &[String]| -> CoreResult<()> {
        // Полный откат = восстановление снапшота (ветка + файлы).
        let _ = done;
        snapshot::restore_snapshot(&snap_id)?;
        broadcast_setting_change("Cursors")?;
        Ok(())
    };

    let file_steps = files.len();
    let total = file_steps + 2; // файлы + реестр + broadcast
    let result = super::run_steps(
        &mut steps,
        |i| {
            if i < file_steps {
                let (role, src) = &files[i];
                std::fs::create_dir_all(&dest_dir)?;
                let dest = &destinations[i];
                std::fs::copy(src, dest)?;
                Ok(format!("файл курсора {role} → {}", dest.display()))
            } else if i == file_steps {
                for (i, (role, _)) in files.iter().enumerate() {
                    let dest = &destinations[i];
                    registry::set_value(
                        RegRoot::Hkcu,
                        CURSORS_KEY,
                        role,
                        &RegValue::ExpandSz(dest.display().to_string()),
                    )?;
                }
                Ok("реестр HKCU\\Control Panel\\Cursors обновлён".into())
            } else {
                spi_set_cursors()?;
                broadcast_setting_change("Cursors")?;
                Ok("SPI_SETCURSORS + WM_SETTINGCHANGE разосланы".into())
            }
        },
        rollback,
        total,
    );

    match result {
        Ok(steps) => Ok(ApplyReport {
            snapshot_id: snap_id,
            steps_done: steps,
            auto_rolled_back: false,
            message: format!("Схема курсоров «{scheme_name}» применена."),
        }),
        Err(e) => {
            // run_steps уже выполнил откат; помечаем отчёт.
            Err(crate::error::CoreError::Validation(format!(
                "{e} (откат выполнен, снапшот {snap_id})"
            )))
        }
    }
}

/// SystemParametersInfo(SPI_SETCURSORS) — заставить систему перечитать курсоры.
#[cfg(windows)]
fn spi_set_cursors() -> CoreResult<()> {
    use windows::Win32::UI::WindowsAndMessaging::{SystemParametersInfoW, SPI_SETCURSORS, SPIF_SENDCHANGE};
    // SAFETY: SPI_SETCURSORS не использует pvParam (null допустим).
    // SPIF_UPDATEINIFILE здесь не передаём: на Windows 10 SystemParametersInfoW
    // с этим флагом возвращает FALSE (GetLastError = 0), хотя курсоры применяются —
    // реестр уже записан шагом выше, а SENDCHANGE оповещает окна об изменении.
    unsafe { SystemParametersInfoW(SPI_SETCURSORS, 0, None, SPIF_SENDCHANGE) }
        .map_err(|e| crate::error::from_win(e, "SystemParametersInfoW(SPI_SETCURSORS)"))
}

#[cfg(not(windows))]
fn spi_set_cursors() -> CoreResult<()> {
    Ok(())
}

/// Пути, куда применяются файлы курсоров (≈ touched для снапшота).
fn dest_paths(dest_dir: &std::path::Path, files: &[(String, PathBuf)]) -> Vec<PathBuf> {
    files
        .iter()
        .map(|(role, src)| {
            let ext = src.extension().and_then(|e| e.to_str()).unwrap_or("cur");
            dest_dir.join(format!("{role}.{ext}"))
        })
        .collect()
}

/// Санитизация имени схемы для пути файловой системы.
pub fn sanitize(name: &str) -> String {
    name.chars()
        .map(|c| match c {
            'a'..='z' | 'A'..='Z' | '0'..='9' | '-' | '_' => c,
            _ => '_',
        })
        .collect::<String>()
        .chars()
        .take(64)
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn dest_paths_keeps_source_extension() {
        let dir = std::path::Path::new("C:/cursors/demo");
        let files = vec![
            ("Arrow".to_string(), PathBuf::from("a/arrow.cur")),
            ("Wait".to_string(), PathBuf::from("a/wait.ani")),
        ];
        let got = dest_paths(dir, &files);
        assert_eq!(got[0], dir.join("Arrow.cur"));
        assert_eq!(got[1], dir.join("Wait.ani"));
    }

    #[test]
    fn dest_paths_falls_back_to_cur() {
        let dir = std::path::Path::new("C:/cursors/demo");
        let files = vec![("Arrow".to_string(), PathBuf::from("a/arrow"))];
        let got = dest_paths(dir, &files);
        assert_eq!(got[0], dir.join("Arrow.cur"));
    }

    #[test]
    fn sanitize_strips_unsafe_chars() {
        assert_eq!(sanitize("BlueArchive-Cursors"), "BlueArchive-Cursors");
        assert_eq!(sanitize("a/b\\c:d"), "a_b_c_d");
        assert_eq!(sanitize(&"x".repeat(100)).len(), 64);
    }
}
