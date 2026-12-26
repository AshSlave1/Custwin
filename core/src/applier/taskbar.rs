//! Панель задач — нативные твики:
//! * прозрачность: HKCU\...\Themes\Personalize\EnableTransparency;
//! * маленькие кнопки: Explorer\Advanced\TaskbarSmallIcons;
//! * объединение кнопок: Explorer\Advanced\TaskbarGlomLevel;
//! * цвет панели задач — через accents (ColorPrevalence + DWM AccentColor).
//!
//! Модуль «инъекции в explorer» (StartIsBack-подобные моды) — отдельный,
//! по правилу 7 реализован контрактом + честной заглушкой: DLL-инъекция в
//! explorer.exe запрещена архитектурой CustMgr.
use crate::error::{CoreError, CoreResult};
use crate::registry::{self, RegRoot, RegValue};
use crate::snapshot;

use super::{broadcast_setting_change, ApplyReport};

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

/// Применить один нативный твик (значение DWORD). Снапшот ветки — ДО записи.
pub fn apply_taskbar_tweak(name: &str, value: u32) -> CoreResult<ApplyReport> {
    let (key, value_name) = known_tweak(name).ok_or_else(|| {
        CoreError::Validation(format!(
            "неизвестный твик «{name}»; поддерживаются: small_icons, glom_always, transparency, show_seconds"
        ))
    })?;

    let snap = snapshot::create_snapshot(
        &format!("панель задач: {name}={value}"),
        "taskbar",
        &[(RegRoot::Hkcu, key.to_string())],
        &[],
    )?;
    let snap_id = snap.id.clone();

    match registry::set_value(RegRoot::Hkcu, key, value_name, &RegValue::Dword(value)) {
        Ok(()) => {
            broadcast_setting_change("Environment")?;
            Ok(ApplyReport {
                snapshot_id: snap_id,
                steps_done: vec![format!("{key}\\{value_name} = {value}")],
                auto_rolled_back: false,
                message: format!("Твик «{name}» применён."),
            })
        }
        Err(e) => {
            let _ = snapshot::restore_snapshot(&snap_id);
            Err(e)
        }
    }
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
             внедрение кода в explorer.exe, что запрещено политикой CustMgr. \
             Нативные твики (прозрачность, размер, группировка) доступны во вкладке."
        )))
    }
}
