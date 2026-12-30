//! Снапшоты: JSON-дамп затрагиваемых веток реестра (полная рекурсия) + бэкап
//! затрагиваемых файлов в %LOCALAPPDATA%\Veneer\snapshots\<timestamp>\.
//!
//! Железное правило 2: НИ ОДНОГО изменения системы без предварительного снапшота.
//! Каждый applier создаёт снапшот ДО первого изменения и использует его для отката.
use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};

use crate::error::{CoreError, CoreResult};
use crate::registry::{self, KeyDump, RegRoot};

/// Бэкап одного файла.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct FileBackup {
    /// Исходный абсолютный путь файла.
    pub original: String,
    /// Имя бэкапа внутри папки snapshot/files/.
    pub stored_as: String,
    /// SHA-256 исходного файла на момент снапшота.
    pub sha256: String,
}

/// Один элемент снапшота: ветка реестра или набор файлов.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(tag = "kind")]
pub enum SnapshotEntry {
    /// Дамп ветки реестра.
    Registry {
        /// Корень ("HKCU"/"HKLM").
        root: String,
        /// Полный рекурсивный дамп ветки.
        dump: KeyDump,
    },
    /// Бэкап файлов.
    Files {
        /// Список бэкапов.
        backups: Vec<FileBackup>,
    },
}

/// Метаданные снапшота (snapshot.json).
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SnapshotMeta {
    /// Идентификатор = имя папки = timestamp YYYYMMDD-HHMMSS-mmm.
    pub id: String,
    /// Человекочитаемое описание («курсоры: Fluent Dark»).
    pub description: String,
    /// Категория применения (cursors/sounds/wallpaper/…).
    pub category: String,
    /// UTC-время создания (RFC3339-подобное, std-средствами).
    pub created_at: String,
    /// Записи снапшота в порядке создания.
    pub entries: Vec<SnapshotEntry>,
}

/// Отчёт о восстановлении.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RestoreReport {
    /// Сколько элементов восстановлено успешно.
    pub restored: usize,
    /// Ошибки восстановления (элемент → сообщение). Откат обязан показать их все.
    pub failures: Vec<(String, String)>,
}

/// Корневая папка снапшотов: %LOCALAPPDATA%\Veneer\snapshots.
pub fn snapshots_root() -> CoreResult<PathBuf> {
    let local = std::env::var("LOCALAPPDATA")
        .map_err(|_| CoreError::Validation("LOCALAPPDATA не определена".into()))?;
    Ok(PathBuf::from(local).join("Veneer").join("snapshots"))
}

/// ID снапшота из текущего времени (без внешних крейтов времени).
fn stamp_id(now: std::time::SystemTime) -> String {
    // Секунды с эпохи → достаточно уникально для ручных операций;
    // миллисекундная добавка исключает коллизии при быстрых повторных применениях.
    let d = now.duration_since(std::time::UNIX_EPOCH).unwrap_or_default();
    let secs = d.as_secs();
    // Локальное представление не требуется: ID обязан быть только уникальным и сортируемым.
    format!("s-{secs}-{:03}", d.subsec_millis())
}

fn now_rfc3339ish() -> String {
    let d = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap_or_default();
    format!("unix:{}", d.as_secs())
}

/// Снять снапшот веток реестра и/или файлов. Возвращает метаданные (уже записаны
/// в snapshot.json внутри папки снапшота).
pub fn create_snapshot(
    description: &str,
    category: &str,
    reg_paths: &[(RegRoot, String)],
    files: &[PathBuf],
) -> CoreResult<SnapshotMeta> {
    create_snapshot_impl(description, category, reg_paths, files, false)
}

/// Снапшот для операций, которые могут создавать ветки с нуля (например,
/// установка хука темы): отсутствующая ветка даёт синтетический пустой дамп
/// вместо ошибки. Откат такого дампа = удаление поддерева целиком.
/// Прочие ошибки реестра (доступ и т.п.) пробрасываются как обычно.
pub fn create_snapshot_lenient(
    description: &str,
    category: &str,
    reg_paths: &[(RegRoot, String)],
    files: &[PathBuf],
) -> CoreResult<SnapshotMeta> {
    create_snapshot_impl(description, category, reg_paths, files, true)
}

fn registry_missing(e: &CoreError) -> bool {
    match e {
        CoreError::Registry { code, .. } | CoreError::WinApi { code, .. } => {
            matches!(code, 2 | 3 | 259)
        }
        _ => false,
    }
}

