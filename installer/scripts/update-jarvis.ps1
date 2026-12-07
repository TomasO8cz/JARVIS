# Updates Jarvis: new code (git pull), Python packages if they changed, new config keys (your
# settings stay), local and expert models that are missing, then a check and a restart.
#   update-jarvis.ps1            (Start menu: Update)
#   update-jarvis.ps1 -Command check | signin
param([string]$Command = "update", [Parameter(ValueFromRemainingArguments = $true)][string[]]$Rest)
$root = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    # no environment yet: the bootstrap installs Python and continues the install
    & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $root "installer\install.ps1") -Command $Command -Pause
    exit $LASTEXITCODE
}
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch {}
$env:PYTHONPATH = Join-Path $root "installer"
$env:PYTHONUTF8 = "1"
$uv = Get-Command uv -ErrorAction SilentlyContinue
if ($uv) { $env:JARVIS_UV = $uv.Source }
& $python -m jarvis_setup $Command --root $root @Rest
$code = $LASTEXITCODE
Read-Host "`nEnter" | Out-Null
exit $code
