//! Темы — две части:
//!
//! (а) Штатные .theme (обязательная часть): .theme — это INI-файл с секциями
//!     [VisualStyles], [Control Panel\Colors], [Control Panel\Desktop] (обои),
//!     [AppEvents] (звуки). Veneer парсит его и применяет секции СВОИМИ
//!     средствами (wallpaper/accents-механизмы) — полностью нативно.
//!     Установка файлов в %SystemRoot%\Resources\Themes — при наличии прав
//!     администратора, иначе честная ошибка.
//!
//! (б) Сторонние неподписанные .msstyles — работают через хук темы
//!     (`crate::theme_hook`): форк SecureUxTheme v4 под нашими именами DLL
//!     грузится в winlogon и снимает контроль подписи стилей, а сам стиль
//!     применяется штатным `IThemeManager2::AddAndSelectTheme`. Пока хук не
//!     установлен и не загружен — честная ошибка с инструкцией, без имитации.
use std::collections::BTreeMap;
use std::path::{Path, PathBuf};

use crate::error::{CoreError, CoreResult};
use crate::theme_hook;

use super::scope::{self, reg_path};
use super::{ApplyReport, Target};

/// Контракт поставщика тем (правило 7: интерфейс переживает реализацию).
pub trait ThemesProvider {
    /// Установить файлы темы в каталог тем (Resources\Themes или пользовательский).
    fn install_theme_files(&self, theme_dir: &Path) -> CoreResult<ApplyReport>;
    /// Применить штатный .theme-файл (секции INI).
    fn apply_theme_file(&self, theme_file: &Path) -> CoreResult<ApplyReport>;
    /// Применить сторонний неподписанный .msstyles.
    fn apply_unsigned_msstyles(&self, msstyles: &Path) -> CoreResult<ApplyReport>;
}

/// Тот же провайдер, но с явным режимом выполнения (dry-run и песочница).
pub trait TargetedThemesProvider {
    /// Установить файлы темы с учётом режима.
    fn install_theme_files_target(&self, theme_dir: &Path, target: Target) -> CoreResult<ApplyReport>;
    /// Применить .theme с учётом режима.
    fn apply_theme_file_target(&self, theme_file: &Path, target: Target) -> CoreResult<ApplyReport>;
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
        self.install_theme_files_target(theme_dir, Target::Live)
    }

    fn apply_theme_file(&self, theme_file: &Path) -> CoreResult<ApplyReport> {
        self.apply_theme_file_target(theme_file, Target::Live)
    }

    fn apply_unsigned_msstyles(&self, msstyles: &Path) -> CoreResult<ApplyReport> {
        // Полный путь: валидация → трейлер подписи → хук → COM IThemeManager2.
        // Если хук не загружен — честная ошибка с инструкцией (см. theme_hook).
        theme_hook::apply_msstyles(msstyles, 0, 0)
    }
}

