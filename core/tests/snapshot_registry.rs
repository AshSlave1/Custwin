//! Интеграционные тесты снапшотов реестра на тестовой ветке
//! HKCU\Software\CustMgrSelfTest (только Windows; в других ОС тесты пропускаются).
//! Своя ветка — никаких касаний реальных настроек пользователя.

#![cfg(windows)]

use custmgr_core::registry::{self, KeyDump, RegRoot, RegValue};
use custmgr_core::snapshot;

const TEST_KEY: &str = r"Software\CustMgrSelfTest";

fn cleanup() {
    let dump = KeyDump {
        path: TEST_KEY.to_string(),
        values: Default::default(),
        subkeys: vec![],
    };
    let _ = registry::restore_tree(RegRoot::Hkcu, &dump);
}

#[test]
fn snapshot_and_restore_roundtrip() {
    cleanup();

    // 1) Создаём тестовые данные: значение + вложенная ветка.
    registry::set_value(RegRoot::Hkcu, TEST_KEY, "Greeting", &RegValue::Sz("привет".into()))
        .expect("запись значения");
    registry::set_value(
        RegRoot::Hkcu,
        &format!("{TEST_KEY}\\Nested"),
        "Depth",
        &RegValue::Dword(42),
    )
    .expect("запись вложенной ветки");

    // 2) Снапшот.
    let meta = snapshot::create_snapshot(
        "selftest",
        "test",
        &[(RegRoot::Hkcu, TEST_KEY.to_string())],
        &[],
    )
    .expect("снапшот создаётся");
    assert_eq!(meta.entries.len(), 1);

    // 3) Ломаем данные: меняем значение, добавляем «мусорную» ветку.
    registry::set_value(RegRoot::Hkcu, TEST_KEY, "Greeting", &RegValue::Sz("сломано".into()))
        .expect("изменение");
    registry::set_value(
        RegRoot::Hkcu,
        &format!("{TEST_KEY}\\Junk"),
        "x",
        &RegValue::Dword(1),
    )
    .expect("мусорная ветка");

    // 4) Откат.
    let report = snapshot::restore_snapshot(&meta.id).expect("восстановление");
    assert!(report.failures.is_empty(), "ошибки отката: {:?}", report.failures);
    assert!(report.restored >= 1);

    // 5) Проверка: значение вернулось, мусорная ветка удалена.
    let v = registry::read_value(RegRoot::Hkcu, TEST_KEY, "Greeting")
        .expect("чтение")
        .expect("значение существует");
    assert_eq!(v, RegValue::Sz("привет".into()));
    let dump = registry::dump_tree(RegRoot::Hkcu, TEST_KEY).expect("дамп");
    assert!(dump.subkeys.iter().all(|k| k.path != format!("{TEST_KEY}\\Junk")));
    assert!(dump.subkeys.iter().any(|k| k.path == format!("{TEST_KEY}\\Nested")));

    cleanup();
}

#[test]
fn snapshot_id_traversal_is_rejected() {
    // Защита от path traversal в id снапшота (приходит из UI/журнала).
    assert!(snapshot::load_snapshot("../evil").is_err());
    assert!(snapshot::load_snapshot("a\\b").is_err());
}
