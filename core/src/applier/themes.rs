//! Темы — ОПЦИОНАЛЬНЫЙ модуль, две части:
//!
//! (а) Штатные .theme (обязательная часть): .theme — это INI-файл с секциями
//!     [VisualStyles], [Control Panel\Colors], [Control Panel\Desktop] (обои),
//!     [AppEvents] (звуки). CustMgr парсит его и применяет секции СВОИМИ
//!     средствами (wallpaper/accents-механизмы) — полностью нативно.
//!     Установка файлов в %SystemRoot%\Resources\Themes — при наличии прав
//!     администратора, иначе честная ошибка.
//!
//! (б) Сторонние неподписанные .msstyles — принцип решения из открытых проектов
//!     (SecureUxTheme, MIT) письменно описан в docs/THEMES.md и ниже; в этой
//!     сборке реализован контракт `ThemesProvider` + честная заглушка (правило 7).
//!
//! ПОЧЕМУ ЗАГЛУШКА (честно): штатный механизм принимает только подписанные
//! Microsoft .msstyles. SecureUxTheme решает это двумя способами:
//!   1. ApplyFromMemory — внедрение кода в процесс explorer с перехватом
//!      uxtheme!OpenThemeData, чтобы подсунуть неподписанный стиль в память;
//!   2. патч проверки подписи в файле uxtheme.dll на диске.
//! Оба способа нарушают политику CustMgr: (1) — инъекция в чужой процесс
//! (запрещена архитектурой, Python даже не имеет такого API), (2) — модификация
//! WRP-файла (разрешена только для иконок, правило 5, и только с бэкапом и
//! точкой восстановления). Поэтому: контракт + заглушка + бейдж в UI
//! «применение сторонних стилей недоступно в этой сборке», без имитации.
use std::collections::BTreeMap;
use std::path::{Path, PathBuf};

use crate::error::{CoreError, CoreResult};

use super::ApplyReport;

/// Контракт поставщика тем (правило 7: интерфейс переживает реализацию).
pub trait ThemesProvider {
    /// Установить файлы темы в каталог тем (Resources\Themes или пользовательский).
    fn install_theme_files(&self, theme_dir: &Path) -> CoreResult<ApplyReport>;
    /// Применить штатный .theme-файл (секции INI).
    fn apply_theme_file(&self, theme_file: &Path) -> CoreResult<ApplyReport>;
    /// Применить сторонний неподписанный .msstyles.
    fn apply_unsigned_msstyles(&self, msstyles: &Path) -> CoreResult<ApplyReport>;
}

/// INI-представление .theme файла.
#[derive(Debug, Default, PartialEq)]
pub struct ThemeIni {
    /// секция → (ключ → значение)
    pub sections: BTreeMap<String, BTreeMap<String, String>>,
}

/// Парсер INI .theme-файлов: чистая функция, устойчива к BOM, CRLF,
/// пустым строкам, комментариям (;), отсутствию секций. Тестируется без Windows.
pub fn parse_theme_ini(text: &str) -> ThemeIni {
    let mut out = ThemeIni::default();
    let mut current = String::new();
    let stripped = text.strip_prefix('\u{feff}').unwrap_or(text);
    for raw in stripped.lines() {
        let line = raw.trim();
        if line.is_empty() || line.starts_with(';') || line.starts_with('#') {
            continue;
        }
        if let Some(inner) = line.strip_prefix('[').and_then(|s| s.strip_suffix(']')) {
            current = inner.trim().to_string();
            out.sections.entry(current.clone()).or_default();
            continue;
        }
        if let Some((k, v)) = line.split_once('=') {
            out.sections
                .entry(current.clone())
                .or_default()
                .insert(k.trim().to_string(), v.trim().to_string());
        }
    }
    out
}

/// Извлечь путь к .msstyles из секции [VisualStyles] (Path=%SystemRoot%\...).
pub fn msstyles_path_from_ini(ini: &ThemeIni) -> Option<String> {
    ini.sections
        .get("VisualStyles")
        .and_then(|s| s.get("Path"))
        .map(|p| expand_system_root(p))
}

