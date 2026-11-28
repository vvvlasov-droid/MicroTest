$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
py -3 -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
& .\.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --windowed --onedir --name MicroTest --icon assets/icon.ico --add-data 'assets;assets' main.py
if ($LASTEXITCODE -ne 0) { throw 'Ошибка сборки PyInstaller' }
Copy-Item README.md dist/MicroTest/README.md
Copy-Item LICENSE dist/MicroTest/LICENSE
New-Item -ItemType Directory -Force dist/MicroTest/data | Out-Null
Compress-Archive -Force -Path dist/MicroTest -DestinationPath dist/MicroTest-Windows-Portable.zip
Write-Host 'Готово: dist/MicroTest-Windows-Portable.zip. Требуется проверка на Windows 10/11 x64.'
