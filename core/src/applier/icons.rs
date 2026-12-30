//! Иконки:
//! * LNK — нативно через COM IShellLinkW (CoCreateInstance + SetIconLocation);
//! * .ip-наборы (INI-формат IconPackager): применяем те записи, что ведут к
//!   .lnk-целям; остальные честно помечаем «частичная поддержка».
//!
//! Системные DLL (imageres.dll / shell32.dll) не подменяются: файлы защищены
//! WRP (TrustedInstaller), и Veneer не снимает с них владение.
#![allow(unsafe_code)] // WinAPI: COM IShellLinkW

use std::path::{Path, PathBuf};

use crate::error::{CoreError, CoreResult};
use crate::snapshot;

use super::scope;
use super::{ApplyReport, Target};

/// Установить иконку .lnk-ярлыка (нативный механизм IShellLink).
pub fn set_lnk_icon(lnk_path: &Path, icon_file: &Path, icon_index: i32) -> CoreResult<ApplyReport> {
    set_lnk_icon_target(lnk_path, icon_file, icon_index, Target::Live)
}

/// Установить иконку ярлыка в выбранном режиме.
///
/// В песочнице правится копия ярлыка внутри рабочей папки, а оригинал остаётся
/// нетронутым — иначе проверка «а что будет» меняла бы оболочку пользователя.
pub fn set_lnk_icon_target(
    lnk_path: &Path,
    icon_file: &Path,
    icon_index: i32,
    target: Target,
) -> CoreResult<ApplyReport> {
    if !lnk_path.exists() {
        return Err(CoreError::Validation(format!(
            "ярлык не найден: {}",
            lnk_path.display()
        )));
    }

    if target == Target::DryRun {
        return Ok(ApplyReport {
            snapshot_id: String::new(),
            steps_done: vec![format!(
                "план: IShellLink::SetIconLocation({}, {icon_index}) для {}",
                icon_file.display(),
                lnk_path.display()
            )],
            auto_rolled_back: false,
            message: "План иконки ярлыка построен; ярлык не изменялся.".into(),
        });
    }

    let destination = match target {
        Target::Sandbox => sandbox_lnk_copy(lnk_path)?,
        Target::Live | Target::DryRun => lnk_path.to_path_buf(),
    };

    // Снапшот файла ярлыка ДО изменения.
    let snap = scope::snapshot(
        &format!("иконка ярлыка: {}", destination.display()),
        "icons",
        &[],
        std::slice::from_ref(&destination),
        target,
    )?;
    let snap_id = scope::snapshot_id(&snap);

    match set_lnk_icon_native(&destination, icon_file, icon_index) {
        Ok(()) => Ok(ApplyReport {
            snapshot_id: snap_id,
            steps_done: vec![format!(
                "IShellLink::SetIconLocation({}, {icon_index})",
                icon_file.display()
            )],
            auto_rolled_back: false,
            message: if target == Target::Live {
                "Иконка ярлыка обновлена.".into()
            } else {
                format!("Иконка применена к копии в песочнице: {}", destination.display())
            },
        }),
        Err(e) => {
            if !snap_id.is_empty() {
                let _ = snapshot::restore_snapshot(&snap_id);
            }
            Err(CoreError::Validation(format!("{e} (ярлык восстановлен из снапшота)")))
        }
    }
}

/// Копия ярлыка в песочнице; имя сохраняем, чтобы отчёт читался.
fn sandbox_lnk_copy(lnk_path: &Path) -> CoreResult<PathBuf> {
    let dir = scope::work_dir(Target::Sandbox, "icons")?;
    std::fs::create_dir_all(&dir)?;
    let name = lnk_path
        .file_name()
        .ok_or_else(|| CoreError::Validation(format!("некорректный путь ярлыка: {}", lnk_path.display())))?;
    let dest = dir.join(name);
    std::fs::copy(lnk_path, &dest)?;
    Ok(dest)
}

