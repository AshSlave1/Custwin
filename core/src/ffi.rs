//! Граница FFI (PyO3). Правила:
//! * каждая экспортируемая функция обёрнута в `catch_unwind` — НИ ОДНА паника
//!   Rust не пересекает границу и не роняет интерпретатор Python;
//! * каждый вариант `CoreError` маппится в отдельное Python-исключение;
//! * `anyhow` не используется на границе;
//! * ВСЕ блокирующие вызовы ядра выполняются внутри `py.allow_threads(...)`:
//!   Rust-код не держит GIL во время WinAPI/файловых операций, поэтому потоки
//!   Python/Qt (включая главный поток UI) не могут встать на GIL-дедлоке.
//!   К Python-объектам (`Bound`, `PyDict`) обращение идёт только до и после
//!   `allow_threads`, когда GIL снова удерживается.
use pyo3::create_exception;
use pyo3::exceptions::PyRuntimeError;
use pyo3::prelude::*;
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::path::PathBuf;

use crate::applier;
use crate::applier::themes::ThemesProvider;
use crate::compat;
use crate::error::{CoreError, CoreResult};
use crate::registry::RegRoot;
use crate::snapshot;

create_exception!(veneer_core, CoreRegistryError, PyRuntimeError, "Ошибка реестра Windows");
create_exception!(veneer_core, CoreWinApiError, PyRuntimeError, "Ошибка WinAPI");
create_exception!(veneer_core, CoreCompatError, PyRuntimeError, "Несовместимость с системой");
create_exception!(veneer_core, CoreIoError, PyRuntimeError, "Ошибка файловой операции");
create_exception!(veneer_core, CoreValidationError, PyRuntimeError, "Некорректные входные данные");
create_exception!(veneer_core, CoreModuleUnavailableError, PyRuntimeError, "Модуль недоступен в этой сборке (честная деградация)");
create_exception!(veneer_core, CorePanicError, PyRuntimeError, "Перехваченная паника ядра");

fn to_py(e: CoreError) -> PyErr {
    match e {
        CoreError::Registry { message, .. } => CoreRegistryError::new_err(message),
        CoreError::WinApi { message, .. } => CoreWinApiError::new_err(message),
        CoreError::Io(io) => CoreIoError::new_err(io.to_string()),
        CoreError::Serde(s) => CoreIoError::new_err(s.to_string()),
        CoreError::Compat(m) => CoreCompatError::new_err(m),
        CoreError::ModuleUnavailable(m) => CoreModuleUnavailableError::new_err(m),
        CoreError::Validation(m) => CoreValidationError::new_err(m),
        CoreError::Panic(m) => CorePanicError::new_err(m),
    }
}

/// catch_unwind + маппинг ошибок. Паника → CorePanicError, никогда не unwind
/// через интерпретатор.
fn guard<T, F>(f: F) -> PyResult<T>
where
    F: FnOnce() -> CoreResult<T>,
{
    match catch_unwind(AssertUnwindSafe(f)) {
        Ok(Ok(v)) => Ok(v),
        Ok(Err(e)) => Err(to_py(e)),
        Err(payload) => {
            let msg = payload
                .downcast_ref::<String>()
                .cloned()
                .or_else(|| payload.downcast_ref::<&str>().map(|s| (*s).to_string()))
                .unwrap_or_else(|| "неизвестная паника".into());
            Err(CorePanicError::new_err(msg))
        }
    }
}

fn report_to_py<'a>(py: Python<'a>, r: &applier::ApplyReport) -> PyResult<Bound<'a, pyo3::types::PyDict>> {
    use pyo3::types::PyDict;
    let d = PyDict::new_bound(py);
    d.set_item("snapshot_id", &r.snapshot_id)?;
    d.set_item("steps_done", &r.steps_done)?;
    d.set_item("auto_rolled_back", r.auto_rolled_back)?;
    d.set_item("message", &r.message)?;
    Ok(d)
}