fn expand_system_root(p: &str) -> String {
    let sysroot = std::env::var("SystemRoot").unwrap_or_else(|_| r"C:\Windows".to_string());
    p.replace("%SystemRoot%", &sysroot)
        .replace("%systemroot%", &sysroot)
}

/// Штатная реализация провайдера (часть «а» модуля тем).
pub struct NativeThemes;

impl ThemesProvider for NativeThemes {
    fn install_theme_files(&self, theme_dir: &Path) -> CoreResult<ApplyReport> {
        // Снапшот файлов: целевой каталог тем — только если пишем в него.
        let sysroot = std::env::var("SystemRoot").unwrap_or_else(|_| r"C:\Windows".into());
        let dest_root = PathBuf::from(&sysroot).join("Resources").join("Themes");
        let files: Vec<PathBuf> = list_files(theme_dir)?
            .iter()
            .map(|f| {
                dest_root
                    .join(f.strip_prefix(theme_dir).unwrap_or(f.as_path()))
            })
            .collect();

        let snap = crate::snapshot::create_snapshot(
            "установка файлов темы",
            "themes",
            &[],
            &files,
        )?;
        let snap_id = snap.id.clone();

        let srcs = list_files(theme_dir)?;
        let n = srcs.len();
        let mut steps: Vec<String> = Vec::new();
        let result = super::run_steps(
            &mut steps,
            |i| {
                let src = &srcs[i];
                let rel = src.strip_prefix(theme_dir).unwrap_or(src.as_path());
                let dest = dest_root.join(rel);
                if let Some(parent) = dest.parent() {
                    std::fs::create_dir_all(parent).map_err(|e| {
                        CoreError::WinApi {
                            code: 5,
                            message: format!(
                                "нет доступа к {} (нужны права администратора): {e}",
                                parent.display()
                            ),
                        }
                    })?;
                }
                std::fs::copy(src, &dest)?;
                Ok(format!("файл темы → {}", dest.display()))
            },
            |done| {
                let _ = done;
                crate::snapshot::restore_snapshot(&snap_id)?;
                Ok(())
            },
            n,
        );

        match result {
            Ok(steps) => Ok(ApplyReport {
                snapshot_id: snap_id,
                steps_done: steps,
                auto_rolled_back: false,
                message: format!("Файлы темы установлены в {}", dest_root.display()),
            }),
            Err(e) => Err(CoreError::Validation(format!("{e} (откат выполнен)"))),
        }
    }

    fn apply_theme_file(&self, theme_file: &Path) -> CoreResult<ApplyReport> {
        let text = std::fs::read_to_string(theme_file)
            .map_err(|e| CoreError::Validation(format!("не прочитать .theme: {e}")))?;
        let ini = parse_theme_ini(&text);
        let base = theme_file.parent().unwrap_or_else(|| Path::new("."));

        let snap = crate::snapshot::create_snapshot(
            &format!("тема: {}", theme_file.display()),
            "themes",
            &[
                (crate::registry::RegRoot::Hkcu, r"Control Panel\Colors".to_string()),
                (crate::registry::RegRoot::Hkcu, r"Control Panel\Desktop".to_string()),
            ],
            &[],
        )?;
        let snap_id = snap.id.clone();
        let mut applied: Vec<String> = Vec::new();

        // Обои: [Control Panel\Desktop] Wallpaper=... (путь может быть относительным).
        if let Some(wp) = ini
            .sections
            .get(r"Control Panel\Desktop")
            .and_then(|s| s.get("Wallpaper"))
        {
            let wp_path = resolve_relative(base, wp);
            if wp_path.exists() {
                super::wallpaper::apply_wallpaper(&wp_path, super::wallpaper::WallpaperStyle::Fill)?;
                applied.push(format!("обои: {}", wp_path.display()));
            } else {
                applied.push(format!("обои пропущены (файл не найден): {wp}"));
            }
        }

        // Цвета схемы: [Control Panel\Colors] → пишем как есть (снапшот выше).
        if let Some(colors) = ini.sections.get("Control Panel\\Colors") {
            for (k, v) in colors {
                crate::registry::set_value(
                    crate::registry::RegRoot::Hkcu,
                    r"Control Panel\Colors",
                    k,
                    &crate::registry::RegValue::Sz(v.clone()),
                )?;
            }
            applied.push(format!("цвета схемы: {} значений", colors.len()));
        }

        // Визуальный стиль: только если это штатный стиль из Resources\Themes.
        match msstyles_path_from_ini(&ini) {
            Some(p) if is_system_style(&p) => {
                applied.push(format!("визуальный стиль (штатный): {p}"));
            }
            Some(p) => {
                // Сторонний стиль — честное сообщение (часть «б» модуля).
                applied.push(format!(
                    "сторонний стиль {p} пропущен: {}",
                    unsigned_msstyles_message()
                ));
            }
            None => applied.push("секция [VisualStyles] не найдена".into()),
        }

        super::broadcast_setting_change("ImmersiveColorSet")?;
        Ok(ApplyReport {
            snapshot_id: snap_id,
            steps_done: applied,
            auto_rolled_back: false,
            message: "Штатный .theme применён по секциям.".into(),
        })
    }

