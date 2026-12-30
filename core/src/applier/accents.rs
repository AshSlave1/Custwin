//! Акцентный цвет и режимы темы:
//! * DWM AccentColor/ColorizationColor — HKCU\Software\Microsoft\Windows\DWM
//!   (цвет в формате 0xAABBGGRR — ABGR, как хранит Windows);
//! * ColorPrevalence — показывать акцент на поверхностях/панели задач;
//! * AppsUseLightTheme и SystemUsesLightTheme — РАЗДЕЛЬНЫЕ настройки
//!   (приложения vs оболочка), никогда не пишем их вместе «за компанию».
use crate::error::{CoreError, CoreResult};
use crate::registry::{self, RegRoot, RegValue};
use crate::snapshot;

use super::scope::{self, reg_path};
use super::{ApplyReport, Target};

const DWM_KEY: &str = r"Software\Microsoft\Windows\DWM";
const PERSONALIZE_KEY: &str = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize";

/// RGB → ABGR DWORD, как хранит Windows (старший байт — альфа 0xFF).
pub fn rgb_to_abgr(r: u8, g: u8, b: u8) -> u32 {
    0xFF00_0000 | (u32::from(b) << 16) | (u32::from(g) << 8) | u32::from(r)
}

/// Имя акцента для журнала и плана.
fn accent_label(target: Target, r: u8, g: u8, b: u8) -> String {
    let hex = format!("#{r:02X}{g:02X}{b:02X}");
    match target {
        Target::Live | Target::DryRun => hex,
        Target::Sandbox => format!("{hex} (песочница)"),
    }
}

/// Применить акцентный цвет.
pub fn apply_accent(r: u8, g: u8, b: u8, on_taskbar: bool, on_titlebars: bool) -> CoreResult<ApplyReport> {
    apply_accent_target(r, g, b, on_taskbar, on_titlebars, Target::Live)
}

/// Применить акцентный цвет в выбранном режиме.
pub fn apply_accent_target(
    r: u8,
    g: u8,
    b: u8,
    on_taskbar: bool,
    on_titlebars: bool,
    target: Target,
) -> CoreResult<ApplyReport> {
    let abgr = rgb_to_abgr(r, g, b);
    let dwm_key = reg_path(target, DWM_KEY);
    let personalize_key = reg_path(target, PERSONALIZE_KEY);
    let flags = (u32::from(on_taskbar), u32::from(on_titlebars));

    if target == Target::DryRun {
        return Ok(ApplyReport {
            snapshot_id: String::new(),
            steps_done: vec![
                format!("план: HKCU\\{dwm_key}\\AccentColor = {abgr:#010X}"),
                format!("план: HKCU\\{dwm_key}\\ColorPrevalence = {}", flags.0),
                format!("план: HKCU\\{personalize_key}\\ColorPrevalence = {}", flags.0),
                format!("план: HKCU\\{dwm_key}\\AccentColorInactiveTitlebar = {}", flags.1),
            ],
            auto_rolled_back: false,
            message: format!("План акцента {}; изменения не выполнялись.", accent_label(target, r, g, b)),
        });
    }

    let snap = scope::snapshot(
        &format!("акцент #{}", accent_label(target, r, g, b)),
        "accents",
        &[
            (RegRoot::Hkcu, dwm_key.clone()),
            (RegRoot::Hkcu, personalize_key.clone()),
        ],
        &[],
        target,
    )?;
    let snap_id = scope::snapshot_id(&snap);

    let mut steps: Vec<String> = Vec::new();
    let result = super::run_steps(
        &mut steps,
        |i| match i {
            0 => {
                registry::set_value(RegRoot::Hkcu, &dwm_key, "AccentColor", &RegValue::Dword(abgr))?;
                registry::set_value(RegRoot::Hkcu, &dwm_key, "ColorizationColor", &RegValue::Dword(abgr))?;
                registry::set_value(RegRoot::Hkcu, &dwm_key, "ColorizationAfterglow", &RegValue::Dword(abgr))?;
                Ok("DWM AccentColor/ColorizationColor записаны".into())
            }
            1 => {
                registry::set_value(RegRoot::Hkcu, &dwm_key, "ColorPrevalence", &RegValue::Dword(flags.0))?;
                registry::set_value(
                    RegRoot::Hkcu,
                    &personalize_key,
                    "ColorPrevalence",
                    &RegValue::Dword(flags.0),
                )?;
                Ok(format!("ColorPrevalence = {}", flags.0))
            }
            _ => {
                registry::set_value(
                    RegRoot::Hkcu,
                    &dwm_key,
                    "AccentColorInactiveTitlebar",
                    &RegValue::Dword(flags.1),
                )?;
                scope::notify("ImmersiveColorSet", target)?;
                Ok("ImmersiveColorSet разослан".into())
            }
        },
        |done| {
            let _ = done;
            if !snap_id.is_empty() {
                snapshot::restore_snapshot(&snap_id)?;
            }
            scope::notify("ImmersiveColorSet", target)?;
            Ok(())
        },
        3,
    );

    match result {
        Ok(steps) => Ok(ApplyReport {
            snapshot_id: snap_id,
            steps_done: steps,
            auto_rolled_back: false,
            message: format!("Акцентный цвет {} применён.", accent_label(target, r, g, b)),
        }),
        Err(e) => Err(CoreError::Validation(format!(
            "{e} (откат выполнен, снапшот {snap_id})"
        ))),
    }
}