#[cfg(windows)]
fn set_lnk_icon_native(lnk_path: &Path, icon_file: &Path, icon_index: i32) -> CoreResult<()> {
    use windows::core::{Interface, PCWSTR};
    use windows::Win32::System::Com::*;
    use windows::Win32::UI::Shell::{IShellLinkW, ShellLink};

    fn wide(s: &str) -> Vec<u16> {
        s.encode_utf16().chain(std::iter::once(0)).collect()
    }

    // SAFETY: CoInitializeEx идемпотентен в пределах потока; парный CoUninitialize
    // вызывается при любом исходе через scopeguard-подобную структуру ниже.
    unsafe {
        let _hr = CoInitializeEx(None, COINIT_APARTMENTTHREADED);
        let result = (|| -> CoreResult<()> {
            // SAFETY: CoCreateInstance для штатного ShellLink — документированный путь;
            // интерфейс освобождается drop'ом COM-обёртки windows-rs.
            let link: IShellLinkW = CoCreateInstance(&ShellLink, None, CLSCTX_INPROC_SERVER)
                .map_err(|e| crate::error::from_win(e, "CoCreateInstance(ShellLink)"))?;
            let persist: windows::Win32::System::Com::IPersistFile = link
                .cast()
                .map_err(|e| crate::error::from_win(e, "QueryInterface(IPersistFile)"))?;

            let lp = wide(&lnk_path.display().to_string());
            // SAFETY: путь нуль-терминирован; STGM_READ — только чтение тела ярлыка.
            persist.Load(PCWSTR(lp.as_ptr()), STGM_READ)
                .map_err(|e| crate::error::from_win(e, "IPersistFile::Load"))?;

            let ip = wide(&icon_file.display().to_string());
            // SAFETY: строка живёт до возврата; индекс — валидный i32 ресурса иконки.
            link.SetIconLocation(PCWSTR(ip.as_ptr()), icon_index)
                .map_err(|e| crate::error::from_win(e, "SetIconLocation"))?;

            // SAFETY: сохранение в тот же файл ярлыка.
            persist.Save(PCWSTR::null(), true)
                .map_err(|e| crate::error::from_win(e, "IPersistFile::Save"))?;
            Ok(())
        })();
        CoUninitialize();
        result
    }
}

#[cfg(not(windows))]
fn set_lnk_icon_native(_: &Path, _: &Path, _: i32) -> CoreResult<()> {
    Err(CoreError::ModuleUnavailable(
        "COM IShellLink доступен только в Windows".into(),
    ))
}

/// Пункт .ip-набора (INI: секция = имя, Icon=путь, Offset=индекс).
#[derive(Debug, Clone, PartialEq)]
pub struct IconPackEntry {
    /// Цель (путь .lnk или идентификатор системной иконки).
    pub target: String,
    /// Файл-источник иконки (.ico/.dll).
    pub icon: String,
    /// Индекс иконки в источнике.
    pub index: i32,
}

/// Парсер .ip-наборов (INI-подобный формат IconPackager). Чистая функция.
pub fn parse_icon_pack(text: &str) -> Vec<IconPackEntry> {
    let mut out = Vec::new();
    let mut target: Option<String> = None;
    let mut icon: Option<String> = None;
    let mut index: i32 = 0;

    let flush = |t: &mut Option<String>, i: &mut Option<String>, idx: i32, out: &mut Vec<IconPackEntry>| {
        if let (Some(t), Some(i)) = (t.take(), i.take()) {
            out.push(IconPackEntry { target: t, icon: i, index: idx });
        }
    };

    for raw in text.lines() {
        let line = raw.trim();
        if line.is_empty() || line.starts_with(';') {
            continue;
        }
        if line.starts_with('[') {
            flush(&mut target, &mut icon, index, &mut out);
            index = 0;
            continue;
        }
        if let Some((k, v)) = line.split_once('=') {
            match k.trim().to_ascii_lowercase().as_str() {
                "target" | "file" => target = Some(v.trim().trim_matches('"').to_string()),
                "icon" => icon = Some(v.trim().trim_matches('"').to_string()),
                "offset" | "index" => index = v.trim().parse().unwrap_or(0),
                _ => {}
            }
        }
    }
    flush(&mut target, &mut icon, index, &mut out);
    out
}

/// Относительный путь внутри базового каталога: абсолютные пути, `..` и диски
/// отклоняются (пакет — недоверенный ввод, выходить за base_dir нельзя).
fn safe_rel(base: &Path, rel: &str) -> Option<PathBuf> {
    let candidate = Path::new(rel);
    let bad = candidate.components().any(|c| {
        matches!(
            c,
            std::path::Component::ParentDir
                | std::path::Component::RootDir
                | std::path::Component::Prefix(_)
        )
    });
    if bad || rel.is_empty() {
        return None;
    }
    Some(base.join(candidate))
}

/// Применить .ip-набор к .lnk-целям (остальные записи — честный отчёт «пропущено»).
pub fn apply_icon_pack(base_dir: &Path, entries: &[IconPackEntry]) -> CoreResult<ApplyReport> {
    apply_icon_pack_target(base_dir, entries, Target::Live)
}

