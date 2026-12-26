//! Иконки:
//! * LNK — нативно через COM IShellLinkW (CoCreateInstance + SetIconLocation);
//! * .ip-наборы (INI-формат IconPackager): применяем те записи, что ведут к
//!   .lnk-целям; остальные честно помечаем «частичная поддержка»;
//! * imageres.dll / shell32.dll — ТОЛЬКО экспериментальный режим (правило 5):
//!   бэкап оригинала + точка восстановления + двойное подтверждение (флаг
//!   приходит из UI, ядро само ничего «за пользователя» не решает).
//!   Снятие владения WRP (TrustedInstaller) НЕ автоматизируем: если файл
//!   защищён — возвращаем честную ошибку с инструкцией, а не обходим защиту.
#![allow(unsafe_code)] // WinAPI: COM IShellLinkW, SRSetRestorePointW

use std::path::{Path, PathBuf};

use crate::error::{CoreError, CoreResult};
use crate::snapshot;

use super::ApplyReport;

/// Установить иконку .lnk-ярлыка (нативный механизм IShellLink).
pub fn set_lnk_icon(lnk_path: &Path, icon_file: &Path, icon_index: i32) -> CoreResult<ApplyReport> {
    if !lnk_path.exists() {
        return Err(CoreError::Validation(format!(
            "ярлык не найден: {}",
            lnk_path.display()
        )));
    }
    // Снапшот файла ярлыка ДО изменения.
    let snap = snapshot::create_snapshot(
        &format!("иконка ярлыка: {}", lnk_path.display()),
        "icons",
        &[],
        &[lnk_path.to_path_buf()],
    )?;
    let snap_id = snap.id.clone();

    match set_lnk_icon_native(lnk_path, icon_file, icon_index) {
        Ok(()) => Ok(ApplyReport {
            snapshot_id: snap_id,
            steps_done: vec![format!(
                "IShellLink::SetIconLocation({}, {icon_index})",
                icon_file.display()
            )],
            auto_rolled_back: false,
            message: "Иконка ярлыка обновлена.".into(),
        }),
        Err(e) => {
            let _ = snapshot::restore_snapshot(&snap_id);
            Err(CoreError::Validation(format!("{e} (ярлык восстановлен из снапшота)")))
        }
    }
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
    let snap = snapshot::create_snapshot(
        "icon pack",
        "icons",
        &[],
        &entries
            .iter()
            .filter_map(|e| safe_rel(base_dir, &e.target))
            .filter(|p| p.exists())
            .collect::<Vec<_>>(),
    )?;
    let snap_id = snap.id.clone();

    let mut steps = Vec::new();
    for e in entries {
        let (Some(target), Some(icon)) =
            (safe_rel(base_dir, &e.target), safe_rel(base_dir, &e.icon))
        else {
            steps.push(format!("пропущено (небезопасный путь): {}", e.target));
            continue;
        };
        if target.extension().and_then(|s| s.to_str()) == Some("lnk") && target.exists() {
            set_lnk_icon(&target, &icon, e.index)?;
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
        message: "Icon pack применён к доступным ярлыкам.".into(),
    })
}

// ─── ЭКСПЕРИМЕНТАЛЬНЫЙ РЕЖИМ (правило 5) ────────────────────────────────────

/// Шаг 1 экспериментального режима: бэкап системной DLL (imageres.dll)
/// в снапшот. Вызывается ТОЛЬКО после двойного подтверждения в UI
/// (флаг `user_double_confirmed` проверяется явно).
pub fn experimental_backup_system_dll(dll_name: &str, user_double_confirmed: bool) -> CoreResult<String> {
    if !user_double_confirmed {
        return Err(CoreError::Validation(
            "экспериментальный режим требует двойного подтверждения пользователя".into(),
        ));
    }
    let allowed = ["imageres.dll", "shell32.dll"];
    if !allowed.contains(&dll_name.to_ascii_lowercase().as_str()) {
        return Err(CoreError::Validation(format!(
            "экспериментальный режим разрешён только для {allowed:?}"
        )));
    }
    let sysroot = std::env::var("SystemRoot").unwrap_or_else(|_| r"C:\Windows".into());
    let src = PathBuf::from(sysroot).join("System32").join(dll_name);
    if !src.exists() {
        return Err(CoreError::Validation(format!("файл не найден: {}", src.display())));
    }
    let snap = snapshot::create_snapshot(
        &format!("ЭКСПЕРИМЕНТАЛЬНО: бэкап {dll_name}"),
        "icons-experimental",
        &[],
        &[src],
    )?;
    Ok(snap.id)
}

/// Шаг 2: создать точку восстановления системы перед заменой.
#[cfg(windows)]
pub fn experimental_create_restore_point(description: &str) -> CoreResult<()> {
    use windows::Win32::System::Restore::*;

    let wide: Vec<u16> = description.encode_utf16().chain(std::iter::once(0)).collect();
    let mut point = RESTOREPOINTINFOW {
        dwEventType: BEGIN_SYSTEM_CHANGE,
        dwRestorePtType: APPLICATION_INSTALL,
        llSequenceNumber: 0,
        szDescription: [0; 256],
    };
    for (i, c) in wide.iter().take(256).enumerate() {
        point.szDescription[i] = *c;
    }
    let mut status = STATEMGRSTATUS::default();
    // SAFETY: point полностью инициализирован, описание нуль-терминировано и
    // короче 256 символов; SRSetRestorePointW — штатный API точек восстановления.
    let ok = unsafe { SRSetRestorePointW(&point, &mut status) };
    if !ok.as_bool() {
        return Err(CoreError::WinApi {
            code: status.nStatus.0 as i64,
            message: "не удалось создать точку восстановления (нужны права администратора?)".into(),
        });
    }
    Ok(())
}

#[cfg(not(windows))]
pub fn experimental_create_restore_point(_: &str) -> CoreResult<()> {
    Err(CoreError::ModuleUnavailable(
        "точки восстановления доступны только в Windows".into(),
    ))
}

/// Шаг 3: попытаться заменить DLL из бэкапа-пака. Если файл защищён WRP —
/// честная ошибка с инструкцией; владение TrustedInstaller НЕ снимаем.
pub fn experimental_replace_system_dll(dll_name: &str, replacement: &Path) -> CoreResult<()> {
    let sysroot = std::env::var("SystemRoot").unwrap_or_else(|_| r"C:\Windows".into());
    let dest = PathBuf::from(sysroot).join("System32").join(dll_name);
    std::fs::copy(replacement, &dest).map_err(|e| {
        CoreError::WinApi {
            code: 5,
            message: format!(
                "запись в {} запрещена: файл защищён WRP (TrustedInstaller). \
                 CustMgr не снимает владение с системных файлов. Откат: \
                 вкладка «Снапшоты» → восстановить бэкап, либо точка восстановления Windows. ({e})",
                dest.display()
            ),
        }
    })?;
    Ok(())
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
    fn experimental_requires_confirmation() {
        let r = experimental_backup_system_dll("imageres.dll", false);
        assert!(matches!(r, Err(CoreError::Validation(_))));
    }

    #[test]
    fn experimental_whitelist_only() {
        let r = experimental_backup_system_dll("ntoskrnl.exe", true);
        assert!(matches!(r, Err(CoreError::Validation(_))));
    }
}