/// «Пинг» ядра — этап 1: Python проверяет, что модуль собран и отвечает.
#[pyfunction]
fn ping(py: Python<'_>) -> PyResult<String> {
    py.allow_threads(|| {
        guard(|| Ok::<String, CoreError>(format!("veneer-core {} жив", env!("CARGO_PKG_VERSION"))))
    })
}

/// Информация о системе (RtlGetVersion + UBR + DPI + режимы темы).
#[pyfunction]
fn get_system_info(py: Python<'_>) -> PyResult<Bound<'_, pyo3::types::PyDict>> {
    use pyo3::types::PyDict;
    let info = py.allow_threads(|| guard(|| compat::get_system_info()))?;
    let d = PyDict::new_bound(py);
    d.set_item("build", info.build)?;
    d.set_item("ubr", info.ubr)?;
    d.set_item("display_version", info.display_version)?;
    d.set_item("is_64bit", info.is_64bit)?;
    d.set_item("dpi_percent", info.dpi_percent)?;
    d.set_item("apps_use_light_theme", info.apps_use_light_theme)?;
    d.set_item("system_uses_light_theme", info.system_uses_light_theme)?;
    d.set_item("is_windows_11", info.is_windows_11)?;
    Ok(d)
}

/// Проверка совместимости карточки: ("allow"|"warn"|"deny", сообщение).
#[pyfunction]
fn check_compatibility(
    py: Python<'_>,
    os_target: &str,
    is_msstyles: bool,
) -> PyResult<(String, String)> {
    py.allow_threads(|| {
        guard(|| {
            let info = compat::get_system_info()?;
            Ok(compat::check_compatibility(&info, os_target, is_msstyles))
        })
        .map(|v| match v {
            compat::CompatVerdict::Allow => ("allow".to_string(), String::new()),
            compat::CompatVerdict::Warn(m) => ("warn".to_string(), m),
            compat::CompatVerdict::Deny(m) => ("deny".to_string(), m),
        })
    })
}

/// Снапшот веток реестра (корни "HKCU"/"HKLM") → id снапшота.
#[pyfunction]
fn create_registry_snapshot(
    py: Python<'_>,
    description: &str,
    category: &str,
    paths: Vec<(String, String)>,
) -> PyResult<String> {
    py.allow_threads(|| {
        guard(|| {
            let mut reg = Vec::new();
            for (root, path) in &paths {
                reg.push((RegRoot::parse(root)?, path.clone()));
            }
            let meta = snapshot::create_snapshot(description, category, &reg, &[])?;
            Ok(meta.id)
        })
    })
}

/// Восстановить снапшот → (восстановлено, [ошибки]).
#[pyfunction]
fn restore_snapshot<'a>(py: Python<'a>, id: &str) -> PyResult<Bound<'a, pyo3::types::PyDict>> {
    use pyo3::types::PyDict;
    let rep = py.allow_threads(|| guard(|| snapshot::restore_snapshot(id)))?;
    let d = PyDict::new_bound(py);
    d.set_item("restored", rep.restored)?;
    d.set_item("failures", &rep.failures)?;
    Ok(d)
}

/// Список снапшотов (новые первыми) → список словарей.
#[pyfunction]
fn list_snapshots(py: Python<'_>) -> PyResult<Vec<Bound<'_, pyo3::types::PyDict>>> {
    use pyo3::types::PyDict;
    let metas = py.allow_threads(|| guard(|| snapshot::list_snapshots()))?;
    let mut out = Vec::new();
    for m in metas {
        let d = PyDict::new_bound(py);
        d.set_item("id", &m.id)?;
        d.set_item("description", &m.description)?;
        d.set_item("category", &m.category)?;
        d.set_item("created_at", &m.created_at)?;
        d.set_item("entries", m.entries.len())?;
        out.push(d);
    }
    Ok(out)
}

/// Курсоры: entries = [(роль, путь к .cur/.ani)].
#[pyfunction]
fn apply_cursor_scheme<'a>(
    py: Python<'a>,
    scheme_name: &str,
    entries: Vec<(String, String)>,
) -> PyResult<Bound<'a, pyo3::types::PyDict>> {
    let files: Vec<(String, PathBuf)> =
        entries.into_iter().map(|(r, p)| (r, PathBuf::from(p))).collect();
    let r = py.allow_threads(|| guard(|| applier::cursors::apply_cursor_scheme(scheme_name, &files)))?;
    report_to_py(py, &r)
}

