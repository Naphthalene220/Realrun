param(
    [string]$SdkDirectory = "",
    [string]$AndroidHome = "",
    [string]$AvdName = "RealRun_Android15",
    [string]$Serial = "",
    [ValidateSet("auto", "host", "swiftshader")]
    [string]$Gpu = "auto",
    [string]$PythonPath = ""
)

$ErrorActionPreference = "Stop"
$versionText = Get-Content -LiteralPath (Join-Path $PSScriptRoot "app_info.py") -Raw
$versionMatch = [regex]::Match($versionText, 'APP_VERSION\s*=\s*"(\d+\.\d+\.\d+)"')
if (-not $versionMatch.Success) { throw "Cannot read the project version." }
$version = $versionMatch.Groups[1].Value
$worker = Join-Path $PSScriptRoot "dist\v$version\iOSRealRun\iOSRealRun-worker.exe"
$installed = Join-Path $env:LOCALAPPDATA "Programs\iOSRealRun\iOSRealRun-worker.exe"
if ((Test-Path -LiteralPath $installed) -and (Get-Item -LiteralPath $installed).VersionInfo.ProductVersion -eq $version) {
    $worker = $installed
}
if (-not $SdkDirectory) {
    $preferences = if ($env:IOSREALRUN_DATA_DIR) { $env:IOSREALRUN_DATA_DIR } else { Join-Path $env:LOCALAPPDATA 'iOSRealRun' }
    $managedSdk = Join-Path $preferences 'Android\Sdk'
    if (Test-Path -LiteralPath (Join-Path $managedSdk '.realrun-android-35')) {
        $SdkDirectory = $managedSdk
    }
}
$arguments = @("--backend", "android", "--start-emulator", "--headless", "--managed", "--avd", $AvdName, "--gpu", $Gpu)
if ($SdkDirectory) { $arguments += @("--sdk", $SdkDirectory) }
if ($AndroidHome) { $arguments += @("--android-home", $AndroidHome) }
if ($Serial) { $arguments += @("--serial", $Serial) }

# The worker manages SDK discovery, AVD creation, reuse, and display settings for both entry points.
Write-Host "Connecting to $AvdName without a window. No route will be started."
if (-not $PythonPath -and (Test-Path -LiteralPath $worker)) {
    & $worker @arguments
} else {
    if (-not $PythonPath) { $PythonPath = Join-Path $PSScriptRoot "venv\Scripts\python.exe" }
    if (-not (Test-Path -LiteralPath $PythonPath)) { throw "Build RealRun or supply -PythonPath." }
    & $PythonPath (Join-Path $PSScriptRoot "worker.py") @arguments
}
exit $LASTEXITCODE