/// Режим темы ПРИЛОЖЕНИЙ (AppsUseLightTheme) — не трогает SystemUseLightTheme.
pub fn set_apps_theme_mode(light: bool) -> CoreResult<()> {
    set_apps_theme_mode_target(light, Target::Live)
}

/// Режим темы приложений в выбранном режиме.
pub fn set_apps_theme_mode_target(light: bool, target: Target) -> CoreResult<()> {
    set_theme_flag("AppsUseLightTheme", light, target)
}

/// Режим темы ОБОЛОЧКИ/системы (SystemUsesLightTheme) — отдельный от приложений.
pub fn set_system_theme_mode(light: bool) -> CoreResult<()> {
    set_system_theme_mode_target(light, Target::Live)
}

/// Режим темы оболочки в выбранном режиме.
pub fn set_system_theme_mode_target(light: bool, target: Target) -> CoreResult<()> {
    set_theme_flag("SystemUsesLightTheme", light, target)
}

fn set_theme_flag(name: &str, light: bool, target: Target) -> CoreResult<()> {
    if !scope::writes_state(target) {
        return Err(CoreError::Validation(format!(
            "режим {name} не применяется в dry-run: используйте apply с Target::DryRun для плана"
        )));
    }
    registry::set_value(
        RegRoot::Hkcu,
        &reg_path(target, PERSONALIZE_KEY),
        name,
        &RegValue::Dword(u32::from(light)),
    )?;
    scope::notify("ImmersiveColorSet", target)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rgb_to_abgr_sets_alpha_and_swaps_channels() {
        // Windows хранит цвет как 0xAABBGGRR: красный уходит в младший байт.
        assert_eq!(rgb_to_abgr(0x12, 0x34, 0x56), 0xFF56_3412);
        assert_eq!(rgb_to_abgr(255, 0, 0), 0xFF00_00FF);
        assert_eq!(rgb_to_abgr(0, 0, 255), 0xFFFF_0000);
        assert_eq!(rgb_to_abgr(0, 0, 0), 0xFF00_0000);
    }

    #[test]
    fn dry_run_accent_plans_live_paths_without_snapshot() {
        let report = apply_accent_target(0x12, 0x34, 0x56, true, false, Target::DryRun)
            .expect("план акцента");
        assert!(report.snapshot_id.is_empty());
        assert_eq!(report.steps_done.len(), 4);
        assert!(report.steps_done[0].contains(r"Software\Microsoft\Windows\DWM\AccentColor = 0xFF563412"));
        // План обязан описывать живые ветки, а не песочницу.
        assert!(!report.steps_done[0].contains("Sandbox"));
        assert!(report.message.contains("#123456"));
        assert!(report.message.contains("не выполнялись"));
    }

    #[test]
    fn theme_flag_refuses_dry_run_instead_of_pretending() {
        let err = set_apps_theme_mode_target(true, Target::DryRun).unwrap_err();
        assert!(err.to_string().contains("dry-run"), "{err}");
    }
}
