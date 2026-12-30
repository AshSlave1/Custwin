//! veneer-core — системное ядро менеджера кастомизации Veneer.
//!
//! Правило проекта: ЛЮБОЕ обращение к реестру/WinAPI/файлам вне рабочей папки —
//! только здесь. Python-оболочка не содержит ни одного ctypes/winreg.
//!
//! `unsafe` запрещён на уровне крейта и точечно разрешён (`#![allow(unsafe_code)]`)
//! только в модулях, где сосредоточены WinAPI-вызовы: `registry`, `compat`,
//! `applier/*`. Каждый unsafe-блок снабжён SAFETY-комментарием.
//!
//! Часть логики (матрица совместимости, INI-парсер .theme, планирование отката) —
//! чистые функции без WinAPI: они компилируются и тестируются на любой ОС,
//! поэтому `cargo test` зелёный и в CI без Windows (WinAPI-ветки под `cfg(windows)`).
#![deny(unsafe_code)]
#![deny(clippy::all)]
#![deny(missing_docs)]
// PyO3 0.22 генерирует в обёртках `#[pyfunction]` лишние `Into::into` для
// `PyErr`; предупреждение о них приходит на наши сигнатуры, а не на наш код.
#![allow(clippy::useless_conversion)]

#[allow(unsafe_code)] // WinAPI: SendMessageTimeoutW и applier-модули
pub mod applier;
#[allow(unsafe_code)] // WinAPI: RtlGetVersion, GetDeviceCaps
pub mod compat;
pub mod error;
pub mod ffi;
#[allow(unsafe_code)] // WinAPI: реестр
pub mod registry;
pub mod snapshot;
#[allow(unsafe_code)] // WinAPI: COM IThemeManager2, события, IFEO
pub mod theme_hook;

use pyo3::prelude::*;

/// PyO3-модуль `veneer_core`, импортируемый из Python.
/// Регистрация вынесена в `ffi`, чтобы каждый #[pyfunction] был обёрнут в catch_unwind.
#[pymodule]
fn veneer_core(py: Python<'_>, m: &Bound<'_, PyModule>) -> PyResult<()> {
    ffi::register(py, m)
}
