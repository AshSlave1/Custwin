//! Звуки: .wav → %LOCALAPPDATA%\CustMgr\sounds\<scheme>\, затем
//! HKCU\AppEvents\Schemes\Apps\.Default\<событие>\.Current = путь к .wav.
//! Штатный механизм Windows читает именно эту ветку — сторонние утилиты не нужны.
use std::path::PathBuf;

use crate::error::CoreResult;
use crate::registry::{self, RegRoot, RegValue};
use crate::snapshot;

use super::{broadcast_setting_change, cust_subdir, ApplyReport};

const APP_EVENTS_KEY: &str = r"AppEvents\Schemes\Apps\.Default";

/// Стандартные системные события (подмножество, покрывающее типовые схемы).
pub const SOUND_EVENTS: [&str; 14] = [
    "SystemAsterisk", "SystemExclamation", "SystemExit", "SystemHand",
    "SystemNotification", "SystemQuestion", "SystemStart", "SystemStartMenu",
    "WindowsLogon", "WindowsLogoff", "WindowsUnlock", "WindowsLock",
    "ChangeTheme", "MailBeep",
];

/// Применить звуковую схему.
/// `files`: пары (имя события из SOUND_EVENTS, путь к .wav).
pub fn apply_sound_scheme(scheme_name: &str, files: &[(String, PathBuf)]) -> CoreResult<ApplyReport> {
    let dest_dir = cust_subdir("sounds")?.join(crate::applier::cursors::sanitize(scheme_name));

    // Снапшот ДО изменений: вся ветка .Default (рекурсивно) + целевые файлы.
    let touched: Vec<PathBuf> = files
        .iter()
        .map(|(ev, _)| dest_dir.join(format!("{ev}.wav")))
        .collect();
    let snap = snapshot::create_snapshot(
        &format!("звуки: {scheme_name}"),
        "sounds",
        &[(RegRoot::Hkcu, APP_EVENTS_KEY.to_string())],
        &touched,
    )?;
    let snap_id = snap.id.clone();

    let mut steps: Vec<String> = Vec::new();
    let file_steps = files.len();
    let total = file_steps + 1;

    let result = super::run_steps(
        &mut steps,
        |i| {
            if i < file_steps {
                let (ev, src) = &files[i];
                validate_event(ev)?;
                std::fs::create_dir_all(&dest_dir)?;
                let dest = dest_dir.join(format!("{ev}.wav"));
                std::fs::copy(src, &dest)?;
                Ok(format!("файл звука {ev} → {}", dest.display()))
            } else {
                for (ev, _) in files {
                    let dest = dest_dir.join(format!("{ev}.wav"));
                    registry::set_value(
                        RegRoot::Hkcu,
                        &format!("{APP_EVENTS_KEY}\\{ev}\\.Current"),
                        "",
                        &RegValue::Sz(dest.display().to_string()),
                    )?;
                }
                broadcast_setting_change("Environment")?;
                Ok("реестр AppEvents обновлён".into())
            }
        },
        |done| {
            let _ = done;
            snapshot::restore_snapshot(&snap_id)?;
            Ok(())
        },
        total,
    );

    match result {
        Ok(steps) => Ok(ApplyReport {
            snapshot_id: snap_id,
            steps_done: steps,
            auto_rolled_back: false,
            message: format!("Звуковая схема «{scheme_name}» применена."),
        }),
        Err(e) => Err(crate::error::CoreError::Validation(format!(
            "{e} (откат выполнен, снапшот {snap_id})"
        ))),
    }
}

fn validate_event(ev: &str) -> CoreResult<()> {
    if SOUND_EVENTS.contains(&ev) {
        Ok(())
    } else {
        Err(crate::error::CoreError::Validation(format!(
            "неизвестное системное событие «{ev}»; разрешены: {}",
            SOUND_EVENTS.join(", ")
        )))
    }
}
