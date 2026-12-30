//! Маршрутизация путей по режиму выполнения (`Target`).
//!
//! Живой режим пишет в профиль пользователя как есть. Sandbox переводит все
//! записи в одно предсказуемое место (`HKCU\Software\Veneer\Sandbox\...`
//! и `%LOCALAPPDATA%\Veneer\sandbox\...`), поэтому систему невозможно
//! испортить, а результат видно и сравнимо. Dry-run не пишет ничего.
use std::path::PathBuf;

use crate::error::CoreResult;
use crate::registry::RegRoot;
use crate::snapshot::{self, SnapshotMeta};

use super::{broadcast_setting_change, cust_dir, Target};

/// Корень реестровой песочницы: реальные ветки повторяются под ним целиком.
pub const SANDBOX_ROOT: &str = r"Software\Veneer\Sandbox";

/// Подпапка рабочей директории для файлов песочницы.
pub const SANDBOX_DIR: &str = "sandbox";

/// Путь реестра с учётом режима.
///
/// `Target::DryRun` возвращает исходный путь: план должен описывать то,
/// что изменилось бы в живой системе.
pub fn reg_path(target: Target, path: &str) -> String {
    match target {
        Target::Sandbox => format!("{SANDBOX_ROOT}\\{path}"),
        Target::Live | Target::DryRun => path.to_string(),
    }
}

/// Пишет ли режим в систему (dry-run — никогда).
pub fn writes_state(target: Target) -> bool {
    target != Target::DryRun
}

/// Есть ли смысл оповещать оболочку (WM_SETTINGCHANGE) о результате.
pub fn notifies_shell(target: Target) -> bool {
    target == Target::Live
}

/// Каталог файлов операции: рабочая папка или её песочница.
pub fn work_dir(target: Target, sub: &str) -> CoreResult<PathBuf> {
    let base = cust_dir()?;
    Ok(match target {
        Target::Sandbox => base.join(SANDBOX_DIR).join(sub),
        Target::Live | Target::DryRun => base.join(sub),
    })
}

/// Тот же каталог, но без создания на диске (для планов и путей назначения).
pub fn planned_dir(target: Target, sub: &str) -> String {
    match work_dir(target, sub) {
        Ok(p) => p.display().to_string(),
        // LOCALAPPDATA недоступна: план всё равно должен быть читаемым.
        Err(_) => format!("%LOCALAPPDATA%\\Veneer\\{sub}"),
    }
}

/// Снапшот операции с учётом режима.
///
/// Dry-run снапшот не создаёт (`None`); sandbox снимает «мягко» — ветки
/// песочницы обычно ещё не существует, и это не ошибка.
pub fn snapshot(
    description: &str,
    category: &str,
    reg_paths: &[(RegRoot, String)],
    files: &[PathBuf],
    target: Target,
) -> CoreResult<Option<SnapshotMeta>> {
    match target {
        Target::DryRun => Ok(None),
        Target::Sandbox => snapshot::create_snapshot_lenient(description, category, reg_paths, files).map(Some),
        Target::Live => snapshot::create_snapshot(description, category, reg_paths, files).map(Some),
    }
}

/// Имя снапшота для отчёта: пустая строка у dry-run (откатывать нечего).
pub fn snapshot_id(snap: &Option<SnapshotMeta>) -> String {
    snap.as_ref().map(|m| m.id.clone()).unwrap_or_default()
}

/// Оповестить оболочку — только в живом режиме: песочница и план систему
/// не меняли, и лишний WM_SETTINGCHANGE заставил бы её перечитывать реестр.
pub fn notify(section: &str, target: Target) -> CoreResult<()> {
    if notifies_shell(target) {
        broadcast_setting_change(section)
    } else {
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn live_keeps_path_and_sandbox_nests_it() {
        let key = r"Control Panel\Cursors";
        assert_eq!(reg_path(Target::Live, key), key);
        assert_eq!(
            reg_path(Target::Sandbox, key),
            r"Software\Veneer\Sandbox\Control Panel\Cursors"
        );
        // План описывает живые пути — иначе отчёт бесполезен.
        assert_eq!(reg_path(Target::DryRun, key), key);
    }

    #[test]
    fn dry_run_never_writes_or_notifies() {
        assert!(!writes_state(Target::DryRun));
        assert!(writes_state(Target::Live));
        assert!(writes_state(Target::Sandbox));
        assert!(!notifies_shell(Target::Sandbox));
        assert!(notifies_shell(Target::Live));
    }

    #[test]
    fn sandbox_work_dir_is_isolated() {
        let live = work_dir(Target::Live, "cursors").expect("LOCALAPPDATA");
        let sandbox = work_dir(Target::Sandbox, "cursors").expect("LOCALAPPDATA");
        assert!(sandbox.ends_with("sandbox\\cursors"), "{}", sandbox.display());
        assert_ne!(live, sandbox);
        assert!(live.ends_with("Veneer\\cursors"), "{}", live.display());
    }
}
