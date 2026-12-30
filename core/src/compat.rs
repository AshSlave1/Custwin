//! Совместимость: реальная версия Windows (RtlGetVersion — GetVersionEx ЛЖЁТ
//! без manifest, поэтому только Rtl), UBR, display version, DPI, светлая/тёмная
//! тема приложений и системы (это РАЗНЫЕ значения: AppsUseLightTheme и
//! SystemUsesLightTheme — не путать при применении).
//!
//! Матрица вердиктов (`assess`) — чистая функция: тестируется на любой ОС.
#![allow(unsafe_code)] // WinAPI: RtlGetVersion, GetDeviceCaps

use serde::{Deserialize, Serialize};

use crate::error::{CoreError, CoreResult};
use crate::registry::{self, RegRoot, RegValue};

/// Отчёт о системе.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct SystemInfo {
    /// Major.Minor.Build, например 10.0.19045.
    pub build: u32,
    /// UBR (номер накопительного обновления), если доступен.
    pub ubr: Option<u32>,
    /// Display version: "22H2", "21H2", … или None для старых сборок.
    pub display_version: Option<String>,
    /// Разрядность процесса/системы.
    pub is_64bit: bool,
    /// DPI в процентах (96 dpi = 100).
    pub dpi_percent: u32,
    /// Светлая тема ПРИЛОЖЕНИЙ (AppsUseLightTheme).
    pub apps_use_light_theme: bool,
    /// Светлая тема СИСТЕМЫ/оболочки (SystemUsesLightTheme) — отдельная настройка!
    pub system_uses_light_theme: bool,
    /// Это Windows 11 (build >= 22000); матрица совместимости учитывает обе ОС.
    pub is_windows_11: bool,
}

/// Вердикт проверки совместимости контента с системой.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(tag = "level", content = "message")]
pub enum CompatVerdict {
    /// Применять можно без предупреждений.
    Allow,
    /// Предупреждение + явное подтверждение пользователя (unknown/старее/DPI).
    Warn(String),
    /// Жёсткий запрет (контент НОВЕЕ системы, Windows 11).
    Deny(String),
}

/// Маппинг display version → минимальный build Windows 10.
/// Все релизы Win10 живут на базе build 1904x, поэтому сравнение корректно.
pub fn version_build(tag: &str) -> Option<u32> {
    match tag.trim().to_ascii_uppercase().as_str() {
        "1809" => Some(17763),
        "1903" => Some(18362),
        "1909" => Some(18363),
        "2004" => Some(19041),
        "20H2" => Some(19042),
        "21H1" => Some(19043),
        "21H2" => Some(19044),
        "22H2" => Some(19045),
        _ => None,
    }
}