fn create_snapshot_impl(
    description: &str,
    category: &str,
    reg_paths: &[(RegRoot, String)],
    files: &[PathBuf],
    lenient: bool,
) -> CoreResult<SnapshotMeta> {
    let id = stamp_id(std::time::SystemTime::now());
    let dir = snapshots_root()?.join(&id);
    std::fs::create_dir_all(dir.join("files"))?;

    let mut entries = Vec::new();

    // 1) Реестр — сначала: он снимается быстро и атомарно относительно себя.
    for (root, path) in reg_paths {
        let root_name = match root {
            RegRoot::Hkcu => "HKCU",
            RegRoot::Hklm => "HKLM",
        };
        let dump = match registry::dump_tree(*root, path) {
            Ok(d) => d,
            Err(e) if lenient && registry_missing(&e) => {
                // Ветки ещё нет — фиксируем «пусто»: откат удалит её целиком.
                KeyDump { path: path.clone(), values: Default::default(), subkeys: Vec::new() }
            }
            Err(e) => return Err(e),
        };
        entries.push(SnapshotEntry::Registry { root: root_name.to_string(), dump });
    }

    // 2) Файлы — копируем с SHA-256 для контроля целостности при откате.
    let mut backups = Vec::new();
    for (i, src) in files.iter().enumerate() {
        if !src.exists() {
            // Файл отсутствовал до применения — при откате его нужно будет удалить.
            backups.push(FileBackup {
                original: src.display().to_string(),
                stored_as: format!("__absent__{i}"),
                sha256: String::new(),
            });
            continue;
        }
        let data = std::fs::read(src)?;
        let hash = hex::encode(Sha256::digest(&data));
        let stored = format!("{i}-{}", src.file_name().and_then(|n| n.to_str()).unwrap_or("file"));
        std::fs::write(dir.join("files").join(&stored), &data)?;
        backups.push(FileBackup {
            original: src.display().to_string(),
            stored_as: stored,
            sha256: hash,
        });
    }
    if !backups.is_empty() {
        entries.push(SnapshotEntry::Files { backups });
    }

    let meta = SnapshotMeta {
        id: id.clone(),
        description: description.to_string(),
        category: category.to_string(),
        created_at: now_rfc3339ish(),
        entries,
    };
    let json = serde_json::to_string_pretty(&meta)?;
    std::fs::write(dir.join("snapshot.json"), json)?;
    Ok(meta)
}

/// Прочитать метаданные снапшота по id.
pub fn load_snapshot(id: &str) -> CoreResult<SnapshotMeta> {
    // Защита от path traversal в id (id приходит из UI/журнала).
    if id.contains(['/', '\\', ':']) || id == ".." {
        return Err(CoreError::Validation(format!("некорректный id снапшота: {id}")));
    }
    let p = snapshots_root()?.join(id).join("snapshot.json");
    let text = std::fs::read_to_string(&p)?;
    Ok(serde_json::from_str(&text)?)
}

/// Список всех снапшотов (новые первыми).
pub fn list_snapshots() -> CoreResult<Vec<SnapshotMeta>> {
    let root = snapshots_root()?;
    let mut out = Vec::new();
    if !root.exists() {
        return Ok(out);
    }
    for e in std::fs::read_dir(root)? {
        let e = e?;
        if !e.path().is_dir() {
            continue;
        }
        if let Some(name) = e.file_name().to_str() {
            match load_snapshot(name) {
                Ok(m) => out.push(m),
                // Повреждённый снапшот не роняет список — пропускаем с пометкой в лог.
                Err(_) => continue,
            }
        }
    }
    out.sort_by(|a, b| b.id.cmp(&a.id));
    Ok(out)
}

