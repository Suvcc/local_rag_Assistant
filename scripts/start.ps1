[CmdletBinding()]
param(
    [int]$Port = 8000,
    [switch]$NoBrowser
)

$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
Set-Location -LiteralPath $ProjectRoot

if (-not (Test-Path -LiteralPath $Python)) {
    throw "Python environment not found. Run scripts\install-offline.ps1 or create .venv with Python 3.12."
}

$FrontendBuild = Join-Path $PSScriptRoot "frontend-build.ps1"
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $FrontendBuild -Mode Ensure -ProjectRoot $ProjectRoot
if ($LASTEXITCODE -ne 0) {
    throw "Frontend validation failed."
}

$ResolvedConfigJson = & $Python -m backend.app.cli config
if ($LASTEXITCODE -ne 0) {
    throw "Application configuration could not be loaded. Check the .env file."
}
$ResolvedConfig = $ResolvedConfigJson | ConvertFrom-Json
$ModelConfigs = @($ResolvedConfig.models.generation, $ResolvedConfig.models.embedding)
$OllamaConfigs = @($ModelConfigs | Where-Object { $_.provider -eq "ollama" })
$Ollama = Get-Command ollama.exe -ErrorAction SilentlyContinue

if ($OllamaConfigs.Count -gt 0 -and -not $Ollama) {
    Write-Warning "Ollama is not installed or not on PATH. The backend will start, but indexing and chat will remain unavailable."
} elseif ($OllamaConfigs.Count -gt 0) {
    $Models = & $Ollama.Source list
    if ($LASTEXITCODE -ne 0) {
        Write-Warning "Ollama is not responding. The backend will start; start Ollama before uploading or asking questions."
    } else {
        foreach ($Model in @($OllamaConfigs.model | Select-Object -Unique)) {
            if ($Models -notmatch [regex]::Escape($Model)) {
                Write-Warning "Configured model '$Model' was not found by Ollama. The backend will still start."
            }
        }
    }
}

if (-not $NoBrowser) {
    Start-Process "http://127.0.0.1:$Port"
}
& $Python -m uvicorn backend.app.main:create_app --factory --host 127.0.0.1 --port $Port
