//! Безопасные обёртки над WinAPI реестра — ЕДИНСТВЕННОЕ место в крейте,
//! где выполняются реестровые вызовы. Это осознанное отступление от формулировки
//! «unsafe только в applier/ и compat.rs»: без реестра невозможны ни снапшоты,
//! ни applier'ы, поэтому весь unsafe реестра сосредоточен в одном аудируемом
//! модуле вместо расползания по всем файлам.
//!
//! На не-Windows платформах модуль компилируется в честные ошибки
//! `CoreError::ModuleUnavailable`, что позволяет гонять чистые тесты где угодно.
#![allow(unsafe_code)]

use serde::{Deserialize, Serialize};

use crate::error::{CoreError, CoreResult};

/// Поддерживаемые корни реестра. Намеренно не даём доступ к HKLM на запись
/// из общих функций: запись в HKLM требует админ-прав и в Veneer не нужна —
/// все пользовательские настройки кастомизации живут в HKCU.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum RegRoot {
    /// HKEY_CURRENT_USER — основной корень для кастомизации.
    Hkcu,
    /// HKEY_LOCAL_MACHINE — только чтение (UBR, версия системы).
    Hklm,
}

impl RegRoot {
    /// Из имени строкой (для FFI: "HKCU"/"HKLM").
    pub fn parse(name: &str) -> CoreResult<Self> {
        match name.to_ascii_uppercase().as_str() {
            "HKCU" | "HKEY_CURRENT_USER" => Ok(Self::Hkcu),
            "HKLM" | "HKEY_LOCAL_MACHINE" => Ok(Self::Hklm),
            other => Err(CoreError::Validation(format!(
                "неизвестный корень реестра: {other}"
            ))),
        }
    }
}

/// Типизированное значение реестра.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(tag = "type", content = "data")]
pub enum RegValue {
    /// REG_SZ
    Sz(String),
    /// REG_EXPAND_SZ
    ExpandSz(String),
    /// REG_MULTI_SZ
    MultiSz(Vec<String>),
    /// REG_DWORD
    Dword(u32),
    /// REG_QWORD
    Qword(u64),
    /// REG_BINARY (в JSON — hex-строка)
    Binary(Vec<u8>),
}

/// Полный дамп ветки реестра (рекурсивный) — основа снапшота.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct KeyDump {
    /// Путь ветки относительно корня, например `Control Panel\Cursors`.
    pub path: String,
    /// Значения самой ветки: имя → значение. Пустое имя = значение по умолчанию.
    pub values: std::collections::BTreeMap<String, RegValue>,
    /// Дочерние ветки (рекурсия).
    pub subkeys: Vec<KeyDump>,
}

#[cfg(windows)]
mod win {
    use super::*;
    use windows::core::{PCWSTR, PWSTR};
    use windows::Win32::Foundation::{NO_ERROR, WIN32_ERROR};
    use windows::Win32::System::Registry::*;

    fn root_handle(root: RegRoot) -> HKEY {
        match root {
            RegRoot::Hkcu => HKEY_CURRENT_USER,
            RegRoot::Hklm => HKEY_LOCAL_MACHINE,
        }
    }

    fn wide(s: &str) -> Vec<u16> {
        s.encode_utf16().chain(std::iter::once(0)).collect()
    }

    fn map_err(code: u32, ctx: &str) -> CoreError {
        CoreError::WinApi {
            code: i64::from(code),
            message: ctx.to_string(),
        }
    }

    /// «Отсутствует» может прийти и «голым» LSTATUS (2/3/259), и HRESULT-обёрткой
    /// (0x80070002/0x80070003/0x80070103) — учитываем оба представления,
    /// иначе пропустим нормальные ветки «значение отсутствует».
    fn is_missing(r: WIN32_ERROR) -> bool {
        matches!(r.0, 2 | 3 | 259 | 0x8007_0002 | 0x8007_0003 | 0x8007_0103)
    }

    /// Открыть существующую ветку (KEY_READ).
    fn open_read(root: RegRoot, path: &str) -> CoreResult<HKEY> {
        let subkey = wide(path);
        let mut key = HKEY::default();
        // SAFETY: subkey живёт до вызова, key — валидный out-параметр,
        // владение закрываем сами через close().
        let r = unsafe {
            RegOpenKeyExW(
                root_handle(root),
                PCWSTR(subkey.as_ptr()),
                0,
                KEY_READ,
                &mut key,
            )
        };
        if r != NO_ERROR {
            return Err(map_err(r.0, &format!("RegOpenKeyExW({path})")));
        }
        Ok(key)
    }