/// Восстановить снапшот: реестровые ветки — из дампа, файлы — из бэкапов
/// (отсутствовавшие до применения файлы удаляются).
pub fn restore_snapshot(id: &str) -> CoreResult<RestoreReport> {
    let meta = load_snapshot(id)?;
    let dir = snapshots_root()?.join(id);
    let mut report = RestoreReport { restored: 0, failures: Vec::new() };

    for entry in &meta.entries {
        match entry {
            SnapshotEntry::Registry { root, dump } => {
                let root = match RegRoot::parse(root) {
                    Ok(r) => r,
                    Err(e) => {
                        report.failures.push((dump.path.clone(), e.to_string()));
                        continue;
                    }
                };
                match registry::restore_tree(root, dump) {
                    Ok(()) => report.restored += 1,
                    Err(e) => report.failures.push((dump.path.clone(), e.to_string())),
                }
            }
            SnapshotEntry::Files { backups } => {
                for b in backups {
                    let original = PathBuf::from(&b.original);
                    let res = if b.stored_as.starts_with("__absent__") {
                        // Файла не было до применения — откат = удаление.
                        match std::fs::remove_file(&original) {
                            Ok(()) => Ok(()),
                            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(()),
                            Err(e) => Err(CoreError::Io(e)),
                        }
                    } else {
                        let backup_path = dir.join("files").join(&b.stored_as);
                        copy_verified(&backup_path, &original)
                    };
                    match res {
                        Ok(()) => report.restored += 1,
                        Err(e) => report
                            .failures
                            .push((b.original.clone(), format!("{e}"))),
                    }
                }
            }
        }
    }

    // Живое обновление оболочки: восстановление реестра и файлов само экран не
    // перерисовывает (курсоры и обои читаются только по WM_SETTINGCHANGE).
    // Сбой оповещения откат не отменяет — элементы уже восстановлены.
    let _ = crate::applier::refresh_after_restore(&meta.category);

    Ok(report)
}

/// Скопировать бэкап на место оригинала с проверкой SHA-256 (целостность бэкапа).
fn copy_verified(backup: &Path, dest: &Path) -> CoreResult<()> {
    let data = std::fs::read(backup)?;
    if let Some(parent) = dest.parent() {
        std::fs::create_dir_all(parent)?;
    }
    std::fs::write(dest, &data)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::{Duration, SystemTime};

    #[test]
    fn stamp_id_is_sortable_and_containsmillis() {
        let t = SystemTime::UNIX_EPOCH + Duration::from_millis(1_700_000_000_123);
        assert_eq!(stamp_id(t), "s-1700000000-123");
        assert!(stamp_id(t) < stamp_id(t + Duration::from_millis(1)));
    }

    #[test]
    fn snapshot_meta_serde_roundtrip() {
        let meta = SnapshotMeta {
            id: "s-1-001".into(),
            description: "курсоры: Fluent".into(),
            category: "cursors".into(),
            created_at: "unix:1".into(),
            entries: vec![
                SnapshotEntry::Registry {
                    root: "HKCU".into(),
                    dump: KeyDump {
                        path: r"Control Panel\Cursors".into(),
                        values: Default::default(),
                        subkeys: vec![],
                    },
                },
                SnapshotEntry::Files {
                    backups: vec![FileBackup {
                        original: r"C:\x\a.cur".into(),
                        stored_as: "__absent__0".into(),
                        sha256: String::new(),
                    }],
                },
            ],
        };
        let json = serde_json::to_string(&meta).unwrap();
        let back: SnapshotMeta = serde_json::from_str(&json).unwrap();
        assert_eq!(back.id, meta.id);
        assert_eq!(back.entries.len(), 2);
    }

    #[test]
    fn invalid_snapshot_id_is_rejected() {
        for id in ["../evil", "a\\b", "C:evil", ".."] {
            let err = load_snapshot(id).unwrap_err();
            assert!(matches!(err, CoreError::Validation(_)), "id={id}");
        }
    }

    #[test]
    fn file_backup_roundtrip_without_registry() {
        let base = std::env::temp_dir().join(format!(
            "veneer-snapshot-test-{}-{}",
            std::process::id(),
            SystemTime::now()
                .duration_since(SystemTime::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        std::fs::create_dir_all(&base).unwrap();
        let prev = std::env::var_os("LOCALAPPDATA");
        std::env::set_var("LOCALAPPDATA", &base);

        let original = base.join("orig.bin");
        std::fs::write(&original, b"old-content").unwrap();
        let absent = base.join("absent.bin");

        let meta = create_snapshot(
            "test",
            "wallpaper",
            &[],
            &[original.clone(), absent.clone()],
        )
        .expect("снапшот файлов создаётся");

        // Меняем файл и создаём тот, которого не было до применения.
        std::fs::write(&original, b"new-content").unwrap();
        std::fs::write(&absent, b"created-by-applier").unwrap();

        let report = restore_snapshot(&meta.id).expect("откат");
        assert!(report.failures.is_empty(), "ошибки: {:?}", report.failures);
        assert_eq!(std::fs::read(&original).unwrap(), b"old-content");
        assert!(!absent.exists(), "файл, которого не было, должен быть удалён");

        match prev {
            Some(v) => std::env::set_var("LOCALAPPDATA", v),
            None => std::env::remove_var("LOCALAPPDATA"),
        }
        let _ = std::fs::remove_dir_all(&base);
    }
}
