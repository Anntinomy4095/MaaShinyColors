param(
    [switch]$NoBuild,
    [switch]$ImmersiveTranslation,
    [string]$BridgeSession,
    [ValidateSet("Debug", "Release")]
    [string]$Configuration = "Debug",
    [switch]$RecordMissingText
)

$ErrorActionPreference = "Stop"
if ($RecordMissingText) { $ImmersiveTranslation = $true }

$projectRoot = Split-Path -Parent $PSScriptRoot
$projectFile = Join-Path $projectRoot "browser_host\MaaShinyColors.BrowserHost.csproj"
$executable = Join-Path $projectRoot "browser_host\bin\$Configuration\net10.0-windows\MaaShinyColors.BrowserHost.exe"
$userDataFolder = Join-Path $projectRoot "dev_assets\private\webview2-profile"

if (-not $NoBuild) {
    dotnet build $projectFile --configuration $Configuration
    if ($LASTEXITCODE -ne 0) { throw "BrowserHost build failed." }
}

if (-not (Test-Path -LiteralPath $executable)) {
    throw "BrowserHost executable does not exist: $executable"
}

$argumentList = @("--composition-game", "--enable-pipeline-input", "--enable-produce-explore",
    "--user-data-dir", "`"$userDataFolder`"")
if ($BridgeSession) {
    $argumentList += @("--bridge-session", "`"$([System.IO.Path]::GetFullPath($BridgeSession))`"")
}
if ($ImmersiveTranslation) { $argumentList += "--immersive-translation" }

$previousRecording = $env:MAASC_RECORD_MISSING
try {
    if ($RecordMissingText) { $env:MAASC_RECORD_MISSING = '1' }
    Start-Process `
        -FilePath $executable `
        -ArgumentList $argumentList `
        -WorkingDirectory $projectRoot
} finally {
    $env:MAASC_RECORD_MISSING = $previousRecording
}
