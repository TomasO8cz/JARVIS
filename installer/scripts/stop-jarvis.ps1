# Stops Jarvis' background processes (servers of this Jarvis folder). Ollama keeps running;
# add -Ollama to stop it too (frees the GPU memory, e.g. before a game).
param([switch]$Ollama)
$root = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$procs = Get-CimInstance Win32_Process | Where-Object {
    $_.Name -like "python*.exe" -and $_.CommandLine -and $_.CommandLine -like "*$root*" -and
    $_.CommandLine -notlike "*jarvis_setup*" -and $_.CommandLine -notlike "*hub.py*"
}
foreach ($p in $procs) { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }
# the web window and the servers started from the server folder (their command line may not hold the root)
$server = Join-Path $root "hugginggpt\server"
Get-CimInstance Win32_Process | Where-Object {
    $_.Name -like "python*.exe" -and $_.CommandLine -match "models_server\.py|awesome_chat\.py|http\.server 9999|jarvis_mcp\.py"
} | ForEach-Object {
    try { $exe = (Get-Process -Id $_.ProcessId).Path } catch { $exe = "" }
    if ($exe -like "$root*") { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}
if ($Ollama) {
    Get-Process "ollama app", "ollama" -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
}
Write-Host "Jarvis stopped."