/// Звуки: entries = [(событие, путь к .wav)].
#[pyfunction]
fn apply_sound_scheme<'a>(
    py: Python<'a>,
    scheme_name: &str,
    entries: Vec<(String, String)>,
) -> PyResult<Bound<'a, pyo3::types::PyDict>> {
    let files: Vec<(String, PathBuf)> =
        entries.into_iter().map(|(r, p)| (r, PathBuf::from(p))).collect();
    let r = py.allow_threads(|| guard(|| applier::sounds::apply_sound_scheme(scheme_name, &files)))?;
    report_to_py(py, &r)
}

/// Обои: путь к изображению + стиль (fill/fit/stretch/tile/center).
#[pyfunction]
fn apply_wallpaper<'a>(py: Python<'a>, path: &str, style: &str) -> PyResult<Bound<'a, pyo3::types::PyDict>> {
    let style = match style {
        "fit" => applier::wallpaper::WallpaperStyle::Fit,
        "stretch" => applier::wallpaper::WallpaperStyle::Stretch,
        "tile" => applier::wallpaper::WallpaperStyle::Tile,
        "center" => applier::wallpaper::WallpaperStyle::Center,
        _ => applier::wallpaper::WallpaperStyle::Fill,
    };
    let r = py.allow_threads(|| {
        guard(|| applier::wallpaper::apply_wallpaper(std::path::Path::new(path), style))
    })?;
    report_to_py(py, &r)
}

/// Акцентный цвет: hex "#RRGGBB" + флаги поверхностей.
#[pyfunction]
fn apply_accent<'a>(
    py: Python<'a>,
    hex_rgb: &str,
    on_taskbar: bool,
    on_titlebars: bool,
) -> PyResult<Bound<'a, pyo3::types::PyDict>> {
    let r = py.allow_threads(|| {
        guard(|| {
            let clean = hex_rgb.trim().trim_start_matches('#');
            if clean.len() != 6 {
                return Err(CoreError::Validation(format!("цвет должен быть #RRGGBB: {hex_rgb}")));
            }
            let part = |s: &str| -> CoreResult<u8> {
                u8::from_str_radix(s, 16).map_err(|_| {
                    CoreError::Validation(format!("цвет должен быть #RRGGBB: {hex_rgb}"))
                })
            };
            let r = part(&clean[0..2])?;
            let g = part(&clean[2..4])?;
            let b = part(&clean[4..6])?;
            applier::accents::apply_accent(r, g, b, on_taskbar, on_titlebars)
        })
    })?;
    report_to_py(py, &r)
}

/// Режим темы приложений (не путать с системной!).
#[pyfunction]
fn set_apps_theme_mode(py: Python<'_>, light: bool) -> PyResult<()> {
    py.allow_threads(|| guard(|| applier::accents::set_apps_theme_mode(light)))
}

/// Режим темы оболочки/системы.
#[pyfunction]
fn set_system_theme_mode(py: Python<'_>, light: bool) -> PyResult<()> {
    py.allow_threads(|| guard(|| applier::accents::set_system_theme_mode(light)))
}

/// Твик панели задач (small_icons/glom_always/transparency/show_seconds).
#[pyfunction]
fn apply_taskbar_tweak<'a>(py: Python<'a>, name: &str, value: u32) -> PyResult<Bound<'a, pyo3::types::PyDict>> {
    let r = py.allow_threads(|| guard(|| applier::taskbar::apply_taskbar_tweak(name, value)))?;
    report_to_py(py, &r)
}

