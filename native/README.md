# native/ — theme hook и proxy DLL для Veneer

В этой папке лежат две нативные DLL, которые дают Veneer возможность применять
сторонние (неподписанные) файлы `.msstyles`:

| DLL | Куда ставится | Что делает |
| --- | --- | --- |
| `VeneerThemeHook.dll` | `%SystemRoot%\System32` + `%SystemRoot%\SysWOW64` | грузится в `winlogon.exe` как verifier DLL, снимает проверку подписи темы в `themeui.dll` / `themeservice.dll` / `uxinit.dll` / `uxtheme.dll` |
| `VeneerThemeProxy.dll` | `%SystemRoot%\System32` + `%SystemRoot%\SysWOW64` | прокси-объект темы для CLSID `{9324DA94-...}` / `{c04b329e-...}`, грузит хук и форвардит `themeui.dll` |

Всё содержимое папки — производная работа от **SecureUxTheme 4.0.0**
(<https://github.com/namazso/SecureUxTheme>), автор namazso, лицензия
**LGPL-2.1** (текст — `COPYING.LGPL-2.1`).

## Что именно изменено относительно апстрима 4.0.0

Смысл кода, хуки и алгоритмы — без изменений. Правки только косметические и
для интеграции:

1. **Имена файлов/целей сборки.** `SecureUxTheme.dll` → `VeneerThemeHook.dll`,
   `ThemeUiProxy.dll` → `VeneerThemeProxy.dll`.
2. **Заголовки.** Вместо `SecureUxTheme - A secure boot compatible in-memory
   UxTheme patcher` в шапке каждого файла — `VeneerThemeHook - theme signature
   hook of Veneer` и строка `Modified 2026 for Veneer: see native/README.md`.
   Авторское право namazso и текст LGPL сохранены.
3. **Имя события загрузки.** `SecureUxTheme_Loaded` → `VeneerThemeHook_Loaded`
   (`chores.cpp`, `SignalLoaded`), чтобы Veneer не путал нас с апстримом.
4. **Префикс отладочного вывода.** `[SecureUxTheme]` → `[VeneerThemeHook]` в
   `pch.h` (`DebugPrint`).
5. **CLSID-ключи прокси.** `SetThemeUiProxyKeys` в `chores.cpp` пишет
   `%SystemRoot%\system32\VeneerThemeProxy.dll` вместо `ThemeUiProxy.dll`.

Ничего не выпиливалось: `avrf.cpp`, `hooks.cpp`, `chores.cpp`, `verifier.h`
отличаются от апстрима только этими строками (проверяется `Compare-Object`).

`theme-proxy/dll.cpp` — тот же приём, что `ThemeUiProxy` в апстриме, с
переименованным целевым модулем.

## phnt

`phnt/` — заголовки Process Hacker Native API, коммит
`fc1f96ee976635f51faa89896d1d805eb0586350`, лицензия MIT (`phnt/LICENSE`),
вендорены как есть, без правок. Сами заголовки в сборку не входят — только
`.h`.

## Сборка (только Windows, MSVC x64 + x86)

Тулчейн: Visual Studio 2022+ (`VsDevCmd.bat`), Windows SDK 10.0.26100+.
`cmake`/`ninja` не нужны — сборка руками через `cl`/`lib`/`link`.

### 1. Импорт-либы для «лишних» экспортов ntdll

Код хука вызывает `_vsnwprintf`, `swprintf_s`, `wcslen` и т.п., которые на
самом деле экспортируются из `ntdll.dll`, но отсутствуют в `ntdll.lib` из SDK.
`build/ntdll-extra.def` объявляет их, либы генерируются один раз:

```bat
call "<VS>\Common7\Tools\VsDevCmd.bat" -arch=x64 -no_logo
lib /def:build\ntdll-extra.def /machine:x64 /out:build\ntdll-extra.lib

call "<VS>\Common7\Tools\VsDevCmd.bat" -arch=x86 -no_logo
lib /def:build\ntdll-extra.def /machine:x86 /out:build\ntdll-extra-x86.lib
```

### 2. Хук (x64 и x86)

`/FI` с относительным путём не работает — передавать абсолютный путь к
`pch.h`. `/GS- /Oy- /wd4201 /wd4471 /wd4324` нужны, чтобы код апстрима собрался
под `/W4 /WX` без CRT.

```bat
call "<VS>\Common7\Tools\VsDevCmd.bat" -arch=x64 -no_logo
cd native
cl /nologo /c /std:c++20 /MT /utf-8 /W4 /WX /wd4201 /wd4471 /wd4324 /GS- /Oy- ^
   /DUNICODE /D_UNICODE /I phnt /FI "<abs>\native\theme-hook\pch.h" ^
   /Fobuild\x64\ theme-hook\avrf.cpp theme-hook\hooks.cpp theme-hook\chores.cpp
link /nologo /DLL /OPT:REF /OPT:ICF=10 /NOENTRY /OUT:build\x64\VeneerThemeHook.dll ^
   build\x64\*.obj ntdll.lib build\ntdll-extra.lib
```

Для x86 — то же с `-arch=x86`, `build\x86\`, `ntdll-extra-x86.lib` (и x86-й
`ntdll.lib` из SDK берётся сам по арх-окружению).

### 3. Прокси (x64 и x86)

`pch.h` прокси не включает, `/Oy-` тоже не нужен.

```bat
cl /nologo /c /std:c++20 /MT /utf-8 /W4 /WX /wd4201 /wd4471 /wd4324 /GS- ^
   /DUNICODE /D_UNICODE /I phnt ^
   /Fobuild\proxy-x64\ theme-proxy\dll.cpp
link /nologo /DLL /OPT:REF /OPT:ICF=10 /NOENTRY ^
   /OUT:build\proxy-x64\VeneerThemeProxy.dll ^
   build\proxy-x64\*.obj ntdll.lib build\ntdll-extra.lib
```

### Результат

```
native/build/x64/VeneerThemeHook.dll
native/build/x86/VeneerThemeHook.dll
native/build/proxy-x64/VeneerThemeProxy.dll
native/build/proxy-x86/VeneerThemeProxy.dll
```

`native/build/` в `.gitignore` — артефакты не коммитятся. Rust-крейт
`theme_hook` при установке берёт DLL из `native/build/...` (либо из
`%ProgramFiles%\Veneer\native\...` у собранного дистрибутива).

## Лицензия и заменяемость

Нативные DLL — LGPL-2.1. Чтобы соблюсти LGPL, Veneer:

* публикует полный исходник этой папки (в т.ч. для скачанного бинарника —
  ссылка на репозиторий в дистрибутиве);
* не статически линкует LGPL-код в наш MIT-код (Rust/Python): DLL лежат
  отдельными файлами в `System32` и могут быть заменены пользователем на
  собственную сборку из этих исходников.

Если правишь `.cpp` — пересобирай **обе** архитектуры и **обе** DLL: хук
грузится и в 64-битный `winlogon.exe`, и в 32-битные процессы через WOW64-
прокси.
