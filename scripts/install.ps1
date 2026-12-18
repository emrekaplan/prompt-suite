# Thin wrapper: find Python 3.10+ and run install.py with the same arguments.
# If script execution is blocked, run:  python scripts\install.py   (or use install.cmd)
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$candidates = @(@('py', '-3'), @('py', '-3.15'), @('py', '-3.14'), @('py', '-3.13'), @('py', '-3.12'), @('py', '-3.11'), @('py', '-3.10'), @('python3'), @('python'))
foreach ($c in $candidates) {
    $exe = $c[0]
    if (-not (Get-Command $exe -ErrorAction SilentlyContinue)) { continue }
    $extra = @($c | Select-Object -Skip 1)
    & $exe @extra -c "import sys; sys.exit(sys.version_info < (3, 10))" 2>$null
    if ($LASTEXITCODE -eq 0) {
        & $exe @extra (Join-Path $here 'install.py') @args
        exit $LASTEXITCODE
    }
}
Write-Error 'Python 3.10 or newer not found. Install it from https://www.python.org/downloads/'
exit 2
