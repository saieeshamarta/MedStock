param(
    [ValidateSet('start','restart','stop','status','logs')]
    [string]$Action = 'start'
)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
if ($Action -eq 'logs') {
    $logFile = Join-Path $PSScriptRoot 'logs\medstock.log'
    if (-not (Test-Path -LiteralPath $logFile)) { throw 'No log exists yet. Start MedStock first.' }
    Get-Content -LiteralPath $logFile -Tail 80 -Wait
    return
}
$candidates = @(
    'C:\MedStock-venv\Scripts\python.exe',
    (Join-Path $PSScriptRoot '.venv\Scripts\python.exe')
)
$medstockPython = $null
foreach ($candidate in $candidates) {
    if (Test-Path -LiteralPath $candidate -PathType Leaf) {
        & $candidate -c 'import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 12) else 1)'
        if ($LASTEXITCODE -eq 0) { $medstockPython = $candidate; break }
    }
}
if (-not $medstockPython) {
    throw 'Your Python 3.12 MedStock environment was not found. Run INSTALL_MEDSTOCK.cmd from the extracted package.'
}
& $medstockPython -u (Join-Path $PSScriptRoot 'medstock_control.py') $Action
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