/// Иконка ярлыка (.lnk) нативно.
#[pyfunction]
fn set_lnk_icon<'a>(py: Python<'a>, lnk: &str, icon: &str, index: i32) -> PyResult<Bound<'a, pyo3::types::PyDict>> {
    let r = py.allow_threads(|| {
        guard(|| {
            applier::icons::set_lnk_icon(std::path::Path::new(lnk), std::path::Path::new(icon), index)
        })
    })?;
    report_to_py(py, &r)
}

/// Штатный .theme по секциям.
#[pyfunction]
fn apply_theme_file<'a>(py: Python<'a>, path: &str) -> PyResult<Bound<'a, pyo3::types::PyDict>> {
    let r = py.allow_threads(|| {
        guard(|| applier::themes::NativeThemes.apply_theme_file(std::path::Path::new(path)))
    })?;
    report_to_py(py, &r)
}

/// Применить сторонний `.msstyles` (с включённым хуком темы).
#[pyfunction]
#[pyo3(signature = (path, apply_flags=0, pack_flags=0))]
fn apply_unsigned_msstyles<'a>(
    py: Python<'a>,
    path: &str,
    apply_flags: u32,
    pack_flags: u32,
) -> PyResult<Bound<'a, pyo3::types::PyDict>> {
    let r = py.allow_threads(|| {
        guard(|| {
            crate::theme_hook::apply_msstyles(std::path::Path::new(path), apply_flags, pack_flags)
        })
    })?;
    report_to_py(py, &r)
}

/// Состояние хука темы → словарь для UI.
#[pyfunction]
fn get_theme_hook_status(py: Python<'_>) -> PyResult<Bound<'_, pyo3::types::PyDict>> {
    use pyo3::types::PyDict;
    let st = py.allow_threads(|| guard(crate::theme_hook::hook_status))?;
    let d = PyDict::new_bound(py);
    d.set_item("loaded", st.loaded)?;
    d.set_item("dll_installed", st.dll_installed)?;
    d.set_item("dll_paths", &st.dll_paths)?;
    d.set_item("ifeo_configured", st.ifeo_configured)?;
    d.set_item("verifier_dlls", &st.verifier_dlls)?;
    d.set_item("foreign_verifiers", &st.foreign_verifiers)?;
    d.set_item("proxy_keys_configured", st.proxy_keys_configured)?;
    d.set_item("proxy_keys_total", st.proxy_keys_total)?;
    d.set_item("ready", st.is_ready())?;
    d.set_item("summary", st.summary())?;
    Ok(d)
}

/// Установить хук темы (нужны права администратора; DLL берутся из `source_dir`
/// или ищутся рядом с приложением).
#[pyfunction]
#[pyo3(signature = (source_dir=None, replace_foreign=false))]
fn install_theme_hook<'a>(
    py: Python<'a>,
    source_dir: Option<&str>,
    replace_foreign: bool,
) -> PyResult<Bound<'a, pyo3::types::PyDict>> {
    let r = py.allow_threads(|| {
        guard(|| {
            crate::theme_hook::install_hook(source_dir.map(std::path::Path::new), replace_foreign)
        })
    })?;
    report_to_py(py, &r)
}

/// Снять хук темы по снапшоту установки.
#[pyfunction]
fn uninstall_theme_hook<'a>(
    py: Python<'a>,
    install_snapshot: &str,
) -> PyResult<Bound<'a, pyo3::types::PyDict>> {
    let r = py.allow_threads(|| guard(|| crate::theme_hook::uninstall_hook(install_snapshot)))?;
    report_to_py(py, &r)
}

/// Дописать трейлер подписи в `.msstyles` (id снапшота файла или None).
#[pyfunction]
fn fix_msstyles_signature(py: Python<'_>, path: &str) -> PyResult<Option<String>> {
    py.allow_threads(|| guard(|| crate::theme_hook::ensure_signature(std::path::Path::new(path))))
}