impl TargetedThemesProvider for NativeThemes {
    fn install_theme_files_target(&self, theme_dir: &Path, target: Target) -> CoreResult<ApplyReport> {
        let srcs = list_files(theme_dir)?;

        // Песочница ставит файлы в изолированный каталог, а не в System32 —
        // иначе «проверка» темы требовала бы прав администратора.
        let dest_root = match target {
            Target::Sandbox => scope::work_dir(target, "themes")?,
            Target::Live | Target::DryRun => {
                let sysroot = std::env::var("SystemRoot").unwrap_or_else(|_| r"C:\Windows".into());
                PathBuf::from(&sysroot).join("Resources").join("Themes")
            }
        };
        let files: Vec<PathBuf> = srcs
            .iter()
            .map(|f| dest_root.join(f.strip_prefix(theme_dir).unwrap_or(f.as_path())))
            .collect();

        if target == Target::DryRun {
            return Ok(ApplyReport {
                snapshot_id: String::new(),
                steps_done: files
                    .iter()
                    .map(|dest| format!("план: файл темы → {}", dest.display()))
                    .collect(),
                auto_rolled_back: false,
                message: format!(
                    "План установки файлов темы ({} шт.); права администратора потребуются только при применении.",
                    files.len()
                ),
            });
        }

        let snap = scope::snapshot("установка файлов темы", "themes", &[], &files, target)?;
        let snap_id = scope::snapshot_id(&snap);

        let n = srcs.len();
        let mut steps: Vec<String> = Vec::new();
        let result = super::run_steps(
            &mut steps,
            |i| {
                let src = &srcs[i];
                let rel = src.strip_prefix(theme_dir).unwrap_or(src.as_path());
                let dest = dest_root.join(rel);
                if let Some(parent) = dest.parent() {
                    std::fs::create_dir_all(parent).map_err(|e| CoreError::WinApi {
                        code: 5,
                        message: format!(
                            "нет доступа к {} (нужны права администратора): {e}",
                            parent.display()
                        ),
                    })?;
                }
                std::fs::copy(src, &dest)?;
                Ok(format!("файл темы → {}", dest.display()))
            },
            |done| {
                let _ = done;
                if !snap_id.is_empty() {
                    crate::snapshot::restore_snapshot(&snap_id)?;
                }
                Ok(())
            },
            n,
        );

        match result {
            Ok(steps) => Ok(ApplyReport {
                snapshot_id: snap_id,
                steps_done: steps,
                auto_rolled_back: false,
                message: if target == Target::Live {
                    format!("Файлы темы установлены в {}", dest_root.display())
                } else {
                    format!("Файлы темы установлены в песочницу {}", dest_root.display())
                },
            }),
            Err(e) => Err(CoreError::Validation(format!("{e} (откат выполнен)"))),
        }
    }

    fn apply_theme_file_target(&self, theme_file: &Path, target: Target) -> CoreResult<ApplyReport> {
        let text = std::fs::read_to_string(theme_file)
            .map_err(|e| CoreError::Validation(format!("не прочитать .theme: {e}")))?;
        let ini = parse_theme_ini(&text);
        let base = theme_file.parent().unwrap_or_else(|| Path::new("."));

        // Обои и цвета — единственные секции, которые меняют систему.
        let wallpaper = ini
            .sections
            .get(r"Control Panel\Desktop")
            .and_then(|s| s.get("Wallpaper"))
            .map(|wp| (wp.clone(), resolve_relative(base, wp)));
        let colors = ini.sections.get("Control Panel\\Colors");
        let style_note = match msstyles_path_from_ini(&ini) {
            Some(p) if is_system_style(&p) => format!("визуальный стиль (штатный): {p}"),
            Some(p) => format!("сторонний стиль {p} пропущен: {}", unsigned_msstyles_message()),
            None => "секция [VisualStyles] не найдена".to_string(),
        };

        if target == Target::DryRun {
            let mut steps = Vec::new();
            match &wallpaper {
                Some((_, path)) if path.exists() => {
                    steps.push(format!("план: обои {}", path.display()));
                }
                Some((raw, path)) => {
                    steps.push(format!("обои пропущены (файл не найден): {raw} → {}", path.display()));
                }
                None => steps.push("секция [Control Panel\\Desktop] без обоев".into()),
            }
            if let Some(colors) = colors {
                let key = reg_path(target, r"Control Panel\Colors");
                steps.push(format!("план: HKCU\\{key} ← {} значений", colors.len()));
            } else {
                steps.push("секция [Control Panel\\Colors] не найдена".into());
            }
            steps.push(style_note);
            return Ok(ApplyReport {
                snapshot_id: String::new(),
                steps_done: steps,
                auto_rolled_back: false,
                message: format!(
                    "План темы «{}»; системные настройки не изменялись.",
                    theme_file.display()
                ),
            });
        }

        let colors_key = reg_path(target, r"Control Panel\Colors");
        let snap = scope::snapshot(
            &format!("тема: {}", theme_file.display()),
            "themes",
            &[
                (crate::registry::RegRoot::Hkcu, colors_key.clone()),
                (crate::registry::RegRoot::Hkcu, reg_path(target, r"Control Panel\Desktop")),
            ],
            &[],
            target,
        )?;
        let snap_id = scope::snapshot_id(&snap);
        let mut applied: Vec<String> = Vec::new();

        // Обои: [Control Panel\Desktop] Wallpaper=... (путь может быть относительным).
        if let Some((raw, wp_path)) = wallpaper {
            if wp_path.exists() {
                super::wallpaper::apply_wallpaper_target(
                    &wp_path,
                    super::wallpaper::WallpaperStyle::Fill,
                    target,
                )?;
                applied.push(format!("обои: {}", wp_path.display()));
            } else {
                applied.push(format!("обои пропущены (файл не найден): {raw}"));
            }
        }

        // Цвета схемы: [Control Panel\Colors] → пишем как есть (снапшот выше).
        if let Some(colors) = colors {
            for (k, v) in colors {
                crate::registry::set_value(
                    crate::registry::RegRoot::Hkcu,
                    &colors_key,
                    k,
                    &crate::registry::RegValue::Sz(v.clone()),
                )?;
            }
            applied.push(format!("цвета схемы: {} значений", colors.len()));
        }

        applied.push(style_note);
        scope::notify("ImmersiveColorSet", target)?;
        Ok(ApplyReport {
            snapshot_id: snap_id,
            steps_done: applied,
            auto_rolled_back: false,
            message: if target == Target::Live {
                "Штатный .theme применён по секциям.".into()
            } else {
                "Штатный .theme применён в песочнице (система не изменена).".into()
            },
        })
    }
}

