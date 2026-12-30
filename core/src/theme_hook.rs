//! Хук темы: реальное применение сторонних неподписанных `.msstyles`.
//!
//! Штатная Windows принимает только `.msstyles`, подписанные Microsoft.
//! Открытый способ обойти это — хук проверки подписи внутри `winlogon.exe`
//! (SecureUxTheme v4, LGPL-2.1). Veneer несёт форк этого хука под своими
//! именами (`native/theme-hook`, `native/theme-proxy`):
//!
//! * `VeneerThemeHook.dll` грузится в `winlogon.exe` через IFEO
//!   (`VerifierDlls` + `GlobalFlag = FLG_APPLICATION_VERIFIER`) и снимает
//!   контроль подписи стилей в сессии;
//! * `VeneerThemeProxy.dll` подменяет `ThemeUiProxy.dll` в двух CLSID-ключах
//!   (x64 и `Wow6432Node`), чтобы `IThemeManager2` в проводнике тоже был
//!   «расхоложен»;
//! * сам стиль применяется штатным COM-интерфейсом
//!   `IThemeManager2::AddAndSelectTheme` (путь подтверждён референсом
//!   SecureUxTheme v3) — систему меняет её же код, а не мы руками;
//! * неподписанному файлу дописывается 16-байтный трейлер подписи
//!   `{Magic, SignatureOffset, FileSize}` — без него Windows отказывает ещё
//!   до хука.
//!
//! Правило 2 соблюдается и здесь: установка хука снимает снапшот реестра и
//! файлов ДО первого изменения, любой сбой откатывает всё обратно, а снятие
//! хука — обычный `snapshot::restore_snapshot` того же снапшота.
#![allow(unsafe_code)] // WinAPI: COM IThemeManager2, события, реестр через registry

use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};

use crate::applier::ApplyReport;
use crate::error::{CoreError, CoreResult};
use crate::registry::{self, RegRoot, RegValue};
use crate::snapshot;

/// Имя DLL хука (кладётся в System32 и SysWOW64).
pub const HOOK_DLL: &str = "VeneerThemeHook.dll";
/// Имя DLL-прокси (кладётся в System32 и SysWOW64, подменяет ThemeUiProxy).
pub const PROXY_DLL: &str = "VeneerThemeProxy.dll";

/// Имя события, которым хук сигналит «я загружен в этой сессии».
const LOADED_EVENT: &str = "VeneerThemeHook_Loaded";

/// Ветка IFEO для winlogon.exe — через неё хук попадает в процесс входа.
const IFEO_WINLOGON: &str =
    r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Image File Execution Options\winlogon.exe";

/// FLG_APPLICATION_VERIFIER — без этого бита загрузчик игнорирует `VerifierDlls`.
const FLG_APPLICATION_VERIFIER: u32 = 0x100;

/// Значение `InProcServer32` по умолчанию, которое ставит наш установщик.
/// `System32` в 32-битном процессе сам редиректится в SysWOW64 — так один и
/// тот же текст работает для обеих архитектур (как в апстриме).
const PROXY_SERVER_VALUE: &str = r"%SystemRoot%\system32\VeneerThemeProxy.dll";

/// CLSID `IThemeManager2` (`ThemeManager2`) — он же ключ прокси для x64.
const CLSID_THEME_MANAGER2: &str = "{9324DA94-50EC-4A14-A770-E90CA03E7C8F}";
/// Второй CLSID, который апстрим тоже проксирует (`ImmersiveColorSet`/UxTheme).
const CLSID_THEME_UX: &str = "{c04b329e-5823-4415-9c93-ba44688947b0}";

/// Магия трейлера подписи стиля.
const SIGNATURE_MAGIC: u32 = 0x8469_2426;
/// Смещение подписи, которое ожидает Windows (всегда 128).
const SIGNATURE_OFFSET: u32 = 128;
/// Длина трейлера в байтах.
const SIGNATURE_LEN: usize = 16;

// ---------------------------------------------------------------------------
// Состояние хука
// ---------------------------------------------------------------------------

/// Состояние хука темы — то, что UI показывает перед применением стиля.
#[derive(Debug, Clone, Default, Serialize, Deserialize, PartialEq)]
pub struct HookStatus {
    /// Хук загружен в текущую сессию: стиль применится сразу, без перезагрузки.
    pub loaded: bool,
    /// Все требуемые DLL на месте.
    pub dll_installed: bool,
    /// Пути установленных DLL (для журнала и диагностики).
    pub dll_paths: Vec<String>,
    /// `VerifierDlls` в IFEO winlogon содержит наш хук.
    pub ifeo_configured: bool,
    /// Текущая строка `VerifierDlls` как есть.
    pub verifier_dlls: Option<String>,
    /// Чужие DLL в `VerifierDlls` (возможно, другой хук темы).
    pub foreign_verifiers: Vec<String>,
    /// Сколько CLSID-ключей указывают на наш прокси.
    pub proxy_keys_configured: u8,
    /// Сколько CLSID-ключей нужно этой системе (2 или 4).
    pub proxy_keys_total: u8,
}

impl HookStatus {
    /// Готовность применять стили в один клик.
    pub fn is_ready(&self) -> bool {
        self.loaded && self.ifeo_configured
    }

    /// Короткое человекочитаемое резюме для UI и журнала.
    pub fn summary(&self) -> String {
        if self.is_ready() {
            "хук темы активен".to_string()
        } else if self.dll_installed && self.ifeo_configured {
            "хук темы установлен, но ещё не загружен: нужна перезагрузка".to_string()
        } else if !self.dll_installed {
            "хук темы не установлен".to_string()
        } else {
            "хук темы установлен не полностью: переустановите".to_string()
        }
    }
}