/// Применить .ip-набор в выбранном режиме.
pub fn apply_icon_pack_target(
    base_dir: &Path,
    entries: &[IconPackEntry],
    target: Target,
) -> CoreResult<ApplyReport> {
    if target == Target::DryRun {
        let mut steps = Vec::with_capacity(entries.len());
        for e in entries {
            let applicable = safe_rel(base_dir, &e.target)
                .filter(|p| p.extension().and_then(|s| s.to_str()) == Some("lnk"))
                .filter(|p| p.exists());
            steps.push(match applicable {
                Some(path) => format!(
                    "план: {} → {} (иконка {})",
                    e.target,
                    path.display(),
                    e.icon
                ),
                None => format!("пропущено (не .lnk или отсутствует): {}", e.target),
            });
        }
        return Ok(ApplyReport {
            snapshot_id: String::new(),
            steps_done: steps,
            auto_rolled_back: false,
            message: "План .ip-набора построен; ярлыки не изменялись.".into(),
        });
    }

    let snap = scope::snapshot(
        "icon pack",
        "icons",
        &[],
        &entries
            .iter()
            .filter_map(|e| safe_rel(base_dir, &e.target))
            .filter(|p| p.exists())
            .collect::<Vec<_>>(),
        target,
    )?;
    let snap_id = scope::snapshot_id(&snap);

    let mut steps = Vec::new();
    for e in entries {
        let (Some(target_link), Some(icon)) =
            (safe_rel(base_dir, &e.target), safe_rel(base_dir, &e.icon))
        else {
            steps.push(format!("пропущено (небезопасный путь): {}", e.target));
            continue;
        };
        if target_link.extension().and_then(|s| s.to_str()) == Some("lnk") && target_link.exists() {
            set_lnk_icon_target(&target_link, &icon, e.index, target)?;
            steps.push(format!("{} → {}", e.target, e.icon));
        } else {
            // Честно: запись не применима нативно — не имитируем успех.
            steps.push(format!("пропущено (не .lnk или отсутствует): {}", e.target));
        }
    }
    Ok(ApplyReport {
        snapshot_id: snap_id,
        steps_done: steps,
        auto_rolled_back: false,
        message: if target == Target::Live {
            "Icon pack применён к доступным ярлыкам.".into()
        } else {
            "Icon pack применён к копиям ярлыков в песочнице.".into()
        },
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_ip_pack() {
        let text = "[Computer]\ntarget=Computer.lnk\nicon=pack.dll\noffset=4\n\n[Recycle]\nfile=Recycle.lnk\nicon=pack.dll\nindex=7\n";
        let entries = parse_icon_pack(text);
        assert_eq!(entries.len(), 2);
        assert_eq!(entries[0].index, 4);
        assert_eq!(entries[1].index, 7);
    }

    #[test]
    fn safe_rel_rejects_escaping_paths() {
        let base = std::path::Path::new("pkg");
        assert!(safe_rel(base, "../evil.lnk").is_none());
        assert!(safe_rel(base, "a/../../evil.lnk").is_none());
        assert!(safe_rel(base, "/abs.lnk").is_none());
        assert!(safe_rel(base, "").is_none());
        assert_eq!(safe_rel(base, "icons/a.ico"), Some(base.join("icons/a.ico")));
        #[cfg(windows)]
        assert!(safe_rel(base, "C:\\Windows\\evil.lnk").is_none());
    }

    #[test]
    fn dry_run_icon_pack_separates_applicable_and_skipped() {
        let base = std::env::temp_dir().join(format!("veneer-ip-plan-{}", std::process::id()));
        std::fs::create_dir_all(&base).unwrap();
        std::fs::write(base.join("Real.lnk"), b"fake").unwrap();

        let entries = vec![
            IconPackEntry {
                target: "Real.lnk".into(),
                icon: "pack.dll".into(),
                index: 3,
            },
            IconPackEntry {
                target: "Missing.lnk".into(),
                icon: "pack.dll".into(),
                index: 0,
            },
        ];
        let report = apply_icon_pack_target(&base, &entries, Target::DryRun).expect("план .ip");
        assert!(report.snapshot_id.is_empty());
        assert!(report.steps_done[0].starts_with("план:"), "{:?}", report.steps_done);
        assert!(report.steps_done[0].contains("pack.dll"));
        assert!(report.steps_done[1].contains("пропущено"));
        // Ярлык на диске не изменён.
        assert_eq!(std::fs::read(base.join("Real.lnk")).unwrap(), b"fake");

        let _ = std::fs::remove_dir_all(base);
    }
}
