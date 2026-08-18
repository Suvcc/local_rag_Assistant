[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$Python312,
    [string]$OllamaZip,
    [string]$OllamaModelsDirectory
)

$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Bundle = Join-Path $ProjectRoot "offline-bundle"
$Wheels = Join-Path $Bundle "wheels"

New-Item -ItemType Directory -Force -Path $Wheels | Out-Null
& $Python312 -m pip download "${ProjectRoot}[dev]" --dest $Wheels
if ($LASTEXITCODE -ne 0) { throw "Python dependency download failed." }
& $Python312 -m pip wheel --no-deps $ProjectRoot --wheel-dir $Wheels
if ($LASTEXITCODE -ne 0) { throw "Application wheel build failed." }

Push-Location (Join-Path $ProjectRoot "frontend")
try {
    & npm.cmd ci
    if ($LASTEXITCODE -ne 0) { throw "Frontend dependency installation failed." }
    & npm.cmd run build
    if ($LASTEXITCODE -ne 0) { throw "Frontend build failed." }
} finally {
    Pop-Location
}

$FrontendBuild = Join-Path $PSScriptRoot "frontend-build.ps1"
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $FrontendBuild -Mode Check -ProjectRoot $ProjectRoot
if ($LASTEXITCODE -ne 0) { throw "Frontend build-state validation failed." }

$ProjectFiles = Join-Path $Bundle "project"
New-Item -ItemType Directory -Force -Path $ProjectFiles | Out-Null
Copy-Item -Recurse -Force (Join-Path $ProjectRoot "backend") $ProjectFiles
New-Item -ItemType Directory -Force -Path (Join-Path $ProjectFiles "frontend") | Out-Null
Copy-Item -Recurse -Force (Join-Path $ProjectRoot "frontend\dist") (Join-Path $ProjectFiles "frontend\dist")
Copy-Item -Recurse -Force (Join-Path $ProjectRoot "scripts") $ProjectFiles
Copy-Item -Recurse -Force (Join-Path $ProjectRoot "eval") $ProjectFiles
Copy-Item -Recurse -Force (Join-Path $ProjectRoot "config") $ProjectFiles
Copy-Item -Force (Join-Path $ProjectRoot "pyproject.toml") $ProjectFiles
Copy-Item -Force (Join-Path $ProjectRoot ".env.example") $ProjectFiles

if ($OllamaZip) { Copy-Item -Force -LiteralPath $OllamaZip (Join-Path $Bundle "ollama-windows-amd64.zip") }
if ($OllamaModelsDirectory) { Copy-Item -Recurse -Force -LiteralPath $OllamaModelsDirectory (Join-Path $Bundle "ollama-models") }

Get-ChildItem -File -Recurse $Bundle | Get-FileHash -Algorithm SHA256 |
    Select-Object Hash, Path | ConvertTo-Json | Set-Content -Encoding UTF8 (Join-Path $Bundle "sha256-manifest.json")
Write-Host "Offline bundle prepared at $Bundle"
