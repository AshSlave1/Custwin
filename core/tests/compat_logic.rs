//! Интеграционные тесты чистой логики совместимости (кросс-платформенные:
//! не требуют Windows — WinAPI-ветки не трогаются).

use veneer_core::compat::{assess, version_build, CompatVerdict};

#[test]
fn verdict_matrix_full() {
    // Точное совпадение → Allow
    assert!(matches!(assess(19045, false, "22H2", 100, false), CompatVerdict::Allow));
    // Контент новее системы → Deny (железное правило)
    assert!(matches!(assess(19041, false, "21H2", 100, false), CompatVerdict::Deny(_)));
    // Контент старее → Warn «возможны артефакты»
    match assess(19045, false, "2004", 100, false) {
        CompatVerdict::Warn(m) => assert!(m.contains("артефакт")),
        other => panic!("ожидался Warn, получено {other:?}"),
    }
    // unknown → Warn + подтверждение
    assert!(matches!(assess(19045, false, "unknown", 100, false), CompatVerdict::Warn(_)));
    // Windows 11 поддерживается: общая Win10-версия предупреждает о различии сборок.
    assert!(matches!(assess(22631, true, "21H2", 100, false), CompatVerdict::Warn(_)));
    // Win11-only family проходит на Windows 11.
    assert_eq!(assess(22631, true, "win11", 100, false), CompatVerdict::Allow);
    // Win11-only family запрещён на Windows 10.
    assert!(matches!(assess(19045, false, "win11", 100, false), CompatVerdict::Deny(_)));
}

#[test]
fn dpi_warning_only_for_msstyles() {
    assert!(matches!(assess(19045, false, "22H2", 125, true), CompatVerdict::Warn(_)));
    assert!(matches!(assess(19045, false, "22H2", 125, false), CompatVerdict::Allow));
}

#[test]
fn build_without_ubr_is_handled() {
    // Краевой случай ТЗ: система без UBR/DisplayVersion (редкие инсайдерские сборки) —
    // вердикт опирается только на build, не падает.
    assert_eq!(version_build("22H2"), Some(19045));
    assert!(matches!(assess(19045, false, "21H1", 100, false), CompatVerdict::Warn(_)));
}

#[test]
fn nonstandard_display_version_is_not_crash() {
    // Нестандартный display version трактуется как unknown → Warn.
    assert!(matches!(assess(19045, false, "23H2-InsiderCanary", 100, false), CompatVerdict::Warn(_)));
}