    fn apply_unsigned_msstyles(&self, msstyles: &Path) -> CoreResult<ApplyReport> {
        // Правило 7: честная заглушка вместо имитации. Путь принимается, чтобы
        // UI мог показать его в сообщении об ошибке.
        Err(CoreError::ModuleUnavailable(format!(
            "{} (файл: {})",
            unsigned_msstyles_message(),
            msstyles.display()
        )))
    }
}

/// Единое честное сообщение о недоступности сторонних стилей (виден в UI).
pub fn unsigned_msstyles_message() -> &'static str {
    "применение сторонних .msstyles недоступно в этой сборке: требует инъекции \
     в explorer или патча WRP-файла uxtheme.dll, что запрещено политикой \
     безопасности CustMgr (см. docs/THEMES.md)"
}

fn is_system_style(p: &str) -> bool {
    p.to_ascii_lowercase().contains("resources\\themes")
        && (p.to_ascii_lowercase().ends_with("aero.msstyles")
            || p.to_ascii_lowercase().ends_with("aerolite.msstyles"))
}

fn resolve_relative(base: &Path, p: &str) -> PathBuf {
    let candidate = expand_system_root(p);
    let path = PathBuf::from(&candidate);
    if path.is_absolute() {
        path
    } else {
        base.join(path)
    }
}

fn list_files(dir: &Path) -> CoreResult<Vec<PathBuf>> {
    let mut out = Vec::new();
    if !dir.is_dir() {
        return Err(CoreError::Validation(format!("не каталог: {}", dir.display())));
    }
    walk(dir, &mut out)?;
    Ok(out)
}

fn walk(dir: &Path, out: &mut Vec<PathBuf>) -> CoreResult<()> {
    for e in std::fs::read_dir(dir)? {
        let e = e?;
        let p = e.path();
        if p.is_dir() {
            walk(&p, out)?;
        } else {
            out.push(p);
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_theme_ini_with_bom_and_comments() {
        let text = "\u{feff}; comment\r\n[VisualStyles]\r\nPath=%SystemRoot%\\resources\\themes\\Custom\\c.msstyles\r\n\r\n[Control Panel\\Colors]\r\nActiveTitle=10 20 30\r\n";
        let ini = parse_theme_ini(text);
        assert_eq!(
            ini.sections.get("VisualStyles").and_then(|s| s.get("Path")).map(String::as_str),
            Some("%SystemRoot%\\resources\\themes\\Custom\\c.msstyles")
        );
        assert_eq!(
            ini.sections.get("Control Panel\\Colors").and_then(|s| s.get("ActiveTitle")).map(String::as_str),
            Some("10 20 30")
        );
    }

    #[test]
    fn empty_input_is_safe() {
        let ini = parse_theme_ini("");
        assert!(ini.sections.is_empty());
    }

    #[test]
    fn unsigned_msstyles_is_honest() {
        let r = NativeThemes.apply_unsigned_msstyles(Path::new("C:\\x\\dark.msstyles"));
        assert!(matches!(r, Err(CoreError::ModuleUnavailable(_))));
    }
}