// ---------------------------------------------------------------------------
// Разбор `VerifierDlls` (чистые функции)
// ---------------------------------------------------------------------------

/// Разобрать строку `VerifierDlls`: имена DLL через пробел или табуляцию.
/// Пустые куски отбрасываются (двойные пробелы, хвостовые разделители).
pub fn parse_verifier_dlls(value: &str) -> Vec<&str> {
    value.split([' ', '\t', '\r', '\n']).filter(|s| !s.is_empty()).collect()
}

/// Есть ли `dll` в строке `VerifierDlls` (регистронезависимо).
pub fn verifier_dlls_contains(value: &str, dll: &str) -> bool {
    parse_verifier_dlls(value).iter().any(|v| v.eq_ignore_ascii_case(dll))
}

/// Добавить `dll` к строке `VerifierDlls`, сохранив чужие записи и порядок.
/// Если `dll` уже есть — строка возвращается без изменений.
pub fn merge_verifier_dlls(value: &str, dll: &str) -> String {
    if verifier_dlls_contains(value, dll) {
        return value.trim().to_string();
    }
    let trimmed = value.trim();
    if trimmed.is_empty() {
        dll.to_string()
    } else {
        format!("{trimmed} {dll}")
    }
}

/// Указывает ли значение `InProcServer32` на наш прокси (в любой форме:
/// `%SystemRoot%\system32\VeneerThemeProxy.dll` или развёрнутый путь).
pub fn is_our_proxy(value: &str) -> bool {
    value
        .trim()
        .rsplit(['\\', '/'])
        .next()
        .is_some_and(|name| name.eq_ignore_ascii_case(PROXY_DLL))
}

// ---------------------------------------------------------------------------
// Трейлер подписи `.msstyles` (чистые функции)
// ---------------------------------------------------------------------------

/// Есть ли у стиля валидный трейлер подписи: магия совпала и размер файла в
/// трейлере равен реальному (иначе Windows считает подпись битой).
pub fn signature_present(data: &[u8]) -> bool {
    if data.len() < SIGNATURE_LEN {
        return false;
    }
    let t = &data[data.len() - SIGNATURE_LEN..];
    let magic = u32::from_le_bytes([t[0], t[1], t[2], t[3]]);
    let offset = u32::from_le_bytes([t[4], t[5], t[6], t[7]]);
    let size = u64::from_le_bytes([t[8], t[9], t[10], t[11], t[12], t[13], t[14], t[15]]);
    magic == SIGNATURE_MAGIC && offset == SIGNATURE_OFFSET && size == data.len() as u64
}

/// Дописать трейлер подписи в конец стиля (16 байт, little-endian).
pub fn append_signature_header(data: &mut Vec<u8>) {
    let new_size = (data.len() + SIGNATURE_LEN) as u64;
    data.extend_from_slice(&SIGNATURE_MAGIC.to_le_bytes());
    data.extend_from_slice(&SIGNATURE_OFFSET.to_le_bytes());
    data.extend_from_slice(&new_size.to_le_bytes());
}

/// Настоящий ли это PE-образ (`MZ` + `PE\0\0` по `e_lfanew`) — грубая, но
/// достаточная проверка, что нам дали не текст и не архив.
pub fn is_pe_image(data: &[u8]) -> bool {
    if data.len() < 0x40 || &data[0..2] != b"MZ" {
        return false;
    }
    let lfanew = u32::from_le_bytes([data[0x3C], data[0x3D], data[0x3E], data[0x3F]]) as usize;
    lfanew + 4 <= data.len() && &data[lfanew..lfanew + 4] == b"PE\0\0"
}

/// Результат проверки файла стиля до применения.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub struct MsStylesCheck {
    /// Файл похож на PE-образ (обязательное условие применения).
    pub is_pe: bool,
    /// Трейлер подписи уже на месте.
    pub has_signature: bool,
    /// Размер файла в байтах.
    pub size: usize,
}

/// Проверить содержимое стиля целиком (чистая функция — тестируется везде).
pub fn inspect_msstyles(data: &[u8]) -> MsStylesCheck {
    MsStylesCheck {
        is_pe: is_pe_image(data),
        has_signature: signature_present(data),
        size: data.len(),
    }
}

// ---------------------------------------------------------------------------
// Пути установки
// ---------------------------------------------------------------------------

/// 64-битная ли ОС (по окружению — не путать с битностью процесса).
fn os_is_64bit() -> bool {
    std::env::var("PROCESSOR_ARCHITEW6432").is_ok_and(|v| !v.is_empty())
        || std::env::var("PROCESSOR_ARCHITECTURE").is_ok_and(|v| v.ends_with("64"))
}

/// 64-битный ли текущий процесс.
fn process_is_64bit() -> bool {
    std::env::var("PROCESSOR_ARCHITECTURE").is_ok_and(|v| v.ends_with("64"))
}

fn sysroot() -> CoreResult<PathBuf> {
    let v = std::env::var("SystemRoot")
        .map_err(|_| CoreError::Validation("SystemRoot не определена".into()))?;
    Ok(PathBuf::from(v))
}

/// Каталог для записи DLL нужной архитектуры. Из 32-битного процесса на
/// 64-битной ОС `System32` редиректится в SysWOW64, поэтому для x64 пишем
/// через `Sysnative`.
fn target_dir(x64_target: bool) -> CoreResult<PathBuf> {
    let root = sysroot()?;
    Ok(if x64_target {
        if process_is_64bit() {
            root.join("System32")
        } else {
            root.join("Sysnative")
        }
    } else if os_is_64bit() {
        root.join("SysWOW64")
    } else {
        root.join("System32")
    })
}

