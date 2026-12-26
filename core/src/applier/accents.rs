//! Акцентный цвет и режимы темы:
//! * DWM AccentColor/ColorizationColor — HKCU\Software\Microsoft\Windows\DWM
//!   (цвет в формате 0xAABBGGRR — ABGR, как хранит Windows);
//! * ColorPrevalence — показывать акцент на поверхностях/панели задач;
//! * AppsUseLightTheme и SystemUsesLightTheme — РАЗДЕЛЬНЫЕ настройки
//!   (приложения vs оболочка), никогда не пишем их вместе «за компанию».
use crate::error::{CoreError, CoreResult};
use crate::registry::{self, RegRoot, RegValue};
use crate::snapshot;

use super::{broadcast_setting_change, ApplyReport};

const DWM_KEY: &str = r"Software\Microsoft\Windows\DWM";
const PERSONALIZE_KEY: &str = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize";

/// RGB → ABGR DWORD, как хранит Windows (старший байт — альфа 0xFF).
pub fn rgb_to_abgr(r: u8, g: u8, b: u8) -> u32 {
    0xFF00_0000 | (u32::from(b) << 16) | (u32::from(g) << 8) | u32::from(r)
}

/// Применить акцентный цвет.
pub fn apply_accent(r: u8, g: u8, b: u8, on_taskbar: bool, on_titlebars: bool) -> CoreResult<ApplyReport> {
    let snap = snapshot::create_snapshot(
        &format!("акцент #{r:02X}{g:02X}{b:02X}"),
        "accents",
        &[
            (RegRoot::Hkcu, DWM_KEY.to_string()),
            (RegRoot::Hkcu, PERSONALIZE_KEY.to_string()),
        ],
        &[],
    )?;
    let snap_id = snap.id.clone();
    let abgr = rgb_to_abgr(r, g, b);

    let mut steps: Vec<String> = Vec::new();
    let result = super::run_steps(
        &mut steps,
        |i| match i {
            0 => {
                registry::set_value(RegRoot::Hkcu, DWM_KEY, "AccentColor", &RegValue::Dword(abgr))?;
                registry::set_value(RegRoot::Hkcu, DWM_KEY, "ColorizationColor", &RegValue::Dword(abgr))?;
                registry::set_value(RegRoot::Hkcu, DWM_KEY, "ColorizationAfterglow", &RegValue::Dword(abgr))?;
                Ok("DWM AccentColor/ColorizationColor записаны".into())
            }
            1 => {
                registry::set_value(
                    RegRoot::Hkcu,
                    DWM_KEY,
                    "ColorPrevalence",
                    &RegValue::Dword(u32::from(on_taskbar)),
                )?;
                registry::set_value(
                    RegRoot::Hkcu,
                    PERSONALIZE_KEY,
                    "ColorPrevalence",
                    &RegValue::Dword(u32::from(on_taskbar)),
                )?;
                Ok(format!("ColorPrevalence = {}", u32::from(on_taskbar)))
            }
            _ => {
                registry::set_value(
                    RegRoot::Hkcu,
                    DWM_KEY,
                    "AccentColorInactiveTitlebar",
                    &RegValue::Dword(u32::from(on_titlebars)),
                )?;
                broadcast_setting_change("ImmersiveColorSet")?;
                Ok("ImmersiveColorSet разослан".into())
            }
        },
        |done| {
            let _ = done;
            snapshot::restore_snapshot(&snap_id)?;
            broadcast_setting_change("ImmersiveColorSet")?;
            Ok(())
        },
        3,
    );

    match result {
        Ok(steps) => Ok(ApplyReport {
            snapshot_id: snap_id,
            steps_done: steps,
            auto_rolled_back: false,
            message: "Акцентный цвет применён.".into(),
        }),
        Err(e) => Err(CoreError::Validation(format!(
            "{e} (откат выполнен, снапшот {snap_id})"
        ))),
    }
}

/// Режим темы ПРИЛОЖЕНИЙ (AppsUseLightTheme) — не трогает SystemUseLightTheme.
pub fn set_apps_theme_mode(light: bool) -> CoreResult<()> {
    registry::set_value(
        RegRoot::Hkcu,
        PERSONALIZE_KEY,
        "AppsUseLightTheme",
        &RegValue::Dword(u32::from(light)),
    )?;
    broadcast_setting_change("ImmersiveColorSet")
}

/// Режим темы ОБОЛОЧКИ/системы (SystemUsesLightTheme) — отдельный от приложений.
pub fn set_system_theme_mode(light: bool) -> CoreResult<()> {
    registry::set_value(
        RegRoot::Hkcu,
        PERSONALIZE_KEY,
        "SystemUsesLightTheme",
        &RegValue::Dword(u32::from(light)),
    )?;
    broadcast_setting_change("ImmersiveColorSet")
}
