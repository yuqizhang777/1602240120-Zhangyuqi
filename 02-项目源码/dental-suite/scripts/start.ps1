$ErrorActionPreference = 'Stop'
# Some host applications inherit a restricted PATHEXT (for example .CPL).
# Restore executable discovery only for this launch process, never machine settings.
$machineExtensions = [Environment]::GetEnvironmentVariable('PATHEXT', 'Machine')
$env:PATHEXT = if ($machineExtensions) { $machineExtensions } else { '.COM;.EXE;.BAT;.CMD' }
$root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $root
$port = if ($env:SUITE_PORT) { $env:SUITE_PORT } else { '8100' }
$url = "http://localhost:$port/"
try {
    $health = Invoke-RestMethod -Uri ($url + 'api/health') -TimeoutSec 2
    if ($health.system -eq 'dental-suite') { Start-Process $url; exit 0 }
} catch {}
$python = Join-Path $root '.venv-win\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    $candidates = @()
    foreach ($name in @('py.exe', 'python.exe')) {
        $command = Get-Command $name -ErrorAction SilentlyContinue
        if ($command) { $candidates += $command.Source }
    }
    $candidates += (Join-Path $env:USERPROFILE '.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe')
    $chosen = $null
    foreach ($candidate in $candidates) {
        if (-not (Test-Path -LiteralPath $candidate)) { continue }
        & $candidate -c "import sys;sys.exit(0 if sys.version_info >= (3,12) else 1)" 2>$null
        if ($LASTEXITCODE -eq 0) { $chosen = $candidate; break }
    }
    if (-not $chosen) { throw 'Python 3.12 or newer is required. Install Python, then run this file again.' }
    Write-Host 'Creating the local Python environment...'
    & $chosen -m venv (Join-Path $root '.venv-win')
    if ($LASTEXITCODE -ne 0) { throw 'Python environment setup failed.' }
}
$requirements = Join-Path $root 'requirements.lock.txt'
$hash = (Get-FileHash -LiteralPath $requirements -Algorithm SHA256).Hash
$stamp = Join-Path $root '.venv-win\requirements.sha256'
$installed = if (Test-Path -LiteralPath $stamp) { (Get-Content -LiteralPath $stamp -Raw).Trim() } else { '' }
if ($installed -ne $hash) {
    Write-Host 'Installing the pinned dependencies (first start requires internet)...'
    & $python -m pip install --disable-pip-version-check -r $requirements
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed. Check the network and run again.' }
    Set-Content -LiteralPath $stamp -Value $hash -Encoding Ascii
}
$env:PYTHONUTF8 = '1'
$env:SUITE_OPEN_BROWSER = '1'
Write-Host "Yunqi Dental: $url"
Write-Host 'Keep this window open while using the system. Press Ctrl+C to stop.'
& $python (Join-Path $root 'run.py')
if ($LASTEXITCODE -ne 0) { throw 'Server stopped with an error. The existing data files were preserved.' }