/// Все CLSID-ключи, которые нужно направить на наш прокси.
fn proxy_key_paths(os64: bool) -> Vec<String> {
    let mut out = Vec::new();
    for clsid in [CLSID_THEME_MANAGER2, CLSID_THEME_UX] {
        out.push(format!(r"SOFTWARE\Classes\CLSID\{clsid}\InProcServer32"));
        if os64 {
            out.push(format!(r"SOFTWARE\Classes\Wow6432Node\CLSID\{clsid}\InProcServer32"));
        }
    }
    out
}

/// Ключи CLSID целиком (для снапшота — вместе с DefaultIcon и ThreadingModel).
fn proxy_clsid_keys(os64: bool) -> Vec<String> {
    let mut out = Vec::new();
    for clsid in [CLSID_THEME_MANAGER2, CLSID_THEME_UX] {
        out.push(format!(r"SOFTWARE\Classes\CLSID\{clsid}"));
        if os64 {
            out.push(format!(r"SOFTWARE\Classes\Wow6432Node\CLSID\{clsid}"));
        }
    }
    out
}

// ---------------------------------------------------------------------------
// Поиск собранных DLL
// ---------------------------------------------------------------------------

/// Набор найденных DLL по архитектурам.
struct DllSet {
    hook_x64: Option<PathBuf>,
    hook_x86: Option<PathBuf>,
    proxy_x64: Option<PathBuf>,
    proxy_x86: Option<PathBuf>,
}

fn find_dll(base: &Path, layouts: &[&[&str]], name: &str) -> Option<PathBuf> {
    for layout in layouts {
        let mut p = base.to_path_buf();
        for seg in *layout {
            p = p.join(seg);
        }
        let p = p.join(name);
        if p.is_file() {
            return Some(p);
        }
    }
    None
}

const HOOK_X64_LAYOUT: &[&[&str]] = &[&["x64"], &["native", "build", "x64"], &["build", "x64"]];
const HOOK_X86_LAYOUT: &[&[&str]] = &[&["x86"], &["native", "build", "x86"], &["build", "x86"]];
const PROXY_X64_LAYOUT: &[&[&str]] =
    &[&["proxy-x64"], &["native", "build", "proxy-x64"], &["build", "proxy-x64"]];
const PROXY_X86_LAYOUT: &[&[&str]] =
    &[&["proxy-x86"], &["native", "build", "proxy-x86"], &["build", "proxy-x86"]];

/// Каталоги для поиска DLL относительно исполняемого файла: сам exe, вверх по
/// дереву (дев-запуск: `src/main.py` → корень репозитория → `native\build`), и
/// `_internal` рядом с exe — туда PyInstaller 6 кладёт `datas` собранного
/// дистрибутива.
fn dll_bases_from_exe(exe: &Path) -> Vec<PathBuf> {
    let mut bases = Vec::new();
    let Some(dir) = exe.parent() else { return bases };
    let mut cur = Some(dir.to_path_buf());
    for _ in 0..4 {
        match cur {
            Some(p) => {
                bases.push(p.clone());
                cur = p.parent().map(Path::to_path_buf);
            }
            None => break,
        }
    }
    bases.push(dir.join("_internal"));
    bases
}

/// Найти собранные DLL: в указанном каталоге или рядом с исполняемым файлом.
fn locate_dlls(source_dir: Option<&Path>) -> CoreResult<DllSet> {
    let mut bases: Vec<PathBuf> = Vec::new();
    if let Some(d) = source_dir {
        bases.push(d.to_path_buf());
    } else if let Ok(exe) = std::env::current_exe() {
        bases.extend(dll_bases_from_exe(&exe));
    }

    let mut set = DllSet { hook_x64: None, hook_x86: None, proxy_x64: None, proxy_x86: None };
    for base in &bases {
        set.hook_x64 = set.hook_x64.or_else(|| find_dll(base, HOOK_X64_LAYOUT, HOOK_DLL));
        set.hook_x86 = set.hook_x86.or_else(|| find_dll(base, HOOK_X86_LAYOUT, HOOK_DLL));
        set.proxy_x64 = set.proxy_x64.or_else(|| find_dll(base, PROXY_X64_LAYOUT, PROXY_DLL));
        set.proxy_x86 = set.proxy_x86.or_else(|| find_dll(base, PROXY_X86_LAYOUT, PROXY_DLL));
    }

    if set.hook_x64.is_none() && set.hook_x86.is_none() {
        return Err(CoreError::Validation(format!(
            "не найдены собранные DLL хука ({HOOK_DLL}): укажите каталог сборки \
             (native\\build) или соберите native/theme-hook"
        )));
    }
    Ok(set)
}

/// Список (источник → назначение) для установки с учётом архитектуры ОС.
fn plan_copies(dlls: &DllSet) -> CoreResult<Vec<(PathBuf, PathBuf)>> {
    let os64 = os_is_64bit();
    let mut out = Vec::new();
    let mut missing: Vec<&str> = Vec::new();

    if os64 {
        // На 64-битной ОС нужны оба комплекта: иначе 32-битные приложения
        // останутся без хука, а прокси в Wow6432Node будет указывать в пустоту.
        match (&dlls.hook_x64, &dlls.proxy_x64) {
            (Some(h), Some(p)) => {
                let dir = target_dir(true)?;
                out.push((p.clone(), dir.join(PROXY_DLL)));
                out.push((h.clone(), dir.join(HOOK_DLL)));
            }
            (None, _) => missing.push("x64-хук"),
            (_, None) => missing.push("x64-прокси"),
        }
        match (&dlls.hook_x86, &dlls.proxy_x86) {
            (Some(h), Some(p)) => {
                let dir = target_dir(false)?;
                out.push((p.clone(), dir.join(PROXY_DLL)));
                out.push((h.clone(), dir.join(HOOK_DLL)));
            }
            (None, _) => missing.push("x86-хук"),
            (_, None) => missing.push("x86-прокси"),
        }
    } else {
        match (&dlls.hook_x86, &dlls.proxy_x86) {
            (Some(h), Some(p)) => {
                let dir = target_dir(false)?;
                out.push((p.clone(), dir.join(PROXY_DLL)));
                out.push((h.clone(), dir.join(HOOK_DLL)));
            }
            (None, _) => missing.push("x86-хук"),
            (_, None) => missing.push("x86-прокси"),
        }
    }

    if !missing.is_empty() {
        return Err(CoreError::Validation(format!(
            "не хватает собранных DLL: {} (ожидались {HOOK_DLL} и {PROXY_DLL} для каждой архитектуры)",
            missing.join(", ")
        )));
    }
    Ok(out)
}

