//! Курсоры: .cur/.ani → %LOCALAPPDATA%\Veneer\cursors\<scheme>\,
//! затем HKCU\Control Panel\Cursors, SystemParametersInfo(SPI_SETCURSORS)
//! и WM_SETTINGCHANGE. Логика повторяет штатный механизм Windows — сторонние
//! утилиты не нужны.

#![allow(unsafe_code)] // WinAPI: SystemParametersInfoW

use std::path::PathBuf;

use crate::error::CoreResult;
use crate::registry::{self, RegRoot, RegValue};
use crate::snapshot;

use super::scope::{self, reg_path};
use super::{broadcast_setting_change, ApplyReport, Target};

const CURSORS_KEY: &str = r"Control Panel\Cursors";

/// Известные имена курсоров в схеме (стандартный набор Windows).
pub const CURSOR_ROLES: [&str; 16] = [
    "Arrow", "Help", "AppStarting", "Wait", "Crosshair", "IBeam", "NWPen", "No",
    "SizeNS", "SizeWE", "SizeNWSE", "SizeNESW", "SizeAll", "UpArrow", "Hand", "Person",
];

/// Применить схему курсоров в профиль пользователя.
/// `files`: пары (роль из CURSOR_ROLES, путь к .cur/.ani в пакете).
pub fn apply_cursor_scheme(scheme_name: &str, files: &[(String, PathBuf)]) -> CoreResult<ApplyReport> {
    apply_cursor_scheme_target(scheme_name, files, Target::Live)
}

/// Применить схему курсоров в выбранном режиме.
pub fn apply_cursor_scheme_target(
    scheme_name: &str,
    files: &[(String, PathBuf)],
    target: Target,
) -> CoreResult<ApplyReport> {
    // Шаг 0 (до любых изменений): снапшот ветки Cursors + целевых файлов.
    let dest_dir = scope::work_dir(target, "cursors")?.join(sanitize(scheme_name));
    // Расширение — как у исходника (.cur или .ani): откат должен знать про .ani тоже,
    // иначе файл, которого не было до применения, останется лежать.
    let touched: Vec<PathBuf> = dest_paths(&dest_dir, files);

    if target == Target::DryRun {
        let mut steps: Vec<String> = files
            .iter()
            .map(|(role, src)| {
                let ext = src.extension().and_then(|e| e.to_str()).unwrap_or("cur");
                format!(
                    "план: файл курсора {role} {} → {}",
                    source_hint(src),
                    dest_dir.join(format!("{role}.{ext}")).display()
                )
            })
            .collect();
        steps.push(format!(
            "план: HKCU\\{} → {} значений",
            reg_path(target, CURSORS_KEY),
            files.len()
        ));
        steps.push("план: SystemParametersInfoW(SPI_SETCURSORS) + WM_SETTINGCHANGE".into());
        return Ok(ApplyReport {
            snapshot_id: String::new(),
            steps_done: steps,
            auto_rolled_back: false,
            message: format!(
                "План схемы курсоров «{scheme_name}»: {} файлов; курсоры не изменялись.",
                files.len()
            ),
        });
    }

    let destinations = touched.clone();
    let cursors_key = reg_path(target, CURSORS_KEY);
    let snap = scope::snapshot(
        &format!("курсоры: {scheme_name}"),
        "cursors",
        &[(RegRoot::Hkcu, cursors_key.clone())],
        &touched,
        target,
    )?;
    let snap_id = scope::snapshot_id(&snap);

    let mut steps: Vec<String> = Vec::new();
    let rollback = |done: &[String]| -> CoreResult<()> {
        // Полный откат = восстановление снапшота (ветка + файлы).
        let _ = done;
        if !snap_id.is_empty() {
            snapshot::restore_snapshot(&snap_id)?;
        }
        scope::notify("Cursors", target)?;
        Ok(())
    };

    let file_steps = files.len();
    let total = file_steps + 2; // файлы + реестр + применение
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
                        &cursors_key,
                        role,
                        &RegValue::ExpandSz(dest.display().to_string()),
                    )?;
                }
                Ok(format!("реестр HKCU\\{cursors_key} обновлён"))
            } else {
                if target == Target::Live {
                    spi_set_cursors()?;
                }
                scope::notify("Cursors", target)?;
                Ok(if target == Target::Live {
                    "SPI_SETCURSORS + WM_SETTINGCHANGE разосланы".into()
                } else {
                    "песочница: файлы и реестр изолированы, курсоры системы не тронуты".into()
                })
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
            message: if target == Target::Live {
                format!("Схема курсоров «{scheme_name}» применена.")
            } else {
                format!("Схема курсоров «{scheme_name}» применена в песочнице (система не изменена).")
            },
        }),
        Err(e) => {
            // run_steps уже выполнил откат; помечаем отчёт.
            Err(crate::error::CoreError::Validation(format!(
                "{e} (откат выполнен, снапшот {snap_id})"
            )))
        }
    }
}

/// Пометка источника в плане: существование проверяем, но не читаем файл.
fn source_hint(src: &std::path::Path) -> String {
    if src.is_file() {
        src.display().to_string()
    } else {
        format!("{} (не найден)", src.display())
    }
}

/// Перечитать курсоры из реестра (после отката снапшота).
pub(crate) fn refresh() -> CoreResult<()> {
    spi_set_cursors()?;
    broadcast_setting_change("Cursors")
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
    fn dry_run_cursors_plans_files_registry_and_refresh() {
        let files = vec![
            ("Arrow".to_string(), PathBuf::from("missing/arrow.cur")),
            ("Wait".to_string(), PathBuf::from("missing/wait.ani")),
        ];
        let report = apply_cursor_scheme_target("Demo", &files, Target::DryRun).expect("план курсоров");
        assert!(report.snapshot_id.is_empty());
        assert_eq!(report.steps_done.len(), 4);
        // План показывает живую ветку реестра, а не песочницу.
        assert!(report.steps_done[2].contains(r"Control Panel\Cursors"));
        assert!(!report.steps_done[2].contains("Sandbox"));
        assert!(report.steps_done[2].contains("2 значений"));
        assert!(report.steps_done[3].contains("SPI_SETCURSORS"));
        // Отсутствующий источник честно помечен, а не выдан за готовый.
        assert!(report.steps_done[0].contains("не найден"));
        assert!(report.message.contains("не изменялись"));
    }

    #[test]
    fn sanitize_strips_unsafe_chars() {
        assert_eq!(sanitize("BlueArchive-Cursors"), "BlueArchive-Cursors");
        assert_eq!(sanitize("a/b\\c:d"), "a_b_c_d");
        assert_eq!(sanitize(&"x".repeat(100)).len(), 64);
    }
}
