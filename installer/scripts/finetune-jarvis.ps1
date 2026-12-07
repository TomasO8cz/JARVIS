# Teaches the local model from the leading model's corrections (LoRA, hugginggpt/server/finetune/train_lora.py).
# Started by the Windows Task Scheduler when the PC is idle (task "Jarvis\Learning"), opt-in at install.
# Runs only when there are enough new examples and no game is running; everything stays on this PC.
$root = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$server = Join-Path $root "hugginggpt\server"
$python = Join-Path $root ".venv-finetune\Scripts\python.exe"
$config = Join-Path $server "configs\config.user.yaml"
$log = Join-Path $server "logs\finetune.log"
if (-not (Test-Path $python)) { exit 0 }
try {
    $mode = Invoke-RestMethod "http://127.0.0.1:8004/mode" -TimeoutSec 3
    if ($mode.mode -eq "game") { exit 0 }  # the game keeps the GPU
} catch {}
$env:PYTHONUTF8 = "1"
Set-Location $server
& $python finetune/train_lora.py --config $config --check *>> $log
if ($LASTEXITCODE -ne 0) { exit 0 }  # not enough new examples yet
"--- $(Get-Date -Format s) training" | Out-File $log -Append -Encoding utf8
& $python finetune/train_lora.py --config $config *>> $log
exit $LASTEXITCODE
