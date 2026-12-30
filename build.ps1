# Builds dist\TradingBot.exe, one file that needs no Python. Needs: python -m pip install pyinstaller
param([string]$PyInstaller = 'pyinstaller', [string]$Work = (Join-Path $env:TEMP 'trading-bot-build'))
$here = $PSScriptRoot
& $PyInstaller --noconfirm --clean --onefile --windowed --name TradingBot --log-level WARN `
    --icon "$here\icon.ico" --version-file "$here\version.txt" --add-data "$here\icon.ico;." --add-data "$here\config.json;." --add-data "$here\LICENSE;." `
    --distpath "$here\dist" --workpath $Work --specpath $Work "$here\overlay.py"
if ($LASTEXITCODE) { throw 'build failed' }
Get-FileHash "$here\dist\TradingBot.exe" -Algorithm SHA256 | Format-List