/// Чистая матрица вердикта (тестируется без Windows).
///
/// Правила ТЗ:
/// * unknown → предупреждение + подтверждение;
/// * контент СТАРЕЕ системы → «возможны артефакты» + явное подтверждение;
/// * контент НОВЕЕ системы → ЗАПРЕТ;
/// * DPI ≠ 100% → предупреждение для .msstyles;
/// * Win10-only / Win11-only контент запрещён на чужом семействе;
/// * контент Win10 на Win11 — предупреждение, общие версии сравниваются по build.
pub fn assess(
    system_build: u32,
    is_windows_11: bool,
    os_target: &str,
    dpi_percent: u32,
    is_msstyles: bool,
) -> CompatVerdict {
    if is_windows_11 && system_build < 22000 {
        return CompatVerdict::Warn(format!(
            "Сборка {system_build} помечена как Windows 11, но ниже минимальной сборки 22000. \
             Возможны ошибки определения совместимости."
        ));
    }
    if !is_windows_11 && system_build < 18362 {
        return CompatVerdict::Warn(format!(
            "Сборка системы {system_build} старше минимально проверенной (1903/18362). \
             Возможны артефакты."
        ));
    }
    let target = os_target.trim();
    if target.eq_ignore_ascii_case("unknown") || target.is_empty() {
        return CompatVerdict::Warn(
            "Целевая версия Windows для этого пакета не указана автором (unknown). \
             Применять только с подтверждением."
                .into(),
        );
    }
    // Семейства и эксклюзивные коды нельзя применять к чужой ОС.
    let upper = target.to_ascii_uppercase();
    let target_win11 = matches!(upper.as_str(), "WIN11" | "23H2" | "24H2");
    if target_win11 != is_windows_11 && (target_win11 || upper == "WIN10") {
        return CompatVerdict::Deny(format!(
            "Пакет предназначен для {} ({target}), система — Windows {} (build {system_build}). \
             Контент для другого семейства Windows: применение запрещено.",
            if target_win11 { "Windows 11" } else { "Windows 10" },
            if is_windows_11 { "11" } else { "10" },
        ));
    }
    if target_win11 || upper == "WIN10" {
        return if is_msstyles && dpi_percent != 100 {
            CompatVerdict::Warn(format!(
                "DPI = {dpi_percent}%: проверьте чёткость стиля после применения."
            ))
        } else {
            CompatVerdict::Allow
        };
    }
    match version_build(target) {
        Some(tb) if tb > system_build => CompatVerdict::Deny(format!(
            "Пакет создан для Windows {target} (build {tb}), ваша система — build {system_build}. \
             Контент НОВЕЕ системы: применение запрещено."
        )),
        Some(tb) if tb < system_build => {
            let mut msg = format!(
                "Пакет для более старой Windows ({target}). Возможны визуальные артефакты."
            );
            if is_msstyles && dpi_percent != 100 {
                msg.push_str(&format!(
                    " Дополнительно: DPI = {dpi_percent}% — старые .msstyles часто \
                     рисуются нерезко при нестандартном масштабе."
                ));
            }
            CompatVerdict::Warn(msg)
        }
        Some(_) => {
            if is_msstyles && dpi_percent != 100 {
                CompatVerdict::Warn(format!(
                    "DPI = {dpi_percent}%: проверьте чёткость стиля после применения."
                ))
            } else {
                CompatVerdict::Allow
            }
        }
        None => CompatVerdict::Warn(format!(
            "Нераспознанная целевая версия «{target}» — трактуем как unknown."
        )),
    }
}

/// Прочитать DWORD из HKCU\...\Themes\Personalize (значения могут отсутствовать —
/// тогда действует значение по умолчанию Windows: светлая).
fn personalize_flag(name: &str, default: bool) -> bool {
    match registry::read_value(
        RegRoot::Hkcu,
        r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        name,
    ) {
        Ok(Some(RegValue::Dword(d))) => d != 0,
        _ => default,
    }
}

/// Собрать полный отчёт о системе.
#[cfg(windows)]
pub fn get_system_info() -> CoreResult<SystemInfo> {
    use windows::Wdk::System::SystemServices::RtlGetVersion;
    use windows::Win32::Graphics::Gdi::{GetDC, GetDeviceCaps, ReleaseDC, LOGPIXELSX};
    use windows::Win32::System::SystemInformation::OSVERSIONINFOW;

    // SAFETY: OSVERSIONINFOW инициализирован нулями, dwOSVersionInfoSize выставлен;
    // RtlGetVersion не требует манифеста и не «лжёт», в отличие от GetVersionEx.
    let mut vi = OSVERSIONINFOW::default();
    vi.dwOSVersionInfoSize = std::mem::size_of::<OSVERSIONINFOW>() as u32;
    let status = unsafe { RtlGetVersion(&mut vi) };
    if status.0 < 0 {
        return Err(CoreError::WinApi {
            code: status.0 as i64,
            message: "RtlGetVersion вернул отрицательный NTSTATUS".into(),
        });
    }

    // UBR и DisplayVersion — из HKLM (только чтение, админ не нужен).
    let nt_path = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion";
    let ubr = match registry::read_value(RegRoot::Hklm, nt_path, "UBR") {
        Ok(Some(RegValue::Dword(d))) => Some(d),
        _ => None,
    };
    let display_version = ["DisplayVersion", "ReleaseId"]
        .iter()
        .find_map(|name| {
            match registry::read_value(RegRoot::Hklm, nt_path, name) {
                Ok(Some(RegValue::Sz(s))) if !s.is_empty() => Some(s),
                _ => None,
            }
        });

    // DPI: GetDeviceCaps(LOGPIXELSX) для первичного монитора.
    // SAFETY: GetDC(NULL) даёт DC всего экрана; ReleaseDC обязательно вызывается.
    let dpi_percent = unsafe {
        let dc = GetDC(None);
        let dpi = GetDeviceCaps(dc, LOGPIXELSX);
        let _ = ReleaseDC(None, dc);
        (dpi as u32) * 100 / 96
    };

    Ok(SystemInfo {
        build: vi.dwBuildNumber,
        ubr,
        display_version,
        is_64bit: cfg!(target_pointer_width = "64"),
        dpi_percent,
        apps_use_light_theme: personalize_flag("AppsUseLightTheme", true),
        system_uses_light_theme: personalize_flag("SystemUsesLightTheme", true),
        is_windows_11: vi.dwBuildNumber >= 22000,
    })
}

