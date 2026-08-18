[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$Python312
)

$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$WheelDirectory = Join-Path $ProjectRoot "wheels"
if (-not (Test-Path -LiteralPath $WheelDirectory)) {
    $WheelDirectory = Join-Path (Split-Path $ProjectRoot -Parent) "wheels"
}
if (-not (Test-Path -LiteralPath $WheelDirectory)) { throw "Offline wheels directory not found." }

& $Python312 -m venv (Join-Path $ProjectRoot ".venv")
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$AppWheel = Get-ChildItem -LiteralPath $WheelDirectory -Filter "local_rag_assistant-*.whl" |
    Select-Object -First 1
if (-not $AppWheel) { throw "Application wheel not found in offline bundle." }
& $Python -m pip install --no-index --find-links $WheelDirectory $AppWheel.FullName
if ($LASTEXITCODE -ne 0) { throw "Offline Python installation failed." }
if (-not (Test-Path -LiteralPath (Join-Path $ProjectRoot ".env"))) {
    Copy-Item -Force (Join-Path $ProjectRoot ".env.example") (Join-Path $ProjectRoot ".env")
}
foreach ($Name in @("app", "models", "prompts")) {
    $LocalConfig = Join-Path $ProjectRoot "config\$Name.toml"
    if (-not (Test-Path -LiteralPath $LocalConfig)) {
        Copy-Item -Force (Join-Path $ProjectRoot "config\$Name.example.toml") $LocalConfig
    }
}
Write-Host "Installation complete. Configure config\models.toml, then run scripts\start.ps1."