// ---------------------------------------------------------------------------
// Чтение статуса, установка и снятие хука (только Windows)
// ---------------------------------------------------------------------------

#[cfg(not(windows))]
fn unavail() -> CoreError {
    CoreError::ModuleUnavailable("хук темы Windows доступен только в Windows".into())
}

#[cfg(windows)]
mod win {
    use super::*;
    use windows::core::PCWSTR;
    use windows::Win32::Foundation::{CloseHandle, ERROR_ACCESS_DENIED, ERROR_FILE_NOT_FOUND};
    use windows::Win32::System::Threading::{OpenEventW, SYNCHRONIZATION_SYNCHRONIZE};

    fn wide(s: &str) -> Vec<u16> {
        s.encode_utf16().chain(std::iter::once(0)).collect()
    }

    /// Загружен ли хук в текущую сессию: winlogon создаёт событие при загрузке.
    /// `ERROR_ACCESS_DENIED` означает, что объект существует, но создан SYSTEM
    /// (то есть хук загружен) — проверено по референсу SecureUxTheme v3.
    fn loaded_in_session() -> bool {
        let name = wide(LOADED_EVENT);
        // SAFETY: имя нуль-терминировано и живёт до вызова; хэндл закрываем сами.
        match unsafe { OpenEventW(SYNCHRONIZATION_SYNCHRONIZE, false, PCWSTR(name.as_ptr())) } {
            Ok(h) => {
                // SAFETY: хэндл получен из OpenEventW и ещё не закрыт.
                let _ = unsafe { CloseHandle(h) };
                true
            }
            Err(e) => {
                let code = e.code().0 as u32;
                code == ERROR_ACCESS_DENIED.0 || code != ERROR_FILE_NOT_FOUND.0
            }
        }
    }

    fn value_as_string(v: &Option<RegValue>) -> Option<String> {
        match v {
            Some(RegValue::Sz(s)) | Some(RegValue::ExpandSz(s)) => Some(s.clone()),
            _ => None,
        }
    }

    pub fn status() -> CoreResult<HookStatus> {
        let os64 = os_is_64bit();
        let mut st = HookStatus { proxy_keys_total: proxy_key_paths(os64).len() as u8, ..Default::default() };

        // 1) Файлы DLL.
        let mut required: Vec<PathBuf> = Vec::new();
        if os64 {
            let x64 = target_dir(true)?;
            required.push(x64.join(HOOK_DLL));
            required.push(x64.join(PROXY_DLL));
            let x86 = target_dir(false)?;
            required.push(x86.join(HOOK_DLL));
            required.push(x86.join(PROXY_DLL));
        } else {
            let dir = target_dir(false)?;
            required.push(dir.join(HOOK_DLL));
            required.push(dir.join(PROXY_DLL));
        }
        st.dll_installed = required.iter().all(|p| p.is_file());
        st.dll_paths = required.iter().map(|p| p.display().to_string()).collect();

        // 2) IFEO winlogon.
        let verifier = value_as_string(&registry::read_value(RegRoot::Hklm, IFEO_WINLOGON, "VerifierDlls")?);
        let global_flag = match registry::read_value(RegRoot::Hklm, IFEO_WINLOGON, "GlobalFlag")? {
            Some(RegValue::Dword(d)) => d,
            _ => 0,
        };
        if let Some(v) = &verifier {
            st.foreign_verifiers = parse_verifier_dlls(v)
                .into_iter()
                .filter(|d| !d.eq_ignore_ascii_case(HOOK_DLL))
                .map(str::to_string)
                .collect();
        }
        st.ifeo_configured = verifier
            .as_deref()
            .is_some_and(|v| verifier_dlls_contains(v, HOOK_DLL))
            && global_flag & FLG_APPLICATION_VERIFIER != 0;
        st.verifier_dlls = verifier;

        // 3) Прокси-ключи.
        for path in proxy_key_paths(os64) {
            let v = value_as_string(&registry::read_value(RegRoot::Hklm, &path, "")?);
            if v.as_deref().is_some_and(is_our_proxy) {
                st.proxy_keys_configured += 1;
            }
        }

        // 4) Загруженность в сессии.
        st.loaded = loaded_in_session();
        Ok(st)
    }

