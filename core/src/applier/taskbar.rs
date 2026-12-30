//! Панель задач — нативные твики:
//! * прозрачность: HKCU\...\Themes\Personalize\EnableTransparency;
//! * маленькие кнопки: Explorer\Advanced\TaskbarSmallIcons;
//! * объединение кнопок: Explorer\Advanced\TaskbarGlomLevel;
//! * цвет панели задач — через accents (ColorPrevalence + DWM AccentColor).
//!
//! Модуль «инъекции в explorer» (StartIsBack-подобные моды) — отдельный,
//! по правилу 7 реализован контрактом + честной заглушкой: DLL-инъекция в
//! explorer.exe запрещена архитектурой Veneer.
use crate::error::{CoreError, CoreResult};
use crate::registry::{self, RegRoot, RegValue};
use crate::snapshot;

use super::scope::{self, reg_path};
use super::{ApplyReport, Target};

const ADVANCED_KEY: &str = r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced";
const PERSONALIZE_KEY: &str = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize";

/// Имена поддерживаемых нативных твиков → (ветка, имя значения).
pub fn known_tweak(name: &str) -> Option<(&'static str, &'static str)> {
    match name {
        "small_icons" => Some((ADVANCED_KEY, "TaskbarSmallIcons")),
        "glom_always" => Some((ADVANCED_KEY, "TaskbarGlomLevel")),
        "transparency" => Some((PERSONALIZE_KEY, "EnableTransparency")),
        "show_seconds" => Some((ADVANCED_KEY, "ShowSecondsInSystemClock")),
        _ => None,
    }
}

/// Спланировать нативный твик панели задач без обращения к Windows.
pub fn plan_taskbar_tweak(name: &str, value: u32) -> CoreResult<ApplyReport> {
    let (key, value_name) = known_tweak(name).ok_or_else(|| {
        CoreError::Validation(format!(
            "неизвестный твик «{name}»; поддерживаются: small_icons, glom_always, transparency, show_seconds"
        ))
    })?;
    Ok(ApplyReport {
        snapshot_id: String::new(),
        steps_done: vec![format!("план: HKCU\\{key}\\{value_name} = {value}")],
        auto_rolled_back: false,
        message: format!("План твика «{name}» построен; изменения не выполнялись."),
    })
}

/// Применить один нативный твик (значение DWORD) в выбранном режиме.
pub fn apply_taskbar_tweak_target(name: &str, value: u32, target: Target) -> CoreResult<ApplyReport> {
    if target == Target::DryRun {
        return plan_taskbar_tweak(name, value);
    }
    let (key, value_name) = known_tweak(name).ok_or_else(|| {
        CoreError::Validation(format!(
            "неизвестный твик «{name}»; поддерживаются: small_icons, glom_always, transparency, show_seconds"
        ))
    })?;

    let key = reg_path(target, key);
    let snap = scope::snapshot(
        &format!("панель задач: {name}={value}"),
        "taskbar",
        &[(RegRoot::Hkcu, key.clone())],
        &[],
        target,
    )?;
    let snap_id = scope::snapshot_id(&snap);

    match registry::set_value(RegRoot::Hkcu, &key, value_name, &RegValue::Dword(value)) {
        Ok(()) => {
            scope::notify("Environment", target)?;
            Ok(ApplyReport {
                snapshot_id: snap_id,
                steps_done: vec![format!("{key}\\{value_name} = {value}")],
                auto_rolled_back: false,
                message: if target == Target::Live {
                    format!("Твик «{name}» применён.")
                } else {
                    format!("Твик «{name}» применён в песочнице (система не изменена).")
                },
            })
        }
        Err(e) => {
            if !snap_id.is_empty() {
                let _ = snapshot::restore_snapshot(&snap_id);
            }
            Err(e)
        }
    }
}

/// Применить твик непосредственно к профилю Windows пользователя.
pub fn apply_taskbar_tweak(name: &str, value: u32) -> CoreResult<ApplyReport> {
    apply_taskbar_tweak_target(name, value, Target::Live)
}

/// Контракт модуля «продвинутые твики панели задач» (инъекции в explorer).
/// Правило 7: контракт + честная заглушка, бейдж «недоступно» в UI.
pub trait ExplorerTweaksProvider {
    /// Применить продвинутый твик (изменение поведения explorer через инъекцию).
    fn apply_advanced_tweak(&self, tweak_id: &str) -> CoreResult<ApplyReport>;
}

/// Заглушка по правилу 7 — не имитирует работу, сообщает причину.
pub struct ExplorerTweaksUnavailable;

impl ExplorerTweaksProvider for ExplorerTweaksUnavailable {
    fn apply_advanced_tweak(&self, tweak_id: &str) -> CoreResult<ApplyReport> {
        Err(CoreError::ModuleUnavailable(format!(
            "продвинутый твик «{tweak_id}» недоступен в этой сборке: требуется \
             внедрение кода в explorer.exe, что запрещено политикой Veneer. \
             Нативные твики (прозрачность, размер, группировка) доступны во вкладке."
        )))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn dry_run_builds_plan_without_snapshot() {
        let report = plan_taskbar_tweak("show_seconds", 1).expect("план");
        assert!(report.snapshot_id.is_empty());
        assert!(report.steps_done[0].contains("ShowSecondsInSystemClock = 1"));
        assert!(report.message.contains("не выполнялись"));
    }

    #[test]
    fn dry_run_rejects_unknown_tweak() {
        let error = plan_taskbar_tweak("unknown", 1).unwrap_err();
        assert!(error.to_string().contains("неизвестный твик"));
    }

    #[test]
    fn target_serializes_for_api_contract() {
        assert_eq!(serde_json::to_string(&Target::DryRun).unwrap(), "\"dry_run\"");
        assert_eq!(serde_json::to_string(&Target::Sandbox).unwrap(), "\"sandbox\"");
    }
}
