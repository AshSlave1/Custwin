//! Звуки: .wav → %LOCALAPPDATA%\Veneer\sounds\<scheme>\, затем
//! HKCU\AppEvents\Schemes\Apps\.Default\<событие>\.Current = путь к .wav.
//! Штатный механизм Windows читает именно эту ветку — сторонние утилиты не нужны.
use std::path::PathBuf;

use crate::error::CoreResult;
use crate::registry::{self, RegRoot, RegValue};
use crate::snapshot;

use super::scope::{self, reg_path};
use super::{ApplyReport, Target};

const APP_EVENTS_KEY: &str = r"AppEvents\Schemes\Apps\.Default";

/// Стандартные системные события (подмножество, покрывающее типовые схемы).
pub const SOUND_EVENTS: [&str; 14] = [
    "SystemAsterisk", "SystemExclamation", "SystemExit", "SystemHand",
    "SystemNotification", "SystemQuestion", "SystemStart", "SystemStartMenu",
    "WindowsLogon", "WindowsLogoff", "WindowsUnlock", "WindowsLock",
    "ChangeTheme", "MailBeep",
];

/// Применить звуковую схему в профиль пользователя.
/// `files`: пары (имя события из SOUND_EVENTS, путь к .wav).
pub fn apply_sound_scheme(scheme_name: &str, files: &[(String, PathBuf)]) -> CoreResult<ApplyReport> {
    apply_sound_scheme_target(scheme_name, files, Target::Live)
}

/// Применить звуковую схему в выбранном режиме.
pub fn apply_sound_scheme_target(
    scheme_name: &str,
    files: &[(String, PathBuf)],
    target: Target,
) -> CoreResult<ApplyReport> {
    let dest_dir = scope::work_dir(target, "sounds")?.join(crate::applier::cursors::sanitize(scheme_name));
    let app_events_key = reg_path(target, APP_EVENTS_KEY);

    if target == Target::DryRun {
        let mut steps = Vec::with_capacity(files.len() + 1);
        for (ev, src) in files {
            // План обязан ловить недопустимые события так же, как применение.
            validate_event(ev)?;
            let hint = if src.is_file() {
                String::new()
            } else {
                " (не найден)".to_string()
            };
            steps.push(format!(
                "план: файл звука {ev} {} → {}{hint}",
                src.display(),
                dest_dir.join(format!("{ev}.wav")).display()
            ));
        }
        steps.push(format!(
            "план: HKCU\\{app_events_key}\\<событие>\\.Current → {} значений",
            files.len()
        ));
        return Ok(ApplyReport {
            snapshot_id: String::new(),
            steps_done: steps,
            auto_rolled_back: false,
            message: format!(
                "План звуковой схемы «{scheme_name}»: {} файлов; звуки не изменялись.",
                files.len()
            ),
        });
    }

    // Снапшот ДО изменений: вся ветка .Default (рекурсивно) + целевые файлы.
    let touched: Vec<PathBuf> = files
        .iter()
        .map(|(ev, _)| dest_dir.join(format!("{ev}.wav")))
        .collect();
    let snap = scope::snapshot(
        &format!("звуки: {scheme_name}"),
        "sounds",
        &[(RegRoot::Hkcu, app_events_key.clone())],
        &touched,
        target,
    )?;
    let snap_id = scope::snapshot_id(&snap);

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
                        &format!("{app_events_key}\\{ev}\\.Current"),
                        "",
                        &RegValue::Sz(dest.display().to_string()),
                    )?;
                }
                scope::notify("Environment", target)?;
                Ok(format!("реестр HKCU\\{app_events_key} обновлён"))
            }
        },
        |done| {
            let _ = done;
            if !snap_id.is_empty() {
                snapshot::restore_snapshot(&snap_id)?;
            }
            Ok(())
        },
        total,
    );

    match result {
        Ok(steps) => Ok(ApplyReport {
            snapshot_id: snap_id,
            steps_done: steps,
            auto_rolled_back: false,
            message: if target == Target::Live {
                format!("Звуковая схема «{scheme_name}» применена.")
            } else {
                format!("Звуковая схема «{scheme_name}» применена в песочнице (звуки системы не тронуты).")
            },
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

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn known_events_are_accepted() {
        for ev in SOUND_EVENTS {
            assert!(validate_event(ev).is_ok(), "{ev}");
        }
    }

    #[test]
    fn unknown_event_is_rejected_with_allowed_list() {
        let err = validate_event("NotAnEvent").unwrap_err();
        let text = err.to_string();
        assert!(text.contains("NotAnEvent"));
        assert!(text.contains("SystemStart"));
        assert!(text.contains("MailBeep"));
    }

    #[test]
    fn sound_events_match_python_table() {
        // Синхронность с packages/formats/sounds.py::SOUND_EVENTS.
        assert_eq!(SOUND_EVENTS.len(), 14);
        assert_eq!(SOUND_EVENTS[0], "SystemAsterisk");
        assert_eq!(SOUND_EVENTS[SOUND_EVENTS.len() - 1], "MailBeep");
    }

    #[test]
    fn dry_run_sounds_plans_every_event_without_writing() {
        let files = vec![
            ("SystemStart".to_string(), PathBuf::from("missing/start.wav")),
            ("SystemExit".to_string(), PathBuf::from("missing/exit.wav")),
        ];
        let report = apply_sound_scheme_target("Demo", &files, Target::DryRun).expect("план звуков");
        assert!(report.snapshot_id.is_empty());
        assert_eq!(report.steps_done.len(), 3);
        assert!(report.steps_done[2].contains(r"AppEvents\Schemes\Apps\.Default"));
        assert!(!report.steps_done[2].contains("Sandbox"));
        assert!(report.message.contains("не изменялись"));
    }

    #[test]
    fn dry_run_sounds_rejects_unknown_event_before_any_plan() {
        let files = vec![("NotAnEvent".to_string(), PathBuf::from("a.wav"))];
        let err = apply_sound_scheme_target("Demo", &files, Target::DryRun).unwrap_err();
        assert!(err.to_string().contains("неизвестное системное событие"), "{err}");
    }
}