    pub fn install(source_dir: Option<&Path>, replace_foreign: bool) -> CoreResult<ApplyReport> {
        let dlls = locate_dlls(source_dir)?;
        let copies = plan_copies(&dlls)?;
        let os64 = os_is_64bit();

        // Снапшот ДО первого изменения: IFEO целиком, CLSID-ветки целиком, файлы.
        let mut reg_paths: Vec<(RegRoot, String)> =
            vec![(RegRoot::Hklm, IFEO_WINLOGON.to_string())];
        for k in proxy_clsid_keys(os64) {
            reg_paths.push((RegRoot::Hklm, k));
        }
        let files: Vec<PathBuf> = copies.iter().map(|(_, d)| d.clone()).collect();
        let snap = snapshot::create_snapshot_lenient("установка хука темы", "themes", &reg_paths, &files)?;
        let snap_id = snap.id.clone();

        let mut steps: Vec<String> = Vec::new();
        let res = (|| -> CoreResult<()> {
            // 1) DLL.
            for (src, dest) in &copies {
                if let Some(parent) = dest.parent() {
                    std::fs::create_dir_all(parent)?;
                }
                std::fs::copy(src, dest).map_err(|e| CoreError::WinApi {
                    code: 5,
                    message: format!(
                        "не удалось скопировать {} → {}: {e} (нужны права администратора)",
                        src.display(),
                        dest.display()
                    ),
                })?;
                steps.push(format!("DLL → {}", dest.display()));
            }

            // 2) IFEO: VerifierDlls и GlobalFlag.
            let existing =
                value_as_string(&registry::read_value(RegRoot::Hklm, IFEO_WINLOGON, "VerifierDlls")?);
            let existing = existing.unwrap_or_default();
            let wanted = if replace_foreign {
                HOOK_DLL.to_string()
            } else {
                merge_verifier_dlls(&existing, HOOK_DLL)
            };
            if wanted != existing {
                registry::set_value(RegRoot::Hklm, IFEO_WINLOGON, "VerifierDlls", &RegValue::Sz(wanted))?;
                steps.push(format!("IFEO VerifierDlls = {existing:?} → {HOOK_DLL}"));
            } else {
                steps.push(format!("IFEO VerifierDlls уже содержит {HOOK_DLL}"));
            }

            let flags = match registry::read_value(RegRoot::Hklm, IFEO_WINLOGON, "GlobalFlag")? {
                Some(RegValue::Dword(d)) => d,
                _ => 0,
            };
            if flags & FLG_APPLICATION_VERIFIER == 0 {
                registry::set_value(
                    RegRoot::Hklm,
                    IFEO_WINLOGON,
                    "GlobalFlag",
                    &RegValue::Dword(flags | FLG_APPLICATION_VERIFIER),
                )?;
                steps.push(format!("IFEO GlobalFlag = 0x{:X} (добавлен FLG_APPLICATION_VERIFIER)", flags | FLG_APPLICATION_VERIFIER));
            } else {
                steps.push(format!("IFEO GlobalFlag уже 0x{flags:X}"));
            }

            // 3) Прокси-ключи.
            let mut keys = 0usize;
            for path in proxy_key_paths(os64) {
                registry::set_value(RegRoot::Hklm, &path, "", &RegValue::ExpandSz(PROXY_SERVER_VALUE.to_string()))?;
                keys += 1;
            }
            steps.push(format!("прокси-ключей переключено на {PROXY_DLL}: {keys}"));

            Ok(())
        })();

        match res {
            Ok(()) => {
                let loaded = loaded_in_session();
                Ok(ApplyReport {
                    snapshot_id: snap_id,
                    steps_done: steps,
                    auto_rolled_back: false,
                    message: if loaded {
                        format!("Хук темы установлен и уже активен. Стили применяются в один клик.")
                    } else {
                        "Хук темы установлен. Перезагрузите систему: winlogon загрузит его при \
                         старте, после чего стили применяются в один клик."
                            .to_string()
                    },
                })
            }
            Err(e) => {
                let _ = snapshot::restore_snapshot(&snap_id);
                Err(CoreError::Validation(format!("{e} (изменения отменены снапшотом {snap_id})")))
            }
        }
    }

    /// Снять хук: восстановить снапшот установки (реестр) и удалить DLL.
    /// Файлы, занятые winlogon, освободятся после перезагрузки — это честно
    /// сообщается, а не замалчивается.
    pub fn uninstall(install_snapshot: &str) -> CoreResult<ApplyReport> {
        let rep = snapshot::restore_snapshot(install_snapshot)?;
        let mut steps = vec![format!("восстановлено элементов: {}", rep.restored)];
        let mut registry_failures: Vec<String> = Vec::new();
        let mut file_failures: Vec<String> = Vec::new();
        for (what, why) in &rep.failures {
            if Path::new(what).is_absolute() {
                file_failures.push(format!("{what}: {why}"));
            } else {
                registry_failures.push(format!("{what}: {why}"));
            }
        }
        if !registry_failures.is_empty() {
            return Err(CoreError::Validation(format!(
                "откат хука неполный, не восстановлены ветки реестра: {}",
                registry_failures.join("; ")
            )));
        }
        let mut message = "Хук темы снят.".to_string();
        if !file_failures.is_empty() {
            steps.push(format!("файлы DLL заняты до перезагрузки: {}", file_failures.len()));
            message = format!(
                "Хук темы снят. Файлы DLL освободятся после перезагрузки: {}",
                file_failures.join("; ")
            );
        }
        Ok(ApplyReport {
            snapshot_id: install_snapshot.to_string(),
            steps_done: steps,
            auto_rolled_back: false,
            message,
        })
    }
}

#[cfg(not(windows))]
mod win {
    use super::*;

    pub fn status() -> CoreResult<HookStatus> {
        Err(unavail())
    }
    pub fn install(_: Option<&Path>, _: bool) -> CoreResult<ApplyReport> {
        Err(unavail())
    }
    pub fn uninstall(_: &str) -> CoreResult<ApplyReport> {
        Err(unavail())
    }
}

/// Состояние хука темы (файлы, IFEO, прокси-ключи, загруженность в сессии).
pub fn hook_status() -> CoreResult<HookStatus> {
    win::status()
}

