param([string]$Target = 'C:\Hackathon\MedStock')
$ErrorActionPreference = 'Stop'
$source = [IO.Path]::GetFullPath($PSScriptRoot).TrimEnd('\')
$destination = [IO.Path]::GetFullPath($Target).TrimEnd('\')

if (-not (Test-Path -LiteralPath (Join-Path $destination '.env') -PathType Leaf)) {
    throw "Your saved identity configuration (.env) was not found in $destination. This installer will not create a replacement identity. Use -Target to select the existing project folder."
}

$candidates = @(
    'C:\MedStock-venv\Scripts\python.exe',
    (Join-Path $destination '.venv\Scripts\python.exe'),
    (Join-Path $source '.venv\Scripts\python.exe')
)
$medstockPython = $null
foreach ($candidate in $candidates) {
    if (Test-Path -LiteralPath $candidate -PathType Leaf) {
        & $candidate -c 'import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 12) else 1)'
        if ($LASTEXITCODE -eq 0) { $medstockPython = $candidate; break }
    }
}
if (-not $medstockPython) {
    throw 'The existing Python 3.12 environment could not be found. Expected C:\MedStock-venv\Scripts\python.exe or the project .venv. No existing files have been changed.'
}
Write-Host "Installing the corrected MedStock project into $destination"
Write-Host 'Your existing identity, database and private keys will be kept.'

& $medstockPython (Join-Path $source 'medstock_control.py') validate-bundle --project $source
if ($LASTEXITCODE -ne 0) { throw 'The incoming package failed validation. Existing agents and files were left unchanged.' }

# Process inspection is intentionally narrower than stopping all Python programs.
& $medstockPython -c "import importlib.util; raise SystemExit(0 if importlib.util.find_spec('psutil') else 1)"
if ($LASTEXITCODE -ne 0) {
    $processRequirement = Get-Content -LiteralPath (Join-Path $source 'requirements.txt') | Where-Object { $_ -match '^psutil(==|>=)' } | Select-Object -First 1
    if (-not $processRequirement) { throw 'The package is missing its process inspection dependency declaration.' }
    & $medstockPython -m pip install --disable-pip-version-check $processRequirement
    if ($LASTEXITCODE -ne 0) { throw 'Could not install the process inspection dependency. Existing files and agents were left unchanged.' }
}

& $medstockPython (Join-Path $source 'medstock_control.py') stop --project $destination
if ($LASTEXITCODE -ne 0) { throw 'An old MedStock agent could not be stopped. No source files have been replaced.' }

if ($source -ne $destination) {
    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss-fff'
    $backup = Join-Path $destination "backups\source-$stamp"
    $files = Get-Content -LiteralPath (Join-Path $source 'package-files.txt') | Where-Object { $_.Trim() -and -not $_.StartsWith('#') }
    foreach ($relative in $files) {
        $relative = $relative.Trim()
        $incoming = Join-Path $source $relative
        $targetFile = Join-Path $destination $relative
        $resolvedTarget = [IO.Path]::GetFullPath($targetFile)
        if (-not $resolvedTarget.StartsWith($destination + '\', [StringComparison]::OrdinalIgnoreCase)) {
            throw 'The package contains an invalid target path.'
        }
        if (Test-Path -LiteralPath $targetFile -PathType Leaf) {
            $backupFile = Join-Path $backup $relative
            New-Item -ItemType Directory -Path (Split-Path -Parent $backupFile) -Force | Out-Null
            Copy-Item -LiteralPath $targetFile -Destination $backupFile -Force
        }
        New-Item -ItemType Directory -Path (Split-Path -Parent $targetFile) -Force | Out-Null
        Copy-Item -LiteralPath $incoming -Destination $targetFile -Force
    }
    Write-Host "Previous matching source files backed up to $backup"
} else {
    Write-Host 'The package is already in the project folder; checking it in place.'
}

Set-Location -LiteralPath $destination
& $medstockPython (Join-Path $destination 'medstock_control.py') check-deps
if ($LASTEXITCODE -ne 0) {
    Write-Host 'Installing the versions included with this release into your existing environment...'
    & $medstockPython -m pip install --disable-pip-version-check -r (Join-Path $destination 'requirements.txt')
    if ($LASTEXITCODE -ne 0) { throw 'Package installation failed. Your .env and database have been preserved. Run this installer again when the connection is available.' }
}

Write-Host ''
Write-Host 'Installation complete. Starting all six agents in this window.'
& $medstockPython -u (Join-Path $destination 'medstock_control.py') start
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
