# Модуль тем (.msstyles): что реализовано, что нет и почему

## Обязательная часть (а) — реализована полностью

Штатные `.theme`-файлы. Формат `.theme` — это INI с секциями:

```ini
[VisualStyles]
Path=%SystemRoot%\resources\themes\Custom\style.msstyles
[Control Panel\Desktop]
Wallpaper=..\Wallpapers\dark.jpg
[Control Panel\Colors]
ActiveTitle=10 20 30
[AppEvents]
...
```

Veneer (`core/src/applier/themes.rs`):

1. парсит INI собственным чистым парсером (BOM, CRLF, комментарии — учтены, тесты есть);
2. устанавливает файлы темы в `%SystemRoot%\Resources\Themes` (честная ошибка при нехватке
   прав администратора — WRP/владение не трогаем);
3. применяет секции **своими средствами**: обои → `applier::wallpaper`
   (SystemParametersInfo SPI_SETDESKWALLPAPER), цвета схемы → запись
   `HKCU\Control Panel\Colors` со снапшотом ветки, штатный визуальный стиль
   (aero/aerolite) — фиксируется в отчёте;
4. до применения — снапшот веток `Control Panel\Colors` и `Control Panel\Desktop`
   (правило 2), откат — восстановлением снапшота.

Неудача применения → возврат к дефолтной aero-схеме тем же механизмом + сообщение в UI.

## Опциональная часть (б) — сторонние неподписанные .msstyles: реализовано через хук темы

### Как это решают открытые проекты (изучено по SecureUxTheme, LGPL-2.1)

Штатный механизм Windows принимает только `.msstyles`, подписанные Microsoft. Открытые
проекты обходят это двумя способами:

1. **ApplyFromMemory (SecureUxTheme)** — внедрение кода в процесс `explorer.exe`, перехват
   `uxtheme!OpenThemeData`/`SetWindowTheme` и подмена возвращаемого стиля на загруженный из
   памяти неподписанный файл. Проверка подписи при этом просто не выполняется, потому что
   код идёт в обход штатного пути загрузки.
2. **Патч uxtheme.dll на диске** — бинарная модификация проверки подписи
   (`VerifyThemeVersion`/`IsThemeSignatureValid`), после чего проводник принимает любые стили.

Оба подхода документированы в исходниках SecureUxTheme (LGPL-2.1) — его форк v4 и есть
основа `native/` в этом репозитории (см. `native/README.md`), с сохранением лицензии.

### Что реализовано в Veneer (`core/src/theme_hook.rs`)

Взят **первый** подход в форме, которую использует апстрим SecureUxTheme v4: код грузится
не в `explorer.exe` из нашей оболочки, а один раз в `winlogon.exe` штатным механизмом
Windows Application Verifier. Это не модификация файлов на диске и не чужая инъекция:

* `VeneerThemeHook.dll` — копируется в `%SystemRoot%\System32` и `%SystemRoot%\SysWOW64`,
  прописывается в `VerifierDlls` ветки IFEO `winlogon.exe` плюс
  `GlobalFlag = FLG_APPLICATION_VERIFIER (0x100)`. Загрузчик Windows сам поднимает DLL
  в процессе входа в систему; DLL снимает контроль подписи стилей для сессии.
* `VeneerThemeProxy.dll` — подменяет `InProcServer32` двух CLSID-ключей
  (`{9324DA94-…}` `IThemeManager2` и `{c04b329e-…}`), для x64 и WOW64; форвардит в
  `themeui.dll` и грузит хук в 32-битных процессах.
* сам стиль применяется **штатным COM-интерфейсом** `IThemeManager2::AddAndSelectTheme`,
  т.е. систему меняет её же код, а не наша DLL.
* неподписанному файлу дописывается 16-байтный трейлер подписи
  `{Magic 0x84692426, SignatureOffset 128, FileSize}` — без него Windows откажет ещё
  до хука; трейлер пишется через снапшот файла прямо в `apply_msstyles`.
* порядок `apply_msstyles`: валидация (`is_pe_image`, расширение `.msstyles`) → проверка
  статуса хука **до любых изменений** → трейлер подписи → `AddAndSelectTheme`.

Хук — opt-in: устанавливается только по явному согласию в диалоге применения
(`ApplyDialog._ensure_theme_hook`: вопрос «Установить хук темы сейчас?», нужны права
администратора), снимает снапшот реестра и файлов до первого изменения (`install_hook`),
после установки требует перезагрузки. До перезагрузки статус `dll_installed` +
`ifeo_configured`, но `loaded = false` — UI честно говорит «перезагрузите и примените
ещё раз», а не делает вид, что применил. Снятие — восстановлением того же снапшота
(`uninstall_hook`).

Чужие DLL в `VerifierDlls` (другой хук темы, например апстрим `SecureUxTheme4.dll`)
не затираются молча: попадают в `foreign_verifiers` и показываются в вопросе отдельной
строкой (`HOOK_FOREIGN_NOTE`), замена — только с явного согласия, прежнее значение
сохраняется в снапшоте.

### Честная деградация (правило 7)

* Если права администратора не получены или DLL не найдены — `install_hook` возвращает
  ошибку, диалог показывает её текст (`HOOK_INSTALL_FAILED_TEXT`), успех не имитируется.
* Если хук не загружен — `apply_msstyles` возвращает `CoreError::ModuleUnavailable` с
  инструкцией (установить хук и перезагрузиться); `unsigned_msstyles_message()` — та же
  фраза для UI.
* Статус хука — `get_theme_hook_status()` (`HookStatus`: `loaded`, `dll_installed`,
  `dll_paths`, `ifeo_configured`, `verifier_dlls`, `foreign_verifiers`,
  `proxy_keys_configured/total`).

Лицензия: нативные DLL — производная SecureUxTheme 4.0.0 под **LGPL-2.1**
(`native/COPYING.LGPL-2.1`), исходники — в `native/`. Python/Rust-код Veneer остаётся
под MIT; LGPL-код не линкуется статически.