/// Установить хук: скопировать DLL, настроить IFEO winlogon и прокси-ключи.
/// `replace_foreign = true` заменяет чужой `VerifierDlls` (например, апстрим
/// SecureUxTheme) нашим — в системе должен остаться ровно один хук темы.
pub fn install_hook(source_dir: Option<&Path>, replace_foreign: bool) -> CoreResult<ApplyReport> {
    win::install(source_dir, replace_foreign)
}

/// Снять хук по снапшоту, снятому при установке (`ApplyReport::snapshot_id`).
pub fn uninstall_hook(install_snapshot: &str) -> CoreResult<ApplyReport> {
    win::uninstall(install_snapshot)
}

// ---------------------------------------------------------------------------
// Применение стиля
// ---------------------------------------------------------------------------

/// Проверка расширения: применяем только `.msstyles` (а не случайный exe).
fn has_msstyles_extension(path: &Path) -> bool {
    path.extension()
        .and_then(|e| e.to_str())
        .is_some_and(|e| e.eq_ignore_ascii_case("msstyles"))
}

#[cfg(windows)]
fn apply_via_com(path: &Path, apply_flags: u32, pack_flags: u32) -> CoreResult<()> {
    use std::os::windows::ffi::OsStrExt;

    use windows::core::{GUID, IUnknown, Interface};
    use windows::Win32::System::Com::{
        CoCreateInstance, CoInitializeEx, CoUninitialize, CLSCTX_ALL, COINIT_APARTMENTTHREADED,
    };

    // CLSID_ThemeManager2 = {9324DA94-50EC-4A14-A770-E90CA03E7C8F}
    const CLSID: GUID = GUID::from_u128(0x9324_da94_50ec_4a14_a770_e90c_a03e_7c8f);

    // Слоты vtable IThemeManager2 (подтверждено референсом SecureUxTheme v3):
    // 3 = Init(UINT flags), 20 = AddAndSelectTheme(HWND, LPCWSTR, ULONG, ULONG).
    type InitFn = unsafe extern "system" fn(*mut std::ffi::c_void, u32) -> i32;
    type AddAndSelectFn =
        unsafe extern "system" fn(*mut std::ffi::c_void, isize, *const u16, u32, u32) -> i32;

    fn hr_err(hr: i32, ctx: &str) -> CoreError {
        CoreError::WinApi {
            code: i64::from(hr),
            message: format!("{ctx}: HRESULT 0x{:08X}", hr as u32),
        }
    }

    let wide: Vec<u16> = path.as_os_str().encode_wide().chain(std::iter::once(0)).collect();

    // SAFETY: вызов в выделенном STA-потоке; парный CoUninitialize — ниже,
    // при любом исходе. Указатель на vtable принадлежит COM-объекту,
    // который живёт (`mgr`) до конца замыкания.
    unsafe {
        let hr = CoInitializeEx(None, COINIT_APARTMENTTHREADED);
        if hr.is_err() {
            return Err(hr_err(hr.0, "CoInitializeEx(STA)"));
        }
        let result = (|| -> CoreResult<()> {
            let mgr: IUnknown = CoCreateInstance(&CLSID, None, CLSCTX_ALL)
                .map_err(|e| crate::error::from_win(e, "CoCreateInstance(ThemeManager2)"))?;
            let raw = mgr.as_raw();
            let vtbl = *(raw as *const *const usize);

            let init: InitFn = std::mem::transmute(*vtbl.add(3));
            let hr = init(raw, 0); // ThemeInitNoFlags
            if hr < 0 {
                return Err(hr_err(hr, "IThemeManager2::Init"));
            }

            let add: AddAndSelectFn = std::mem::transmute(*vtbl.add(20));
            let hr = add(raw, 0, wide.as_ptr(), apply_flags, pack_flags);
            if hr < 0 {
                return Err(hr_err(hr, "IThemeManager2::AddAndSelectTheme"));
            }
            Ok(())
        })();
        CoUninitialize();
        result
    }
}

#[cfg(windows)]
fn apply_via_com_sta(path: PathBuf, apply_flags: u32, pack_flags: u32) -> CoreResult<()> {
    // Отдельный поток с COM в STA: вызывающий поток (Python/Qt) может быть в
    // любом режиме, и RPC_E_CHANGED_MODE нам не нужен ни в каком виде.
    let handle = std::thread::spawn(move || apply_via_com(&path, apply_flags, pack_flags));
    handle
        .join()
        .map_err(|_| CoreError::Panic("поток COM IThemeManager2 упал".into()))?
}

#[cfg(not(windows))]
fn apply_via_com_sta(_: PathBuf, _: u32, _: u32) -> CoreResult<()> {
    Err(unavail())
}

/// Применить сторонний `.msstyles`: проверить файл, при необходимости дописать
/// трейлер подписи, убедиться что хук загружен и применить стиль штатным
/// `IThemeManager2::AddAndSelectTheme`.
///
/// `apply_flags` / `pack_flags` — битовые флаги `ThemeApplyFlags` /
/// `ThemePackFlags` Windows (0 = применить всё: обои, курсоры, цвета, звуки).
pub fn apply_msstyles(
    path: &Path,
    apply_flags: u32,
    pack_flags: u32,
) -> CoreResult<ApplyReport> {
    apply_msstyles_target(path, apply_flags, pack_flags, crate::applier::Target::Live)
}