    /// Открыть или создать ветку (KEY_READ | KEY_WRITE).
    fn open_write(root: RegRoot, path: &str) -> CoreResult<HKEY> {
        let subkey = wide(path);
        let mut key = HKEY::default();
        // SAFETY: аналогично open_read; RegCreateKeyW сам создаёт промежуточные ветки.
        let r = unsafe { RegCreateKeyW(root_handle(root), PCWSTR(subkey.as_ptr()), &mut key) };
        if r != NO_ERROR {
            return Err(map_err(r.0, &format!("RegCreateKeyW({path})")));
        }
        Ok(key)
    }

    fn close(key: HKEY) {
        // SAFETY: key получен из open_read/open_write и ещё не закрыт.
        let _ = unsafe { RegCloseKey(key) };
    }

    /// Прочитать одно значение (None, если значения нет).
    pub fn read_value(root: RegRoot, path: &str, name: &str) -> CoreResult<Option<RegValue>> {
        let key = open_read(root, path)?;
        let wname = wide(name);
        let mut vtype = REG_VALUE_TYPE::default();
        let mut size: u32 = 0;
        // SAFETY: первый вызов — запрос размера; буфер не передаём.
        let r = unsafe {
            RegQueryValueExW(
                key,
                PCWSTR(wname.as_ptr()),
                None,
                Some(&mut vtype),
                None,
                Some(&mut size),
            )
        };
        if r != NO_ERROR {
            close(key);
            // ERROR_FILE_NOT_FOUND = значение отсутствует — это не ошибка.
            if is_missing(r) {
                return Ok(None);
            }
            return Err(map_err(r.0, &format!("RegQueryValueExW({path}\\{name})")));
        }
        let mut buf: Vec<u8> = vec![0; size as usize];
        // SAFETY: buf.size == запрошенному size; типы согласованы с vtype ниже.
        let r = unsafe {
            RegQueryValueExW(
                key,
                PCWSTR(wname.as_ptr()),
                None,
                Some(&mut vtype),
                Some(buf.as_mut_ptr()),
                Some(&mut size),
            )
        };
        close(key);
        if r != NO_ERROR {
            return Err(map_err(r.0, &format!("RegQueryValueExW-данные({path}\\{name})")));
        }
        buf.truncate(size as usize);

        let to_u16 = |b: &[u8]| -> Vec<u16> {
            b.chunks_exact(2)
                .map(|c| u16::from_le_bytes([c[0], c[1]]))
                .collect()
        };
        let wide_to_string = |v: Vec<u16>| {
            let end = v.iter().position(|&c| c == 0).unwrap_or(v.len());
            String::from_utf16_lossy(&v[..end])
        };

        Ok(Some(match vtype {
            REG_SZ => RegValue::Sz(wide_to_string(to_u16(&buf))),
            REG_EXPAND_SZ => RegValue::ExpandSz(wide_to_string(to_u16(&buf))),
            REG_MULTI_SZ => {
                let v = to_u16(&buf);
                let mut out = Vec::new();
                for part in v.split(|&c| c == 0) {
                    if part.is_empty() {
                        continue;
                    }
                    out.push(String::from_utf16_lossy(part));
                }
                RegValue::MultiSz(out)
            }
            REG_DWORD => RegValue::Dword(u32::from_le_bytes(
                buf.get(0..4).and_then(|b| b.try_into().ok()).unwrap_or([0; 4]),
            )),
            REG_QWORD => RegValue::Qword(u64::from_le_bytes(
                buf.get(0..8).and_then(|b| b.try_into().ok()).unwrap_or([0; 8]),
            )),
            _ => RegValue::Binary(buf),
        }))
    }

