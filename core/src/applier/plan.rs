//! Чистые, не выполняющие изменений планы операций для dry-run.
use std::path::Path;

use super::{ApplyReport, Target};
use crate::error::{CoreError, CoreResult};

/// Запланировать копирование файлов пакета в рабочую папку Veneer.
pub fn file_copy_plan(category: &str, sources: &[(&str, &Path)], target: Target) -> CoreResult<ApplyReport> {
    if target != Target::DryRun {
        return Err(CoreError::Validation("планировщик принимает только Target::DryRun".into()));
    }
    let mut steps = Vec::with_capacity(sources.len());
    for (label, source) in sources {
        if !source.is_file() {
            return Err(CoreError::Validation(format!("файл пакета не найден: {}", source.display())));
        }
        steps.push(format!("план: скопировать {} для категории {category}", label));
    }
    Ok(ApplyReport {
        snapshot_id: String::new(),
        steps_done: steps,
        auto_rolled_back: false,
        message: format!("Dry-run для {category}: системные изменения не выполнялись."),
    })
}

/// Собрать план записи реестрового значения без чтения или изменения реестра.
pub fn registry_value_plan(path: &str, name: &str, value: &str, target: Target) -> CoreResult<String> {
    if target != Target::DryRun {
        return Err(CoreError::Validation("планировщик принимает только Target::DryRun".into()));
    }
    Ok(format!("план: HKCU\\{path}\\{name} = {value}"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn registry_plan_is_pure_and_labels_target() {
        let line = registry_value_plan("Software\\Veneer", "Enabled", "1", Target::DryRun).unwrap();
        assert_eq!(line, "план: HKCU\\Software\\Veneer\\Enabled = 1");
    }

    #[test]
    fn file_plan_checks_inputs_without_writing() {
        let root = std::env::temp_dir().join(format!("veneer-plan-{}", std::process::id()));
        std::fs::create_dir_all(&root).unwrap();
        let source = root.join("source.bin");
        std::fs::write(&source, b"payload").unwrap();
        let report = file_copy_plan("icons", &[("icon", &source)], Target::DryRun).unwrap();
        assert_eq!(report.steps_done.len(), 1);
        assert!(!root.join("destination.bin").exists());
        let _ = std::fs::remove_dir_all(root);
    }
}