/// Применить `.msstyles` в выбранном режиме.
///
/// Песочница правит копию стиля в рабочей папке и не переключает тему системы;
/// dry-run только проверяет файл и состояние хука, ничего не записывая.
pub fn apply_msstyles_target(
    path: &Path,
    apply_flags: u32,
    pack_flags: u32,
    target: crate::applier::Target,
) -> CoreResult<ApplyReport> {
    if !path.is_file() {
        return Err(CoreError::Validation(format!("файл стиля не найден: {}", path.display())));
    }
    if !has_msstyles_extension(path) {
        return Err(CoreError::Validation(format!(
            "ожидался файл .msstyles: {}",
            path.display()
        )));
    }
    let data = std::fs::read(path)?;
    let check = inspect_msstyles(&data);
    if !check.is_pe {
        return Err(CoreError::Validation(format!(
            "файл не похож на .msstyles (нет PE-заголовка): {} ({} байт)",
            path.display(),
            check.size
        )));
    }

    // Проверяем хук ДО любых изменений: если он не загружен, писать трейлер
    // бессмысленно — Windows всё равно откажет.
    let status = hook_status()?;

    if target == crate::applier::Target::DryRun {
        let theme_key = crate::applier::scope::reg_path(
            target,
            r"Software\Microsoft\Windows\CurrentVersion\Themes",
        );
        let mut steps = vec![
            format!("файл стиля корректен: {} байт, PE-заголовок на месте", check.size),
            if check.has_signature {
                "трейлер подписи уже на месте".to_string()
            } else {
                format!("план: дописать трейлер подписи (+{SIGNATURE_LEN} байт)")
            },
            format!("план: HKCU\\{theme_key} ← выбранная тема"),
            format!("план: IThemeManager2::AddAndSelectTheme({})", path.display()),
        ];
        if !status.loaded {
            // Хук не активен: план обязан предупредить, что применение будет
            // отклонено, а не рисовать ложный успех.
            steps.push(format!("блокер: хук темы не активен ({})", status.summary()));
        }
        return Ok(ApplyReport {
            snapshot_id: String::new(),
            steps_done: steps,
            auto_rolled_back: false,
            message: "План стиля построен; система не изменялась.".into(),
        });
    }

    // Проверяем хук ДО любых изменений: если он не загружен, писать трейлер
    // бессмысленно — Windows всё равно откажет. В песочнице стиль только
    // готовится на копии, поэтому отсутствие хука там не блокер.
    if !status.loaded && target == crate::applier::Target::Live {
        return Err(CoreError::ModuleUnavailable(format!(
            "хук темы не активен ({}): установите хук и перезагрузите систему — \
             без него Windows не примет неподписанный стиль",
            status.summary()
        )));
    }

    // В песочнице работаем с копией: трейлер не должен пачкать файл пакета.
    let sandboxed = if target == crate::applier::Target::Sandbox {
        let dir = crate::applier::scope::work_dir(target, "themes")?;
        std::fs::create_dir_all(&dir)?;
        let name = path.file_name().ok_or_else(|| {
            CoreError::Validation(format!("некорректный путь стиля: {}", path.display()))
        })?;
        let dest = dir.join(name);
        std::fs::copy(path, &dest)?;
        Some(dest)
    } else {
        None
    };
    let working: &Path = sandboxed.as_deref().unwrap_or(path);
    let working_data = if sandboxed.is_some() { std::fs::read(working)? } else { data };

    let snap = snapshot::create_snapshot_lenient(
        &format!("стиль: {}", working.display()),
        "themes",
        &[
            (
                RegRoot::Hkcu,
                crate::applier::scope::reg_path(
                    target,
                    r"Software\Microsoft\Windows\CurrentVersion\Themes",
                ),
            ),
            (
                RegRoot::Hkcu,
                crate::applier::scope::reg_path(target, r"Control Panel\Colors"),
            ),
        ],
        &[working.to_path_buf()],
    )?;
    let snap_id = snap.id.clone();

    let res = (|| -> CoreResult<Vec<String>> {
        let mut steps = Vec::new();
        if check.has_signature {
            steps.push("трейлер подписи уже на месте".to_string());
        } else {
            let mut patched = working_data;
            append_signature_header(&mut patched);
            std::fs::write(working, &patched)?;
            steps.push(format!("дописан трейлер подписи (+{SIGNATURE_LEN} байт)"));
        }
        if status.proxy_keys_configured < status.proxy_keys_total {
            steps.push(format!(
                "внимание: на наш прокси указывают {} из {} CLSID-ключей — \
                 часть системных элементов может остаться без хука",
                status.proxy_keys_configured, status.proxy_keys_total
            ));
        }
        if target == crate::applier::Target::Live {
            apply_via_com_sta(working.to_path_buf(), apply_flags, pack_flags)?;
            steps.push(format!("IThemeManager2::AddAndSelectTheme({})", working.display()));
        } else {
            steps.push(format!(
                "песочница: стиль подготовлен в {}, тема системы не переключена",
                working.display()
            ));
            if !status.loaded {
                steps.push(format!(
                    "внимание: для живого применения нужен активный хук ({})",
                    status.summary()
                ));
            }
        }
        Ok(steps)
    })();

    match res {
        Ok(steps) => Ok(ApplyReport {
            snapshot_id: snap_id,
            steps_done: steps,
            auto_rolled_back: false,
            message: if target == crate::applier::Target::Live {
                "Стиль применён.".to_string()
            } else {
                "Стиль подготовлен в песочнице (тема системы не изменена).".to_string()
            },
        }),
        Err(e) => {
            let _ = snapshot::restore_snapshot(&snap_id);
            Err(CoreError::Validation(format!("{e} (изменения отменены снапшотом {snap_id})")))
        }
    }
}