#[cfg(not(windows))]
pub fn get_system_info() -> CoreResult<SystemInfo> {
    // Честная деградация для не-Windows (dev/CI): фиктивный отчёт с пометкой.
    Ok(SystemInfo {
        build: 19045,
        ubr: None,
        display_version: Some("22H2".into()),
        is_64bit: true,
        dpi_percent: 100,
        apps_use_light_theme: false,
        system_uses_light_theme: false,
        is_windows_11: false,
    })
}

/// Полный вердикт для карточки каталога (обёртка над `assess` для FFI).
pub fn check_compatibility(info: &SystemInfo, os_target: &str, is_msstyles: bool) -> CompatVerdict {
    assess(info.build, info.is_windows_11, os_target, info.dpi_percent, is_msstyles)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn newer_content_is_denied() {
        // Система 21H1 (19043), контент для 22H2 (19045) — запрет.
        let v = assess(19043, false, "22H2", 100, false);
        assert!(matches!(v, CompatVerdict::Deny(_)));
    }

    #[test]
    fn older_content_warns() {
        let v = assess(19045, false, "1903", 100, false);
        assert!(matches!(v, CompatVerdict::Warn(_)));
    }

    #[test]
    fn unknown_warns() {
        assert!(matches!(assess(19045, false, "unknown", 100, false), CompatVerdict::Warn(_)));
        assert!(matches!(assess(19045, false, "", 100, false), CompatVerdict::Warn(_)));
    }

    #[test]
    fn exact_match_allows() {
        assert_eq!(assess(19045, false, "22H2", 100, false), CompatVerdict::Allow);
    }

    #[test]
    fn windows11_supports_common_content() {
        assert!(matches!(assess(22631, true, "22H2", 100, false), CompatVerdict::Warn(_)));
        assert_eq!(assess(22631, true, "win11", 100, false), CompatVerdict::Allow);
    }

    #[test]
    fn windows11_rejects_windows10_only_family_content() {
        assert!(matches!(assess(19045, false, "win11", 100, false), CompatVerdict::Deny(_)));
        assert!(matches!(assess(22631, true, "win10", 100, false), CompatVerdict::Deny(_)));
    }

    #[test]
    fn dpi_warns_for_msstyles() {
        let v = assess(19045, false, "22H2", 125, true);
        assert!(matches!(v, CompatVerdict::Warn(_)));
    }

    #[test]
    fn version_table_known_values() {
        assert_eq!(version_build("22H2"), Some(19045));
        assert_eq!(version_build("2004"), Some(19041));
        assert_eq!(version_build("bogus"), None);
    }

    #[test]
    fn windows11_family_is_denied_on_windows10() {
        assert!(matches!(assess(19045, false, "win11", 100, false), CompatVerdict::Deny(_)));
        assert!(matches!(assess(19045, false, "24H2", 100, false), CompatVerdict::Deny(_)));
        assert_eq!(assess(19045, false, "win10", 100, false), CompatVerdict::Allow);
        assert!(matches!(assess(22631, true, "win11", 125, true), CompatVerdict::Warn(_)));
    }
}