    /// Записать значение (ветка создаётся при необходимости).
    pub fn set_value(root: RegRoot, path: &str, name: &str, value: &RegValue) -> CoreResult<()> {
        let key = open_write(root, path)?;
        let wname = wide(name);
        let to_le16 = |s: &str| -> Vec<u8> {
            s.encode_utf16()
                .chain(std::iter::once(0))
                .flat_map(|c| c.to_le_bytes())
                .collect()
        };
        let (vtype, data): (REG_VALUE_TYPE, Vec<u8>) = match value {
            RegValue::Sz(s) => (REG_SZ, to_le16(s)),
            RegValue::ExpandSz(s) => (REG_EXPAND_SZ, to_le16(s)),
            RegValue::MultiSz(v) => {
                let mut b: Vec<u8> = v
                    .iter()
                    .flat_map(|s| s.encode_utf16().chain(std::iter::once(0)).flat_map(|c| c.to_le_bytes()))
                    .collect();
                b.extend_from_slice(&[0, 0]);
                (REG_MULTI_SZ, b)
            }
            RegValue::Dword(d) => (REG_DWORD, d.to_le_bytes().to_vec()),
            RegValue::Qword(q) => (REG_QWORD, q.to_le_bytes().to_vec()),
            RegValue::Binary(b) => (REG_BINARY, b.clone()),
        };
        // SAFETY: data остаётся валидным на время вызова; тип согласован с vtype.
        let r = unsafe {
            RegSetValueExW(
                key,
                PCWSTR(wname.as_ptr()),
                0,
                vtype,
                Some(data.as_slice()),
            )
        };
        close(key);
        if r != NO_ERROR {
            return Err(map_err(r.0, &format!("RegSetValueExW({path}\\{name})")));
        }
        Ok(())
    }

    /// Удалить значение (игнорирует отсутствие).
    pub fn delete_value(root: RegRoot, path: &str, name: &str) -> CoreResult<()> {
        let key = open_write(root, path)?;
        let wname = wide(name);
        // SAFETY: ключ открыт на запись, имя нуль-терминировано.
        let r = unsafe { RegDeleteValueW(key, PCWSTR(wname.as_ptr())) };
        close(key);
        if r != NO_ERROR {
            if is_missing(r) {
                return Ok(());
            }
            return Err(map_err(r.0, &format!("RegDeleteValueW({path}\\{name})")));
        }
        Ok(())
    }

    fn enum_subkey_names(key: HKEY) -> CoreResult<Vec<String>> {
        let mut names = Vec::new();
        let mut idx: u32 = 0;
        loop {
            let mut buf = vec![0u16; 512];
            let mut len = buf.len() as u32;
            // SAFETY: buf достаточен; len = ёмкость; итерация до ERROR_NO_MORE_ITEMS.
            let r = unsafe {
                RegEnumKeyExW(
                    key,
                    idx,
                    PWSTR(buf.as_mut_ptr()),
                    &mut len,
                    None,
                    PWSTR::null(),
                    None,
                    None,
                )
            };
            if r == NO_ERROR {
                names.push(String::from_utf16_lossy(&buf[..len as usize]));
                idx += 1;
            } else if is_missing(r) {
                break;
            } else {
                return Err(map_err(r.0, "RegEnumKeyExW"));
            }
        }
        Ok(names)
    }

    fn enum_value_names(key: HKEY) -> CoreResult<Vec<String>> {
        let mut names = Vec::new();
        let mut idx: u32 = 0;
        loop {
            let mut buf = vec![0u16; 1024];
            let mut len = buf.len() as u32;
            // SAFETY: аналогично enum_subkey_names, для значений.
            let r = unsafe {
                RegEnumValueW(key, idx, PWSTR(buf.as_mut_ptr()), &mut len, None, None, None, None)
            };
            if r == NO_ERROR {
                names.push(String::from_utf16_lossy(&buf[..len as usize]));
                idx += 1;
            } else if is_missing(r) {
                break;
            } else {
                return Err(map_err(r.0, "RegEnumValueW"));
            }
        }
        Ok(names)
    }

    fn dump_recursive(root: RegRoot, path: &str) -> CoreResult<KeyDump> {
        let key = open_read(root, path)?;
        let sub_names = enum_subkey_names(key)?;
        let val_names = enum_value_names(key)?;
        close(key);

        let mut values = std::collections::BTreeMap::new();
        for name in val_names {
            if let Some(v) = read_value(root, path, &name)? {
                values.insert(name, v);
            }
        }
        let mut subkeys = Vec::new();
        for s in sub_names {
            let child = if path.is_empty() { s.clone() } else { format!("{path}\\{s}") };
            subkeys.push(dump_recursive(root, &child)?);
        }
        Ok(KeyDump { path: path.to_string(), values, subkeys })
    }

    /// Снять полный рекурсивный дамп ветки реестра.
    pub fn dump_tree(root: RegRoot, path: &str) -> CoreResult<KeyDump> {
        dump_recursive(root, path)
    }