// ---------------------------------------------------------------------------
// Тесты (чистые функции — гоняются на любой ОС)
// ---------------------------------------------------------------------------

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_verifier_dlls_with_mixed_separators() {
        assert_eq!(parse_verifier_dlls("a.dll\tb.dll  c.dll "), vec!["a.dll", "b.dll", "c.dll"]);
        assert!(parse_verifier_dlls("").is_empty());
    }

    #[test]
    fn detects_dll_case_insensitively() {
        assert!(verifier_dlls_contains("SecureUxTheme4.dll VeneerThemeHook.dll", HOOK_DLL));
        assert!(verifier_dlls_contains("veneerThemeHOOK.dll", HOOK_DLL));
        assert!(!verifier_dlls_contains("SecureUxTheme4.dll", HOOK_DLL));
        // Похожее, но другое имя — не наш хук.
        assert!(!verifier_dlls_contains("VeneerThemeHookOld.dll", HOOK_DLL));
    }

    #[test]
    fn merge_keeps_foreign_and_does_not_duplicate() {
        assert_eq!(
            merge_verifier_dlls("SecureUxTheme4.dll", HOOK_DLL),
            "SecureUxTheme4.dll VeneerThemeHook.dll"
        );
        assert_eq!(
            merge_verifier_dlls("SecureUxTheme4.dll VeneerThemeHook.dll", HOOK_DLL),
            "SecureUxTheme4.dll VeneerThemeHook.dll"
        );
        assert_eq!(merge_verifier_dlls("  ", HOOK_DLL), HOOK_DLL);
    }

    #[test]
    fn recognises_our_proxy_in_any_form() {
        assert!(is_our_proxy(PROXY_SERVER_VALUE));
        assert!(is_our_proxy(r"C:\Windows\system32\VeneerThemeProxy.dll"));
        assert!(is_our_proxy(r"c:\WINDOWS\SYSTEM32\veneerthemeproxy.DLL"));
        assert!(!is_our_proxy(r"%SystemRoot%\system32\ThemeUiProxy.dll"));
        assert!(!is_our_proxy(""));
    }

    #[test]
    fn signature_roundtrip() {
        let mut data = vec![0u8; 512];
        assert!(!signature_present(&data));
        append_signature_header(&mut data);
        assert_eq!(data.len(), 528);
        assert!(signature_present(&data));
        // Размер в трейлере не совпал с реальным — подпись считается битой.
        data.push(0);
        assert!(!signature_present(&data));
    }

    #[test]
    fn signature_rejects_truncated_file() {
        assert!(!signature_present(&[]));
        assert!(!signature_present(&[0u8; SIGNATURE_LEN - 1]));
    }

    #[test]
    fn recognises_pe_image() {
        let mut pe = vec![0u8; 0x100];
        pe[0] = b'M';
        pe[1] = b'Z';
        pe[0x3C] = 0x40;
        pe[0x40..0x44].copy_from_slice(b"PE\0\0");
        assert!(is_pe_image(&pe));
        assert!(inspect_msstyles(&pe).is_pe);
        assert!(!is_pe_image(b"not a pe file at all"));
        assert!(!is_pe_image(&[]));
    }

    #[test]
    fn proxy_keys_depend_on_os_bitness() {
        assert_eq!(proxy_key_paths(false).len(), 2);
        assert_eq!(proxy_key_paths(true).len(), 4);
        assert!(proxy_key_paths(true).iter().any(|p| p.contains("Wow6432Node")));
        assert_eq!(proxy_clsid_keys(true).len(), 4);
    }

    #[test]
    fn status_summary_is_honest() {
        let mut st = HookStatus::default();
        assert!(!st.is_ready());
        assert!(st.summary().contains("не установлен"));
        st.dll_installed = true;
        st.ifeo_configured = true;
        assert!(st.summary().contains("перезагрузка"));
        st.loaded = true;
        assert!(st.is_ready());
        assert_eq!(st.summary(), "хук темы активен");
    }

    #[test]
    fn rejects_foreign_file_before_touching_system() {
        // Не-PE файл отсекается валидацией на любой ОС, до любых изменений.
        let dir = std::env::temp_dir().join("veneer-hook-test");
        std::fs::create_dir_all(&dir).expect("temp dir");
        let p = dir.join("fake.msstyles");
        std::fs::write(&p, b"definitely not a style").expect("write");
        let r = apply_msstyles(&p, 0, 0);
        assert!(matches!(r, Err(CoreError::Validation(_))));
        let _ = std::fs::remove_file(&p);

        // Неверное расширение — тоже отказ, даже для валидного PE.
        let mut pe = vec![0u8; 0x100];
        pe[0] = b'M';
        pe[1] = b'Z';
        pe[0x3C] = 0x40;
        pe[0x40..0x44].copy_from_slice(b"PE\0\0");
        let q = dir.join("fake.dll");
        std::fs::write(&q, &pe).expect("write");
        let r = apply_msstyles(&q, 0, 0);
        assert!(matches!(r, Err(CoreError::Validation(_))));
        let _ = std::fs::remove_file(&q);
        let _ = std::fs::remove_dir(&dir);
    }

    #[test]
    fn dll_bases_include_internal_and_parents() {
        // PyInstaller 6 кладёт datas в _internal рядом с exe: этот каталог обязан быть в поиске.
        let bases = dll_bases_from_exe(Path::new(r"C:\Apps\Veneer\Veneer.exe"));
        assert_eq!(bases[0], PathBuf::from(r"C:\Apps\Veneer"));
        assert!(bases.contains(&PathBuf::from(r"C:\Apps\Veneer\_internal")));
        assert!(bases.contains(&PathBuf::from(r"C:\Apps")));
        // exe без каталога — не паника, пустой список.
        assert!(dll_bases_from_exe(Path::new("Veneer.exe")).len() <= 4);
    }
}
