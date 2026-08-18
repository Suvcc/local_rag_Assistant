[CmdletBinding()]
param(
    [ValidateSet("Ensure", "Record", "Check")]
    [string]$Mode = "Ensure",
    [string]$ProjectRoot
)

$ErrorActionPreference = "Stop"
if (-not $ProjectRoot) {
    $ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
} else {
    $ProjectRoot = (Resolve-Path -LiteralPath $ProjectRoot).Path
}

$FrontendRoot = Join-Path $ProjectRoot "frontend"
$SourceRoot = Join-Path $FrontendRoot "src"
$PublicRoot = Join-Path $FrontendRoot "public"
$DistRoot = Join-Path $FrontendRoot "dist"
$DistIndex = Join-Path $DistRoot "index.html"
$BuildStatePath = Join-Path $DistRoot "build-state.json"
$SourceMarkers = @(
    (Join-Path $FrontendRoot "package.json"),
    (Join-Path $SourceRoot "main.tsx")
)
$FingerprintFiles = @(
    "index.html",
    "package.json",
    "package-lock.json",
    "tsconfig.json",
    "tsconfig.app.json",
    "tsconfig.node.json",
    "vite.config.ts"
)

function Test-SourceCheckout {
    $existingMarkers = @($SourceMarkers | Where-Object { Test-Path -LiteralPath $_ })
    if ($existingMarkers.Count -eq 0) {
        return $false
    }
    if ($existingMarkers.Count -ne $SourceMarkers.Count) {
        throw "Frontend source checkout is incomplete. Expected package.json and src\main.tsx."
    }
    return $true
}

function Get-FingerprintInputFiles {
    $files = [System.Collections.Generic.List[System.IO.FileInfo]]::new()
    foreach ($relativePath in $FingerprintFiles) {
        $path = Join-Path $FrontendRoot $relativePath
        if (Test-Path -LiteralPath $path) {
            $files.Add((Get-Item -LiteralPath $path))
        }
    }
    foreach ($directory in @($SourceRoot, $PublicRoot)) {
        if (Test-Path -LiteralPath $directory) {
            foreach ($file in Get-ChildItem -LiteralPath $directory -File -Recurse) {
                $files.Add($file)
            }
        }
    }
    return @($files | Sort-Object FullName -Unique)
}

function Get-FrontendFingerprint {
    $rootPrefix = $FrontendRoot.TrimEnd("\") + "\"
    $entries = foreach ($file in Get-FingerprintInputFiles) {
        if (-not $file.FullName.StartsWith($rootPrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
            throw "Fingerprint input escaped the frontend directory: $($file.FullName)"
        }
        $relativePath = $file.FullName.Substring($rootPrefix.Length).Replace("\", "/")
        $stream = [System.IO.File]::OpenRead($file.FullName)
        $fileHasher = [System.Security.Cryptography.SHA256]::Create()
        try {
            $fileHash = ([System.BitConverter]::ToString($fileHasher.ComputeHash($stream))).Replace("-", "").ToLowerInvariant()
        } finally {
            $fileHasher.Dispose()
            $stream.Dispose()
        }
        "$relativePath`:$fileHash"
    }
    if (-not $entries) {
        throw "No frontend source files were found for fingerprinting."
    }
    $bytes = [System.Text.Encoding]::UTF8.GetBytes(($entries -join "`n"))
    $sha256 = [System.Security.Cryptography.SHA256]::Create()
    try {
        return ([System.BitConverter]::ToString($sha256.ComputeHash($bytes))).Replace("-", "").ToLowerInvariant()
    } finally {
        $sha256.Dispose()
    }
}

function Get-RecordedBuildState {
    if (-not (Test-Path -LiteralPath $BuildStatePath)) {
        return $null
    }
    try {
        return Get-Content -LiteralPath $BuildStatePath -Raw -Encoding UTF8 | ConvertFrom-Json
    } catch {
        return $null
    }
}

function Test-CurrentBuild {
    param([string]$Fingerprint)
    if (-not (Test-Path -LiteralPath $DistIndex)) {
        return $false
    }
    $state = Get-RecordedBuildState
    return (
        $null -ne $state -and
        $state.schema_version -eq 1 -and
        $state.source_fingerprint -eq $Fingerprint
    )
}

function Write-BuildState {
    if (-not (Test-Path -LiteralPath $DistIndex)) {
        throw "Frontend build output is missing: $DistIndex"
    }
    New-Item -ItemType Directory -Force -Path $DistRoot | Out-Null
    $state = [ordered]@{
        schema_version = 1
        source_fingerprint = (Get-FrontendFingerprint)
        built_at_utc = [System.DateTime]::UtcNow.ToString("o")
    }
    $state | ConvertTo-Json | Set-Content -LiteralPath $BuildStatePath -Encoding UTF8
    Write-Host "Recorded frontend build state at $BuildStatePath"
}

$hasSource = Test-SourceCheckout
if (-not $hasSource) {
    if (-not (Test-Path -LiteralPath $DistIndex)) {
        throw "Packaged frontend is missing. Expected $DistIndex"
    }
    Write-Host "Using packaged frontend build."
    exit 0
}

if ($Mode -eq "Record") {
    Write-BuildState
    exit 0
}

$fingerprint = Get-FrontendFingerprint
if (Test-CurrentBuild -Fingerprint $fingerprint) {
    Write-Host "Frontend build is current."
    exit 0
}

if ($Mode -eq "Check") {
    [System.Console]::Error.WriteLine("Frontend build is missing or stale.")
    exit 2
}

$npm = Get-Command npm.cmd -ErrorAction SilentlyContinue
$vite = Join-Path $FrontendRoot "node_modules\.bin\vite.cmd"
$typescript = Join-Path $FrontendRoot "node_modules\.bin\tsc.cmd"
if (-not $npm -or -not (Test-Path -LiteralPath $vite) -or -not (Test-Path -LiteralPath $typescript)) {
    throw @"
Frontend build is missing or stale, and the local build tools are unavailable.
No packages were installed automatically. Run:
  Set-Location "$FrontendRoot"
  npm.cmd install
  npm.cmd run build
"@
}

Write-Host "Frontend build is missing or stale. Rebuilding with installed local dependencies..."
Push-Location $FrontendRoot
try {
    & $npm.Source run build
    if ($LASTEXITCODE -ne 0) {
        throw "Frontend build failed with exit code $LASTEXITCODE."
    }
} finally {
    Pop-Location
}

$updatedFingerprint = Get-FrontendFingerprint
if (-not (Test-CurrentBuild -Fingerprint $updatedFingerprint)) {
    throw "Frontend build completed without a matching build-state record."
}
Write-Host "Frontend build refreshed successfully."
