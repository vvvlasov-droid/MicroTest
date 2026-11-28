# Windows Portable 0.1.16

Пакет собирается на Linux из официальной CPython Embedded distribution и Windows wheels. Это отдельная сборка, не кросс-компиляция PyInstaller. Приложение и банки совместимы с Ubuntu 0.1.16.

## Компоненты

- CPython Embedded 3.14.10 x64: https://www.python.org/ftp/python/3.14.10/
- PyQt6 6.10.2, Qt 6.10.2, PyQt6-sip 13.13.0.
- cryptography 46.0.5, cffi 2.1.1, pycparser 3.12.
- Нативный EXE-лаунчер из `windows/launcher.c` с иконкой и манифестом из соседних файлов. Собран MinGW GCC 13.2, GUI subsystem, Unicode WinAPI, без запроса прав администратора.

Точные URL и SHA-256 upstream архивов записаны в `UPSTREAM-MANIFEST.json` внутри Portable. SHA wheels сверяется с метаданными PyPI. Встраиваемая версия Python не использует установленный системный Python и реестр для поиска модулей: `python314._pth` ограничивает пути каталогами пакета.

## Порядок сборки

1. Установите или локально распакуйте MinGW-w64 x86_64, включая windres, GCC и заголовки. Сборочные файлы находятся в `packaging/windows/`.
2. Из корня проекта выполните:

```bash
python3 packaging/build_windows_portable.py /absolute/path/windows-build --download-only
x86_64-w64-mingw32-windres --codepage=65001 -i packaging/windows/launcher.rc -o /absolute/path/windows-build/launcher-res.o
x86_64-w64-mingw32-gcc -municode -mwindows -O2 -static-libgcc -Wl,--nxcompat,--dynamicbase -o /absolute/path/windows-build/MicroTest.exe packaging/windows/launcher.c /absolute/path/windows-build/launcher-res.o
python3 packaging/build_windows_portable.py /absolute/path/windows-build
```

Если GCC называется `x86_64-w64-mingw32-gcc-posix`, используйте это имя; при необходимости задайте его и windres через `--preprocessor`, с аргументами `-E -xc -DRC_INVOKED`.

3. Папка `/absolute/path/windows-build/stage/MicroTest` готова к проверке. Запустите `MicroTest.exe --smoke-test` для открытия заставки и основного окна с автоматическим выходом. Для полноценной проверки на Windows или в подготовленной Wine-среде используйте тесты проекта на включённом `runtime/python.exe`. Убедитесь, что `data` пуст перед упаковкой: проверочные пользователи и ключи не должны попасть в выпуск.
4. Добавьте пользовательскую инструкцию и сведения о проверках, затем создайте ZIP папки `MicroTest`. Лицензии компонентов в `runtime/LICENSE.txt`, `vendor/*.dist-info` и поставляемых каталогах лицензий сохраняются.

`packaging/build-windows.ps1` остаётся альтернативой для PyInstaller на настоящей Windows; его результат отличается структурой папок от сборки с Embedded Python.

## Статус проверки

Сборка 0.1.16 упакована для Windows x64. Под Linux прошли 37 тестов. Запуск обновлённой сборки под Windows ещё предстоит проверить.

## Исходники библиотек

Исходный код МикроТест, лаунчер и сценарии сборки находятся в сопутствующем архиве исходников. Неизменённые исходники PyQt6, sip, cryptography, cffi и pycparser доступны как source distribution на [PyPI](https://pypi.org/); исходники Qt 6.10.2 — [официальный архив Qt](https://download.qt.io/archive/qt/6.10/6.10.2/single/). Условия каждой библиотеки приведены в поставляемых лицензиях. Приложение распространяется по GPL-3.0-or-later; графика предоставлена пользователем.
