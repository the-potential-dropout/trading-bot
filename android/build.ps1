# Builds dist\TradingBot.apk with the Android SDK tools alone (no Gradle). -TestOnly stops after compiling.
param([string]$Sdk = "$env:LOCALAPPDATA\Android\Sdk", [string]$Jdk = 'C:\Program Files\Android\Android Studio\jbr',
      [string]$Keys = "$env:USERPROFILE\Trading Bot Keys", [string]$Work = "$env:TEMP\trading-bot-apk", [switch]$TestOnly)
$ErrorActionPreference = 'Stop'
$env:JAVA_HOME = $Jdk
$tools, $platform = "$Sdk\build-tools\36.1.0", "$Sdk\platforms\android-35\android.jar"
function Invoke-Tool { $exe, $rest = $args; & $exe @rest; if ($LASTEXITCODE) { throw "$exe failed" } }
if (Test-Path $Work) { Remove-Item -Recurse -Force $Work }
New-Item -ItemType Directory -Force "$Work\gen", "$Work\classes", "$Work\dex", "$PSScriptRoot\..\dist" | Out-Null
Invoke-Tool "$tools\aapt2.exe" compile --dir "$PSScriptRoot\res" -o "$Work\res.zip"
Invoke-Tool "$tools\aapt2.exe" link -I $platform --manifest "$PSScriptRoot\AndroidManifest.xml" --java "$Work\gen" -o "$Work\base.apk" `
    --min-sdk-version 26 --target-sdk-version 34 --version-code 1 --version-name 1.1.0 "$Work\res.zip"
$src = @(Get-ChildItem -Recurse "$PSScriptRoot\src", "$Work\gen" -Filter *.java | ForEach-Object FullName)
Invoke-Tool "$Jdk\bin\javac.exe" -nowarn '-Xlint:-options' -source 17 -target 17 -encoding UTF-8 -classpath $platform -d "$Work\classes" @src
if ($TestOnly) { return }
$classes = @(Get-ChildItem -Recurse "$Work\classes" -Filter *.class | ForEach-Object FullName)
Invoke-Tool "$tools\d8.bat" --release --min-api 26 --lib $platform --output "$Work\dex" @classes
Push-Location "$Work\dex"
try { Invoke-Tool "$tools\aapt.exe" add "$Work\base.apk" classes.dex | Out-Null } finally { Pop-Location }
Invoke-Tool "$tools\zipalign.exe" -f 4 "$Work\base.apk" "$Work\aligned.apk"

# Updates install only if signed with the same key, so it is kept outside the project and never published.
$store, $pass = "$Keys\tradingbot.keystore", "$Keys\password.txt"
if (-not (Test-Path $store)) {
    New-Item -ItemType Directory -Force $Keys | Out-Null
    $bytes = New-Object byte[] 24; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    [IO.File]::WriteAllText($pass, [BitConverter]::ToString($bytes).Replace('-', ''))
    $ErrorActionPreference = 'Continue'  # keytool reports progress on stderr
    & "$Jdk\bin\keytool.exe" -genkeypair -keystore $store -storepass:file $pass -alias bot -keyalg RSA -keysize 3072 -validity 12000 -dname 'CN=trading-bot' 2>$null
    $ErrorActionPreference = 'Stop'
    if (-not (Test-Path $store)) { throw 'could not create the signing key' }
}
$apk = "$PSScriptRoot\..\dist\TradingBot.apk"
Invoke-Tool "$tools\apksigner.bat" sign --ks $store --ks-pass "file:$pass" --out $apk "$Work\aligned.apk"
Invoke-Tool "$tools\apksigner.bat" verify --verbose $apk | Select-String 'Verifie|v2|v3'
Remove-Item "$apk.idsig" -ErrorAction SilentlyContinue
Get-FileHash $apk -Algorithm SHA256 | Format-List
