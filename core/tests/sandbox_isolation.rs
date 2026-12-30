//! Интеграционные тесты песочницы и dry-run (только Windows; в других ОС тесты
//! пропускаются). Каждый тест работает со своей тестовой веткой в
//! HKCU\Software\VeneerSelfTest, чтобы прогоны не мешали друг другу.
//!
//! Проверяет ровно то, что нельзя доказать чистым модулем: изоляция ветки
//! при Target::Sandbox и полное отсутствие записи при Target::DryRun.

#![cfg(windows)]

use veneer_core::applier::{scope, taskbar, Target};
use veneer_core::registry::{self, RegRoot, RegValue};

const ROOT: &str = r"Software\VeneerSelfTest";

fn drop_tree(path: &str) {
    let _ = registry::restore_tree(
        RegRoot::Hkcu,
        &registry::KeyDump {
            path: path.to_string(),
            values: Default::default(),
            subkeys: vec![],
        },
    );
}

/// Убрать снапшот, снятый тестом: иначе тестовые прогоны засоряют список
/// снапшотов пользователя в %LOCALAPPDATA%\Veneer\snapshots.
fn drop_snapshot(id: &str) {
    if id.is_empty() {
        return;
    }
    if let Ok(root) = veneer_core::snapshot::snapshots_root() {
        let _ = std::fs::remove_dir_all(root.join(id));
    }
}

fn drop_key(path: &str) {
    drop_tree(path);
    drop_tree(&scope::reg_path(Target::Sandbox, path));
}

#[test]
fn sandbox_writes_nested_copy_and_leaves_live_untouched() {
    let live = format!("{ROOT}\\Iso");
    drop_key(&live);

    registry::set_value(RegRoot::Hkcu, &live, "Probe", &RegValue::Dword(7))
        .expect("запись тестовой ветки");
    let sandbox_key = scope::reg_path(Target::Sandbox, &live);
    registry::set_value(RegRoot::Hkcu, &sandbox_key, "Probe", &RegValue::Dword(99))
        .expect("запись в песочницу");

    // Живая ветка не изменилась.
    assert_eq!(
        registry::read_value(RegRoot::Hkcu, &live, "Probe").expect("чтение"),
        Some(RegValue::Dword(7))
    );
    // Копия лежит под Software\Veneer\Sandbox\...
    assert!(sandbox_key.starts_with(scope::SANDBOX_ROOT), "{sandbox_key}");
    assert_eq!(
        registry::read_value(RegRoot::Hkcu, &sandbox_key, "Probe").expect("чтение песочницы"),
        Some(RegValue::Dword(99))
    );

    drop_key(&live);
}

#[test]
fn dry_run_taskbar_creates_no_snapshot_and_no_state() {
    let live_key = r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced";
    let before = registry::read_value(RegRoot::Hkcu, live_key, "ShowSecondsInSystemClock")
        .expect("чтение живого значения");

    let report = taskbar::apply_taskbar_tweak_target("show_seconds", 1, Target::DryRun)
        .expect("план твика");
    assert!(report.snapshot_id.is_empty());
    assert!(report.steps_done[0].contains("ShowSecondsInSystemClock = 1"));
    drop_snapshot(&report.snapshot_id);

    let after = registry::read_value(RegRoot::Hkcu, live_key, "ShowSecondsInSystemClock")
        .expect("чтение живого значения");
    assert_eq!(before, after, "dry-run изменил живое значение");
    // В песочнице dry-run тоже ничего не оставляет.
    let sandbox_key = scope::reg_path(Target::Sandbox, live_key);
    assert_eq!(
        registry::read_value(RegRoot::Hkcu, &sandbox_key, "ShowSecondsInSystemClock")
            .ok()
            .flatten(),
        None
    );
}

#[test]
fn sandbox_taskbar_tweak_survives_missing_branch() {
    let live_key = r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced";
    let sandbox_key = scope::reg_path(Target::Sandbox, live_key);
    let _ = registry::delete_value(RegRoot::Hkcu, &sandbox_key, "ShowSecondsInSystemClock");
    let before = registry::read_value(RegRoot::Hkcu, live_key, "ShowSecondsInSystemClock")
        .expect("чтение живого значения");

    // Ветки Software\Veneer\Sandbox\... ещё нет: мягкий снапшот не должен
    // ронять применение, даже если ветка была удалена ранее.
    let report = taskbar::apply_taskbar_tweak_target("show_seconds", 1, Target::Sandbox)
        .expect("песочница на несуществующей ветке");
    assert!(!report.snapshot_id.is_empty());
    drop_snapshot(&report.snapshot_id);

    // Живое значение не тронуто, копия — в песочнице.
    let after = registry::read_value(RegRoot::Hkcu, live_key, "ShowSecondsInSystemClock")
        .expect("чтение живого значения");
    assert_eq!(before, after);
    assert_eq!(
        registry::read_value(RegRoot::Hkcu, &sandbox_key, "ShowSecondsInSystemClock")
            .expect("чтение песочницы"),
        Some(RegValue::Dword(1))
    );

    let _ = registry::delete_value(RegRoot::Hkcu, &sandbox_key, "ShowSecondsInSystemClock");
}