/// Сообщение о том, что нужно для сторонних стилей (виден в UI).
pub fn unsigned_msstyles_message() -> &'static str {
    "сторонним .msstyles нужен включённый хук темы Veneer: один раз установить \
     (нужны права администратора) и перезагрузиться, после чего стили применяются \
     в один клик (см. docs/THEMES.md)"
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
    fn unsigned_msstyles_rejects_non_pe_file() {
        // Не-PE файл отсекается валидацией до любых изменений системы —
        // поведение одинаково на Windows и в дев-сборке на другой ОС.
        let r = NativeThemes.apply_unsigned_msstyles(Path::new("C:\\x\\dark.msstyles"));
        assert!(matches!(r, Err(CoreError::Validation(_))));
    }

    #[test]
    fn dry_run_theme_file_lists_sections_without_writing() {
        let dir = std::env::temp_dir().join(format!("veneer-theme-plan-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        std::fs::write(dir.join("wall.jpg"), b"jpeg").unwrap();
        let theme = dir.join("demo.theme");
        std::fs::write(
            &theme,
            "[VisualStyles]\r\nPath=%SystemRoot%\\resources\\themes\\Custom\\c.msstyles\r\n\r\n\
             [Control Panel\\Colors]\r\nActiveTitle=10 20 30\r\nBackground=1 2 3\r\n\r\n\
             [Control Panel\\Desktop]\r\nWallpaper=wall.jpg\r\n",
        )
        .unwrap();

        let report = NativeThemes
            .apply_theme_file_target(&theme, Target::DryRun)
            .expect("план темы");
        assert!(report.snapshot_id.is_empty());
        assert_eq!(report.steps_done.len(), 3);
        assert!(report.steps_done[0].contains("план: обои"));
        // Цвета идут в живую ветку — план описывает реальное изменение.
        assert!(report.steps_done[1].contains(r"Control Panel\Colors"));
        assert!(!report.steps_done[1].contains("Sandbox"));
        assert!(report.steps_done[1].contains("2 значений"));
        // Сторонний .msstyles в плане честно помечен как пропущенный.
        assert!(report.steps_done[2].contains("сторонний стиль"), "{:?}", report.steps_done);
        assert!(report.message.contains("не изменялись"));

        let _ = std::fs::remove_dir_all(dir);
    }

    #[test]
    fn dry_run_theme_install_goes_to_system_themes_and_needs_no_admin() {
        let dir = std::env::temp_dir().join(format!("veneer-theme-inst-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        std::fs::write(dir.join("a.theme"), b"[VisualStyles]").unwrap();

        let report = NativeThemes
            .install_theme_files_target(&dir, Target::DryRun)
            .expect("план установки темы");
        assert!(report.snapshot_id.is_empty());
        assert_eq!(report.steps_done.len(), 1);
        assert!(report.steps_done[0].contains("Resources\\Themes"), "{:?}", report.steps_done);
        assert!(report.message.contains("права администратора"));

        let _ = std::fs::remove_dir_all(dir);
    }
}
