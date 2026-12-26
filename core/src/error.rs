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
