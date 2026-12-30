//! Типизированные ошибки ядра. На границе FFI (см. `ffi.rs`) каждый вариант
//! маппится в отдельное Python-исключение; `anyhow` на границе FFI запрещён.

/// Единый тип ошибок ядра.
#[derive(Debug, thiserror::Error)]
pub enum CoreError {
    /// Ошибка реестра Windows (код LSTATUS + пояснение).
    #[error("реестр: {message} (код {code})")]
    Registry {
        /// Код возврата WinAPI/LSTATUS.
        code: i64,
        /// Человекочитаемое пояснение.
        message: String,
    },

    /// Ошибка WinAPI вне реестра.
    #[error("WinAPI: {message} (код {code})")]
    WinApi {
        /// GetLastError / HRESULT.
        code: i64,
        /// Пояснение.
        message: String,
    },

    /// Файловая операция (копирование, снапшот-бэкап, каталог).
    #[error("файловая операция: {0}")]
    Io(#[from] std::io::Error),

    /// Сериализация/десериализация JSON снапшота.
    #[error("сериализация снапшота: {0}")]
    Serde(#[from] serde_json::Error),

    /// Несовместимость контента с текущей системой (жёсткий запрет применения).
    #[error("несовместимость: {0}")]
    Compat(String),

    /// Честная деградация (правило 7): модуль не реализован в этой сборке.
    /// UI обязан показать причину пользователю, а не имитировать успех.
    #[error("модуль недоступен в этой сборке: {0}")]
    ModuleUnavailable(String),

    /// Ошибка валидации входных данных от оболочки (пакет, архив, пути).
    #[error("некорректные данные: {0}")]
    Validation(String),

    /// Паника Rust перехвачена catch_unwind на границе FFI.
    /// Интерпретатор Python не должен падать никогда.
    #[error("внутренняя паника ядра перехвачена: {0}")]
    Panic(String),
}

/// Результат функций ядра.
pub type CoreResult<T> = Result<T, CoreError>;

/// Преобразование `windows::core::Error` в [`CoreError::WinApi`].
#[cfg(windows)]
pub fn from_win(e: windows::core::Error, ctx: &str) -> CoreError {
    CoreError::WinApi {
        code: e.code().0 as i64,
        message: format!("{ctx}: {e}"),
    }
}

/// Преобразование LSTATUS (i32 из функций реестра старого стиля) в ошибку.
pub fn from_lstatus(code: i32, ctx: &str) -> CoreError {
    CoreError::Registry {
        code: i64::from(code),
        message: ctx.to_string(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn display_formats_all_variants() {
        assert_eq!(
            CoreError::Registry { code: 5, message: "RegOpenKeyExW(x)".into() }.to_string(),
            "реестр: RegOpenKeyExW(x) (код 5)"
        );
        assert_eq!(
            CoreError::WinApi { code: -1, message: "ctx".into() }.to_string(),
            "WinAPI: ctx (код -1)"
        );
        assert_eq!(
            CoreError::Compat("новее".into()).to_string(),
            "несовместимость: новее"
        );
        assert_eq!(
            CoreError::ModuleUnavailable("нет".into()).to_string(),
            "модуль недоступен в этой сборке: нет"
        );
        assert_eq!(
            CoreError::Validation("путь".into()).to_string(),
            "некорректные данные: путь"
        );
        assert_eq!(
            CoreError::Panic("бум".into()).to_string(),
            "внутренняя паника ядра перехвачена: бум"
        );
    }

    #[test]
    fn from_lstatus_preserves_code_and_context() {
        let err = from_lstatus(2, "RegOpenKeyExW(HKCU\\x)");
        match err {
            CoreError::Registry { code, message } => {
                assert_eq!(code, 2);
                assert_eq!(message, "RegOpenKeyExW(HKCU\\x)");
            }
            other => panic!("ожидался Registry, получено {other:?}"),
        }
    }

    #[test]
    fn io_and_serde_errors_convert_via_from() {
        let io = std::io::Error::new(std::io::ErrorKind::NotFound, "нет файла");
        let err: CoreError = io.into();
        assert!(matches!(err, CoreError::Io(_)));
        assert!(err.to_string().starts_with("файловая операция: "));

        let serde_err = serde_json::from_str::<serde_json::Value>("{").unwrap_err();
        let err: CoreError = serde_err.into();
        assert!(matches!(err, CoreError::Serde(_)));
        assert!(err.to_string().starts_with("сериализация снапшота: "));
    }
}