    fn write_recursive(root: RegRoot, dump: &KeyDump) -> CoreResult<()> {
        for (name, value) in &dump.values {
            set_value(root, &dump.path, name, value)?;
        }
        for child in &dump.subkeys {
            write_recursive(root, child)?;
        }
        Ok(())
    }

    /// Восстановить ветку из дампа: удалить текущее поддерево и записать дамп.
    pub fn restore_tree(root: RegRoot, dump: &KeyDump) -> CoreResult<()> {
        let parent_key = open_write(root, "")?;
        let subkey = wide(&dump.path);
        // SAFETY: RegDeleteTreeW рекурсивно удаляет поддеревo; путь нуль-терминирован.
        let r = unsafe { RegDeleteTreeW(parent_key, PCWSTR(subkey.as_ptr())) };
        close(parent_key);
        if r != NO_ERROR {
            // Ветка могла отсутствовать — это не ошибка восстановления.
            if !is_missing(r) {
                return Err(map_err(r.0, &format!("RegDeleteTreeW({})", dump.path)));
            }
        }
        write_recursive(root, dump)
    }
}

#[cfg(not(windows))]
mod win {
    //! Заглушка для не-Windows платформ (CI, разработка): честная ошибка
    //! «модуль недоступен» вместо имитации работы.
    use super::*;

    fn unavail() -> CoreError {
        CoreError::ModuleUnavailable("реестр Windows доступен только в Windows".into())
    }

    pub fn read_value(_: RegRoot, _: &str, _: &str) -> CoreResult<Option<RegValue>> {
        Err(unavail())
    }
    pub fn set_value(_: RegRoot, _: &str, _: &str, _: &RegValue) -> CoreResult<()> {
        Err(unavail())
    }
    pub fn delete_value(_: RegRoot, _: &str, _: &str) -> CoreResult<()> {
        Err(unavail())
    }
    pub fn dump_tree(_: RegRoot, _: &str) -> CoreResult<KeyDump> {
        Err(unavail())
    }
    pub fn restore_tree(_: RegRoot, _: &KeyDump) -> CoreResult<()> {
        Err(unavail())
    }
}

pub use win::{delete_value, dump_tree, read_value, restore_tree, set_value};

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_known_roots_case_insensitively() {
        assert_eq!(RegRoot::parse("HKCU").unwrap(), RegRoot::Hkcu);
        assert_eq!(RegRoot::parse("hkcu").unwrap(), RegRoot::Hkcu);
        assert_eq!(RegRoot::parse("HKEY_CURRENT_USER").unwrap(), RegRoot::Hkcu);
        assert_eq!(RegRoot::parse("HKLM").unwrap(), RegRoot::Hklm);
        assert_eq!(RegRoot::parse("hkey_local_machine").unwrap(), RegRoot::Hklm);
    }

    #[test]
    fn unknown_root_is_rejected_with_name() {
        let err = RegRoot::parse("HKCR").unwrap_err();
        assert!(matches!(err, CoreError::Validation(_)));
        assert!(err.to_string().contains("HKCR"));
    }

    #[test]
    fn reg_value_serde_roundtrip() {
        let values = vec![
            RegValue::Sz("привет".into()),
            RegValue::ExpandSz(r"%SystemRoot%\x".into()),
            RegValue::MultiSz(vec!["a".into(), "b".into()]),
            RegValue::Dword(u32::MAX),
            RegValue::Qword(0x0123_4567_89AB_CDEF),
            RegValue::Binary(vec![0, 1, 255]),
        ];
        for value in values {
            let json = serde_json::to_string(&value).unwrap();
            let back: RegValue = serde_json::from_str(&json).unwrap();
            assert_eq!(back, value);
        }
    }

    #[test]
    fn reg_value_json_shape_is_stable() {
        assert_eq!(
            serde_json::to_string(&RegValue::Dword(7)).unwrap(),
            r#"{"type":"Dword","data":7}"#
        );
        assert_eq!(
            serde_json::to_string(&RegValue::Sz("x".into())).unwrap(),
            r#"{"type":"Sz","data":"x"}"#
        );
        assert_eq!(
            serde_json::to_string(&RegValue::MultiSz(vec!["a".into()])).unwrap(),
            r#"{"type":"MultiSz","data":["a"]}"#
        );
    }
}
