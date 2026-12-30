//! Applier'ы: применение кастомизации по категориям. Каждый applier:
//! 1) создаёт снапшот затрагиваемых веток/файлов (правило 2);
//! 2) выполняет шаги применения;
//! 3) при ошибке на шаге N автоматически откатывает шаги 1..N-1.
//!
//! Все WinAPI-вызовы — локальные unsafe-блоки с SAFETY-комментариями.
pub mod accents;
pub mod cursors;
pub mod icons;
pub mod plan;
pub mod scope;
pub mod sounds;
pub mod taskbar;
pub mod themes;
pub mod wallpaper;

use serde::{Deserialize, Serialize};

use crate::error::{CoreError, CoreResult};

/// Режим выполнения операции.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Target {
    /// Записать настройки в профиль Windows пользователя.
    Live,
    /// Изолировать поддерживаемые записи под HKCU\\Software\\Veneer\\Sandbox.
    Sandbox,
    /// Только построить план; не читать и не менять состояние системы.
    DryRun,
}

/// Отчёт о применении: что сделано и чем откатывать.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ApplyReport {
    /// id снапшота, созданного перед применением (ключ отката).
    pub snapshot_id: String,
    /// Названия выполненных шагов (журналируется оболочкой).
    pub steps_done: Vec<String>,
    /// Был ли выполнен автоматический промежуточный откат из-за ошибки.
    pub auto_rolled_back: bool,
    /// Человекочитаемое резюме.
    pub message: String,
}

/// Рабочая папка приложения: %LOCALAPPDATA%\Veneer.
pub fn cust_dir() -> CoreResult<std::path::PathBuf> {
    let local = std::env::var("LOCALAPPDATA")
        .map_err(|_| CoreError::Validation("LOCALAPPDATA не определена".into()))?;
    Ok(std::path::PathBuf::from(local).join("Veneer"))
}

/// Подпапка рабочей директории (создаётся при необходимости).
pub fn cust_subdir(name: &str) -> CoreResult<std::path::PathBuf> {
    let p = cust_dir()?.join(name);
    std::fs::create_dir_all(&p)?;
    Ok(p)
}

/// Широковещательная рассылка WM_SETTINGCHANGE — Explorer/DWM подхватывают
/// изменения реестра без перезагрузки.
#[cfg(windows)]
pub fn broadcast_setting_change(section: &str) -> CoreResult<()> {
    use windows::Win32::Foundation::{LPARAM, WPARAM};
    use windows::Win32::UI::WindowsAndMessaging::{
        SendMessageTimeoutW, HWND_BROADCAST, SMTO_ABORTIFHUNG, WM_SETTINGCHANGE,
    };

    let wide: Vec<u16> = section.encode_utf16().chain(std::iter::once(0)).collect();
    let mut result: usize = 0;
    // SAFETY: HWND_BROADCAST — валидный псевдо-адресат; wide нуль-терминирован и
    // живёт до возврата; таймаут 5 c защищает от зависших получателей.
    unsafe {
        SendMessageTimeoutW(
            HWND_BROADCAST,
            WM_SETTINGCHANGE,
            WPARAM(0),
            LPARAM(wide.as_ptr() as isize),
            SMTO_ABORTIFHUNG,
            5000,
            Some(&mut result),
        );
    }
    Ok(())
}

#[cfg(not(windows))]
pub fn broadcast_setting_change(_section: &str) -> CoreResult<()> {
    Ok(()) // дев-сборка: рассылать некому, шаг считается выполненным
}

/// Живое обновление оболочки после отката снапшота.
///
/// Восстановление реестра и файлов само по себе экран не перерисовывает:
/// курсоры, обои и палитра читаются при входе в сеанс или по оповещению.
/// Поэтому после `snapshot::restore_snapshot` ядро просит систему перечитать
/// значения тем же штатным путём, каким их меняло применение, — иначе снятие
/// пакета выглядело бы как «ничего не произошло» до перезагрузки.
pub fn refresh_after_restore(category: &str) -> CoreResult<()> {
    match category {
        "cursors" => cursors::refresh(),
        "wallpaper" => wallpaper::refresh(),
        "themes" | "accents" => broadcast_setting_change("ImmersiveColorSet"),
        _ => broadcast_setting_change("Environment"),
    }
}

/// Внутренний помощник: выполнить шаги; при ошибке — откат уже сделанного
/// замыканием `rollback`, затем вернуть исходную ошибку.
pub(crate) fn run_steps(
    steps: &mut Vec<String>,
    mut apply_step: impl FnMut(usize) -> CoreResult<String>,
    rollback: impl FnOnce(&[String]) -> CoreResult<()>,
    step_count: usize,
) -> CoreResult<Vec<String>> {
    for i in 0..step_count {
        match apply_step(i) {
            Ok(name) => steps.push(name),
            Err(e) => {
                // Ошибка на шаге i → автоматический откат шагов 0..i (правило 2).
                rollback(steps)?;
                return Err(CoreError::Validation(format!(
                    "сбой на шаге {} ({}): {e}; выполнен автоматический откат",
                    i + 1,
                    steps.last().map(String::as_str).unwrap_or("-")
                )));
            }
        }
    }
    Ok(std::mem::take(steps))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn run_steps_returns_all_done_steps() {
        let mut steps = Vec::new();
        let out = run_steps(
            &mut steps,
            |i| Ok(format!("шаг {i}")),
            |_| Ok(()),
            3,
        )
        .unwrap();
        assert_eq!(out, vec!["шаг 0", "шаг 1", "шаг 2"]);
    }

    #[test]
    fn run_steps_rolls_back_and_reports_step_number() {
        let mut steps = Vec::new();
        let mut rolled_back = false;
        let err = run_steps(
            &mut steps,
            |i| {
                if i == 1 {
                    Err(CoreError::Validation("бум".into()))
                } else {
                    Ok("первый".into())
                }
            },
            |done| {
                rolled_back = done == ["первый"];
                Ok(())
            },
            3,
        )
        .unwrap_err();
        assert!(rolled_back);
        let text = err.to_string();
        assert!(text.contains("шаге 2"));
        assert!(text.contains("бум"));
        assert!(text.contains("автоматический откат"));
    }

    #[test]
    fn unknown_tweak_is_rejected_with_supported_list() {
        let err = taskbar::known_tweak("nope");
        assert!(err.is_none());
        assert!(taskbar::known_tweak("small_icons").is_some());
        assert!(taskbar::known_tweak("glom_always").is_some());
        assert!(taskbar::known_tweak("transparency").is_some());
        assert!(taskbar::known_tweak("show_seconds").is_some());
    }
}