/// Набор иконок .ip: пути внутри набора отсчитываются от каталога самого .ip.
#[pyfunction]
fn apply_icon_pack<'a>(py: Python<'a>, path: &str) -> PyResult<Bound<'a, pyo3::types::PyDict>> {
    let p = PathBuf::from(path);
    let r = py.allow_threads(|| {
        guard(|| {
            // .ip бывают в cp1251 — нерусские пути/ключи ASCII, остальное теряем мягко.
            let raw = std::fs::read(&p)?;
            let text = String::from_utf8_lossy(&raw);
            let entries = applier::icons::parse_icon_pack(&text);
            if entries.is_empty() {
                return Err(CoreError::Validation(
                    "в .ip-наборе не найдено ни одной записи target/icon".into(),
                ));
            }
            let base = p.parent().map(PathBuf::from).unwrap_or_else(|| PathBuf::from("."));
            applier::icons::apply_icon_pack(&base, &entries)
        })
    })?;
    report_to_py(py, &r)
}

/// Экспериментальный режим иконок: бэкап DLL (после двойного подтверждения).
#[pyfunction]
fn experimental_backup_system_dll(py: Python<'_>, dll: &str, double_confirmed: bool) -> PyResult<String> {
    py.allow_threads(|| guard(|| applier::icons::experimental_backup_system_dll(dll, double_confirmed)))
}

/// Экспериментальный режим: точка восстановления.
#[pyfunction]
fn experimental_create_restore_point(py: Python<'_>, description: &str) -> PyResult<()> {
    py.allow_threads(|| guard(|| applier::icons::experimental_create_restore_point(description)))
}

/// Регистрация модуля и исключений.
pub fn register(py: Python<'_>, m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("CoreRegistryError", py.get_type_bound::<CoreRegistryError>())?;
    m.add("CoreWinApiError", py.get_type_bound::<CoreWinApiError>())?;
    m.add("CoreCompatError", py.get_type_bound::<CoreCompatError>())?;
    m.add("CoreIoError", py.get_type_bound::<CoreIoError>())?;
    m.add("CoreValidationError", py.get_type_bound::<CoreValidationError>())?;
    m.add("CoreModuleUnavailableError", py.get_type_bound::<CoreModuleUnavailableError>())?;
    m.add("CorePanicError", py.get_type_bound::<CorePanicError>())?;

    m.add_function(wrap_pyfunction!(ping, m)?)?;
    m.add_function(wrap_pyfunction!(get_system_info, m)?)?;
    m.add_function(wrap_pyfunction!(check_compatibility, m)?)?;
    m.add_function(wrap_pyfunction!(create_registry_snapshot, m)?)?;
    m.add_function(wrap_pyfunction!(restore_snapshot, m)?)?;
    m.add_function(wrap_pyfunction!(list_snapshots, m)?)?;
    m.add_function(wrap_pyfunction!(apply_cursor_scheme, m)?)?;
    m.add_function(wrap_pyfunction!(apply_sound_scheme, m)?)?;
    m.add_function(wrap_pyfunction!(apply_wallpaper, m)?)?;
    m.add_function(wrap_pyfunction!(apply_accent, m)?)?;
    m.add_function(wrap_pyfunction!(set_apps_theme_mode, m)?)?;
    m.add_function(wrap_pyfunction!(set_system_theme_mode, m)?)?;
    m.add_function(wrap_pyfunction!(apply_taskbar_tweak, m)?)?;
    m.add_function(wrap_pyfunction!(set_lnk_icon, m)?)?;
    m.add_function(wrap_pyfunction!(apply_icon_pack, m)?)?;
    m.add_function(wrap_pyfunction!(apply_theme_file, m)?)?;
    m.add_function(wrap_pyfunction!(apply_unsigned_msstyles, m)?)?;
    m.add_function(wrap_pyfunction!(get_theme_hook_status, m)?)?;
    m.add_function(wrap_pyfunction!(install_theme_hook, m)?)?;
    m.add_function(wrap_pyfunction!(uninstall_theme_hook, m)?)?;
    m.add_function(wrap_pyfunction!(fix_msstyles_signature, m)?)?;
    m.add_function(wrap_pyfunction!(experimental_backup_system_dll, m)?)?;
    m.add_function(wrap_pyfunction!(experimental_create_restore_point, m)?)?;
    Ok(())
}
