//! Applier'ы: применение кастомизации по категориям. Каждый applier:
//! 1) создаёт снапшот затрагиваемых веток/файлов (правило 2);
//! 2) выполняет шаги применения;
//! 3) при ошибке на шаге N автоматически откатывает шаги 1..N-1.
//!
//! Все WinAPI-вызовы — локальные unsafe-блоки с SAFETY-комментариями.
pub mod accents;
pub mod cursors;
pub mod icons;
pub mod sounds;
pub mod taskbar;
pub mod themes;
pub mod wallpaper;

use serde::{Deserialize, Serialize};

use crate::error::{CoreError, CoreResult};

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

/// Рабочая папка приложения: %LOCALAPPDATA%\CustMgr.
pub fn cust_dir() -> CoreResult<std::path::PathBuf> {
    let local = std::env::var("LOCALAPPDATA")
        .map_err(|_| CoreError::Validation("LOCALAPPDATA не определена".into()))?;
    Ok(std::path::PathBuf::from(local).join("CustMgr"))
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
