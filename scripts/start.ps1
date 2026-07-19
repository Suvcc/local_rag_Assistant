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

$Ollama = Get-Command ollama.exe -ErrorAction SilentlyContinue
if (-not $Ollama) {
    throw "Ollama is not installed or not on PATH."
}

$Models = & $Ollama.Source list
if ($LASTEXITCODE -ne 0) {
    throw "Ollama is not running. Start the local Ollama service first."
}

$ResolvedConfigJson = & $Python -m backend.app.cli config
if ($LASTEXITCODE -ne 0) {
    throw "Application configuration could not be loaded. Check the .env file."
}
$ResolvedConfig = $ResolvedConfigJson | ConvertFrom-Json
$RequiredModels = @($ResolvedConfig.llm_model, $ResolvedConfig.embedding_model)
foreach ($Model in $RequiredModels) {
    if ($Models -notmatch [regex]::Escape($Model)) {
        throw "Required local model '$Model' is missing. Import it before starting offline."
    }
}

$env:RAG_HOST = "127.0.0.1"
$env:RAG_PORT = $Port.ToString()
if (-not $NoBrowser) {
    Start-Process "http://127.0.0.1:$Port"
}
& $Python -m uvicorn backend.app.main:create_app --factory --host 127.0.0.1 --port $Port
