# Odstraní ORIONa z PC úplně, včetně herního režimu a hlídání výkonu.
#
#   Odinstalovat ORION uplne.bat                      (dvojklik; zeptá se na práva správce)
#   odinstalovat-orion-uplne.ps1 -Nanecisto           jen vypíše, co by udělal, nic nemění
#   odinstalovat-orion-uplne.ps1 -Root "D:\ORION"     jiná složka ORIONa (výchozí T:\ORION local ai)
#
# Funguje na celý ORION i na to, co zbylo po dřívější odinstalaci (jen složka "Herni rezim",
# zástupce "ORION herní režim" v Po spuštění, "ORION stav PC" na ploše, běžící orion_herni_rezim.py).
#
# Postup: najde všechno, co k ORIONovi patří, vypíše to a počká na „ANO“. Pak:
#   1. zastaví herní režim (vrátí plán napájení a priority) a všechny procesy ORIONa,
#   2. smaže naplánované úlohy, autostart a zástupce,
#   3. smaže složku ORIONa. ZACHOVÁ budík (úloha "Budik Spotify" a složka Budik) a tvoje dokumenty
#      a návody, které najde (zkopíruje je na plochu do složky "ORION-dokumenty"),
#   4. volitelně odinstaluje Ollamu a smaže její modely.
param(
    [string]$Root = "T:\ORION local ai",
    [switch]$Nanecisto,
    [switch]$Elevated
)
$ErrorActionPreference = "Continue"
$GameDirName = "Herni rezim"
$KeepDirName = "Budik"
$KnownTasks = @("ORION (spravce)", "Jarvis (spravce)", "Jarvis LoRA")
$KeepTasks = @("Budik Spotify")
$DocExt = @(".md", ".txt", ".pdf", ".docx", ".doc", ".xlsx", ".pptx", ".png", ".jpg", ".jpeg", ".zip", ".exe")

function Say([string]$text, [string]$color = "Gray") { Write-Host $text -ForegroundColor $color }
function Head([string]$text) { Write-Host ""; Write-Host "== $text" -ForegroundColor Cyan }
function Under([string]$path, [string]$folder) {
    if (-not $path -or -not $folder) { return $false }
    $p = $path.Replace("/", "\").TrimEnd("\").ToLowerInvariant()
    $f = $folder.Replace("/", "\").TrimEnd("\").ToLowerInvariant()
    return ($p -eq $f) -or $p.StartsWith($f + "\")
}
function Size-GB([string]$path) {
    try {
        $sum = (Get-ChildItem -LiteralPath $path -Recurse -Force -File -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum
        if (-not $sum) { $sum = 0 }
        return [math]::Round($sum / 1GB, 2)
    } catch { return 0 }
}
function Remove-Folder([string]$path) {
    if (-not (Test-Path -LiteralPath $path)) { return $true }
    Remove-Item -LiteralPath $path -Recurse -Force -ErrorAction SilentlyContinue
    if (Test-Path -LiteralPath $path) { cmd /c "rd /s /q `"\\?\$path`"" 2>$null | Out-Null }
    return -not (Test-Path -LiteralPath $path)
}
function Finish([int]$code) {
    if (-not $Nanecisto) { Stop-Transcript | Out-Null }
    Read-Host "Enter pro konec" | Out-Null
    exit $code
}

# --- 0) run as administrator, from a copy in TEMP (the folder itself gets deleted) --------------------
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $Nanecisto -and -not $Elevated) {
    $work = Join-Path $env:TEMP "orion-odinstalace"
    New-Item -ItemType Directory -Force $work | Out-Null
    Copy-Item -LiteralPath $PSCommandPath (Join-Path $work "odinstalovat-orion-uplne.ps1") -Force
    $arguments = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$(Join-Path $work 'odinstalovat-orion-uplne.ps1')`"",
                   "-Root", "`"$Root`"", "-Elevated")
    Say "Windows se zeptá na práva správce (ORION mohl běžet jako správce a jeho úlohy jinak nejdou smazat)."
    try {
        $p = Start-Process powershell.exe -Verb RunAs -ArgumentList $arguments -Wait -PassThru
        exit $p.ExitCode
    } catch {
        Say "Práva správce nebyla povolena. Nic se nezměnilo." "Yellow"
        exit 2
    }
}
if ($Elevated -and -not $isAdmin) { Say "Skript neběží jako správce. Nic se nezměnilo." "Yellow"; Read-Host "Enter pro konec"; exit 2 }
$log = Join-Path $env:TEMP "orion-odinstalace.log"
if (-not $Nanecisto) { Start-Transcript -Path $log -Force | Out-Null }

Write-Host ""
Write-Host "  ORION: úplné odstranění (včetně herního režimu)" -ForegroundColor White
if ($Nanecisto) { Say "  NANEČISTO: jen vypíšu, co bych udělal. Nic se nezmění." "Yellow" }

# --- 1) find everything that belongs to ORION ---------------------------------------------------------
$rootExists = Test-Path -LiteralPath $Root
if ($rootExists) { $Root = (Resolve-Path -LiteralPath $Root).Path.TrimEnd("\") } else { $Root = $Root.TrimEnd("\") }
$GameDir = Join-Path $Root $GameDirName
$KeepDir = Join-Path $Root $KeepDirName
$rootLow = $Root.ToLowerInvariant()
$keepLow = $KeepDir.ToLowerInvariant()
if (-not $rootExists) { Say "Složka $Root neexistuje (možná už je smazaná). Zkontroluji jen zbytky: procesy, úlohy a zástupce." "Yellow" }

$server = $null
if ($rootExists) {
    $server = Get-ChildItem -LiteralPath $Root -Recurse -Depth 4 -Filter "awesome_chat.py" -File -ErrorAction SilentlyContinue |
        Where-Object { -not (Under $_.FullName $GameDir) } | Select-Object -First 1
}
$serverDir = if ($server) { $server.DirectoryName } else { $null }
$state = $null
if ($serverDir) {
    $stateFile = Join-Path $serverDir "data\installer\state.json"
    if (Test-Path -LiteralPath $stateFile) { try { $state = Get-Content -LiteralPath $stateFile -Raw -Encoding UTF8 | ConvertFrom-Json } catch { } }
}
$name = "ORION"
if ($state -and $state.plan -and $state.plan.name) { $name = [string]$state.plan.name }

Head "Co najdu a smažu"
Say "Složka ORIONa: $Root"
if ($serverDir) { Say "Kód ORIONa:    $serverDir" } else { Say "Kód ORIONa nevidím (celý ORION už je pryč nebo zbyl jen herní režim)." "Yellow" }
if (Test-Path -LiteralPath $GameDir) { Say "Herní režim:   $GameDir" } else { Say "Složka herního režimu nenalezena." "Yellow" }

# processes (the alarm clock script is not ORION's, even though it sits in the ORION folder)
$skipNames = @("cmd.exe", "powershell.exe", "pwsh.exe", "conhost.exe", "explorer.exe", "WindowsTerminal.exe")
$procs = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
    $cl = if ($_.CommandLine) { $_.CommandLine.ToLowerInvariant() } else { "" }
    $_.ProcessId -ne $PID -and ($skipNames -notcontains $_.Name) -and -not $cl.Contains($keepLow) -and -not (Under $_.ExecutablePath $KeepDir) -and (
        (Under $_.ExecutablePath $Root) -or $cl.Contains($rootLow) -or $cl.Contains("orion_herni_rezim.py") -or
        ($_.Name -in @("ollama.exe", "ollama app.exe")))
})
Head "Procesy, které zastavím ($($procs.Count))"
foreach ($p in $procs) { Say ("  {0} (PID {1})" -f $p.Name, $p.ProcessId) }

# scheduled tasks (never the alarm clock)
$tasks = @(Get-ScheduledTask -ErrorAction SilentlyContinue | Where-Object {
    $t = $_
    if ($KeepTasks -contains $t.TaskName) { return $false }
    $text = (@($t.Actions | ForEach-Object { "$($_.Execute) $($_.Arguments) $($_.WorkingDirectory)" }) -join " ").ToLowerInvariant()
    if ($text.Contains($keepLow)) { return $false }
    ($KnownTasks -contains $t.TaskName) -or $text.Contains($rootLow) -or $text.Contains("orion_herni_rezim")
})
Head "Naplánované úlohy, které smažu ($($tasks.Count))"
foreach ($t in $tasks) { Say "  $($t.TaskPath)$($t.TaskName)" }
$budik = @(Get-ScheduledTask -ErrorAction SilentlyContinue | Where-Object { $KeepTasks -contains $_.TaskName })
if ($budik.Count) { Say "  Úloha 'Budik Spotify' ZŮSTÁVÁ (není součástí ORIONa)." "Green" }

# shortcuts (autostart, desktop, Start menu), including the game mode ones
$shell = New-Object -ComObject WScript.Shell
$linkFolders = @("Startup", "CommonStartup", "Desktop", "CommonDesktopDirectory", "Programs", "CommonPrograms") |
    ForEach-Object { [Environment]::GetFolderPath($_) } | Where-Object { $_ -and (Test-Path -LiteralPath $_) } | Select-Object -Unique
$links = @()
foreach ($folder in $linkFolders) {
    foreach ($lnk in Get-ChildItem -LiteralPath $folder -Recurse -Filter "*.lnk" -File -ErrorAction SilentlyContinue) {
        try { $s = $shell.CreateShortcut($lnk.FullName) } catch { continue }
        $text = ("$($s.TargetPath) $($s.Arguments) $($s.WorkingDirectory)").ToLowerInvariant()
        if ($text.Contains($keepLow)) { continue }
        if ($text.Contains($rootLow) -or $text.Contains("orion_herni_rezim") -or $lnk.BaseName -in @("ORION herní režim", "ORION stav PC")) { $links += $lnk.FullName }
    }
}
$menuFolders = @([Environment]::GetFolderPath("Programs"), [Environment]::GetFolderPath("CommonPrograms")) |
    Where-Object { $_ } | ForEach-Object { Join-Path $_ $name } | Where-Object { Test-Path -LiteralPath $_ }
Head "Zástupci a autostart, které smažu ($($links.Count))"
foreach ($l in $links) { Say "  $l" }
foreach ($m in $menuFolders) { Say "  $m (složka v nabídce Start)" }

# Run keys in the registry
$runValues = @()
foreach ($key in @("HKCU:\Software\Microsoft\Windows\CurrentVersion\Run", "HKLM:\Software\Microsoft\Windows\CurrentVersion\Run")) {
    $item = Get-ItemProperty -Path $key -ErrorAction SilentlyContinue
    if (-not $item) { continue }
    foreach ($prop in $item.PSObject.Properties) {
        if ($prop.Name -like "PS*") { continue }
        $v = ([string]$prop.Value).ToLowerInvariant()
        if ($v -and -not $v.Contains($keepLow) -and ($v.Contains($rootLow) -or $v.Contains("orion_herni_rezim"))) {
            $runValues += [pscustomobject]@{ Key = $key; Name = $prop.Name }
        }
    }
}
if ($runValues.Count) {
    Head "Autostart v registru, který smažu ($($runValues.Count))"
    foreach ($r in $runValues) { Say "  $($r.Key)\$($r.Name)" }
}

# folder contents: delete everything except the alarm clock folder; show it all
$items = @()
if ($rootExists) { $items = @(Get-ChildItem -LiteralPath $Root -Force -ErrorAction SilentlyContinue | Where-Object { $_.Name -ne $KeepDirName }) }
Head "Ve složce $Root smažu ($($items.Count) položek)"
$total = 0
foreach ($i in $items) {
    if ($i.PSIsContainer) { $gb = Size-GB $i.FullName } else { $gb = [math]::Round($i.Length / 1GB, 2) }
    $total += $gb
    Say ("  {0,-45} {1,8} GB" -f $i.Name, $gb)
}
if (Test-Path -LiteralPath $KeepDir) {
    Say "Složka Budik ZŮSTÁVÁ (budík a jeho log), obsah:" "Green"
    Get-ChildItem -LiteralPath $KeepDir -Force -ErrorAction SilentlyContinue | ForEach-Object { Say "  $($_.Name)" "Green" }
}

# possible personal documents (guides, outputs saved there over time); heavy code folders are skipped
$docs = @()
if ($rootExists) {
    $skipDirs = @(".venv", "venv", "node_modules", ".git", "models", "site-packages", "__pycache__")
    $codeRoots = @($serverDir, $GameDir) | Where-Object { $_ }
    $docs = @(Get-ChildItem -LiteralPath $Root -Recurse -Depth 3 -File -Force -ErrorAction SilentlyContinue | Where-Object {
        $f = $_
        if ($DocExt -notcontains $f.Extension.ToLowerInvariant()) { return $false }
        if (Under $f.FullName $KeepDir) { return $false }
        foreach ($c in $codeRoots) { if (Under $f.FullName $c) { return $false } }
        foreach ($d in $skipDirs) { if ($f.FullName.ToLowerInvariant().Contains("\" + $d + "\")) { return $false } }
        return $true
    })
}
$saveDocs = $false
if ($docs.Count) {
    Head "Dokumenty a návody ve složce ($($docs.Count) souborů): zkopíruji je na plochu"
    foreach ($d in ($docs | Select-Object -First 40)) { Say ("  {0}" -f $d.FullName.Substring($Root.Length + 1)) }
    if ($docs.Count -gt 40) { Say "  ... a dalších $($docs.Count - 40)" }
}

# expert models outside the folder
$extraDirs = @()
if ($state -and $state.plan -and $state.plan.models_dirs) {
    foreach ($d in @($state.plan.models_dirs)) { if ($d -and (Test-Path -LiteralPath $d) -and -not (Under $d $Root)) { $extraDirs += [string]$d } }
}
$hfHub = Join-Path $(if ($env:HF_HOME) { $env:HF_HOME } else { Join-Path $env:USERPROFILE ".cache\huggingface" }) "hub"
foreach ($repo in @("models--JorisCos--DCCRNet_Libri1Mix_enhsingle_16k", "models--espnet--kan-bayashi_ljspeech_vits")) {
    $d = Join-Path $hfHub $repo
    if (Test-Path -LiteralPath $d) { $extraDirs += $d }
}
if ($extraDirs.Count) {
    Head "Modely ORIONa mimo složku, které smažu"
    foreach ($d in $extraDirs) { $gb = Size-GB $d; $total += $gb; Say ("  {0}  {1} GB" -f $d, $gb) }
}
Say ("Celkem se uvolní asi {0} GB." -f [math]::Round($total, 1)) "White"

# Ollama
$ollamaDir = Join-Path $env:LOCALAPPDATA "Programs\Ollama"
$ollamaModels = [Environment]::GetEnvironmentVariable("OLLAMA_MODELS", "User")
if (-not $ollamaModels) { $ollamaModels = [Environment]::GetEnvironmentVariable("OLLAMA_MODELS", "Machine") }
if (-not $ollamaModels) { $ollamaModels = Join-Path $env:USERPROFILE ".ollama\models" }
$hasOllama = (Test-Path -LiteralPath $ollamaDir) -or [bool](Get-Command ollama -ErrorAction SilentlyContinue)
$tailscaleFunnel = $false
if (Get-Command tailscale -ErrorAction SilentlyContinue) {
    try { $tailscaleFunnel = ((tailscale funnel status 2>$null) -join " ") -match "8010" } catch { }
}

Head "Co zůstane"
Say "  Budík (úloha 'Budik Spotify' a složka $KeepDir)." "Green"
Say "  Programy Git, uv (Python), Node.js, FFmpeg, Claude Code, Codex a Tailscale zůstanou nainstalované (odebereš je v Nastavení > Aplikace)." "Green"
Say "  Repozitář na GitHubu a soubory projektu se nemažou." "Green"
if ($hasOllama) {
    $ogb = if (Test-Path -LiteralPath $ollamaModels) { Size-GB $ollamaModels } else { 0 }
    Say "  Ollama (lokální AI) je nainstalovaná, modely: $ollamaModels ($ogb GB). Zeptám se zvlášť." "Yellow"
}

# --- 2) confirm ------------------------------------------------------------------------------------
if ($Nanecisto) {
    Head "Nanečisto hotovo"
    Say "Nic se nezměnilo. Pro skutečné odstranění spusť Odinstalovat ORION uplne.bat."
    Read-Host "Enter pro konec" | Out-Null
    exit 0
}
Write-Host ""
$answer = Read-Host "Napiš ANO a stiskni Enter pro úplné odstranění ORIONa (cokoli jiného = zrušit)"
if ($answer.Trim().ToUpperInvariant() -ne "ANO") { Say "Zrušeno. Nic se nezměnilo." "Yellow"; Finish 1 }
if ($docs.Count) {
    $a = Read-Host "Zkopírovat $($docs.Count) dokumentů na plochu do 'ORION-dokumenty' před smazáním? [A/n]"
    $saveDocs = -not ($a.Trim().ToLowerInvariant() -in @("n", "ne", "no"))
}
$removeOllama = $false
if ($hasOllama) {
    $a = Read-Host "Odinstalovat i Ollamu a smazat její modely ($ollamaModels)? [A/n]"
    $removeOllama = -not ($a.Trim().ToLowerInvariant() -in @("n", "ne", "no"))
}

# --- 3) save documents (if that fails, nothing is deleted) -------------------------------------------
$failed = @()
if ($saveDocs) {
    Head "1/4 Ukládám dokumenty"
    $dest = Join-Path ([Environment]::GetFolderPath("Desktop")) "ORION-dokumenty"
    try {
        New-Item -ItemType Directory -Force $dest | Out-Null
        foreach ($d in $docs) {
            $rel = $d.FullName.Substring($Root.Length + 1)
            $target = Join-Path $dest $rel
            New-Item -ItemType Directory -Force (Split-Path $target -Parent) | Out-Null
            Copy-Item -LiteralPath $d.FullName $target -Force -ErrorAction Stop
        }
        Say "  Zkopírováno do $dest" "Green"
    } catch {
        Say "Dokumenty se nepodařilo zkopírovat ($($_.Exception.Message)). Nic se nesmazalo." "Red"
        Finish 1
    }
} else { Head "1/4 Dokumenty: přeskakuji" }

# --- 4) stop and remove ORION ----------------------------------------------------------------------
Head "2/4 Zastavuji ORIONa a mažu úlohy a zástupce"
# game mode first, through its own stop, so it puts back the power plan and priorities
$old = Join-Path $GameDir ".venv\Scripts\python.exe"
if (Test-Path -LiteralPath $old) {
    Push-Location $GameDir; & $old orion_herni_rezim.py --stop 2>&1 | Out-Null; Pop-Location
    Say "  Herní režim zastaven (plán napájení a priority vráceny)."
}
foreach ($p in $procs) { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }
Get-Process "ollama app", "ollama" -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Seconds 2
Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
    $_.ProcessId -ne $PID -and ($skipNames -notcontains $_.Name) -and (Under $_.ExecutablePath $Root) -and -not (Under $_.ExecutablePath $KeepDir)
} | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
foreach ($t in $tasks) {
    Unregister-ScheduledTask -TaskName $t.TaskName -TaskPath $t.TaskPath -Confirm:$false -ErrorAction SilentlyContinue
    Say "  Úloha smazána: $($t.TaskName)"
}
foreach ($l in $links) { Remove-Item -LiteralPath $l -Force -ErrorAction SilentlyContinue; Say "  Zástupce smazán: $(Split-Path $l -Leaf)" }
foreach ($m in $menuFolders) {
    if (-not (Get-ChildItem -LiteralPath $m -Recurse -File -ErrorAction SilentlyContinue | Where-Object { $_.Extension -ne ".lnk" })) { Remove-Folder $m | Out-Null }
}
foreach ($r in $runValues) { Remove-ItemProperty -Path $r.Key -Name $r.Name -ErrorAction SilentlyContinue }
if ($tailscaleFunnel) { try { tailscale funnel reset 2>$null | Out-Null; Say "  Zveřejnění pro iPhone (Tailscale Funnel) vypnuto." } catch { } }

Head "3/4 Mažu složky ORIONa"
foreach ($i in $items) {
    if ($i.PSIsContainer) { $gone = Remove-Folder $i.FullName } else { Remove-Item -LiteralPath $i.FullName -Force -ErrorAction SilentlyContinue; $gone = -not (Test-Path -LiteralPath $i.FullName) }
    if ($gone) { Say "  smazáno: $($i.Name)" } else { $failed += $i.FullName; Say "  NEŠLO smazat: $($i.Name)" "Yellow" }
}
foreach ($d in $extraDirs) { if (Remove-Folder $d) { Say "  smazáno: $d" } else { $failed += $d; Say "  NEŠLO smazat: $d" "Yellow" } }
# an empty ORION folder goes too; with the alarm clock folder inside it stays
if ($rootExists -and -not (Get-ChildItem -LiteralPath $Root -Force -ErrorAction SilentlyContinue)) { Remove-Folder $Root | Out-Null; Say "  smazána prázdná složka $Root" }

Head "4/4 Ollama"
if ($removeOllama) {
    $uninstaller = Join-Path $ollamaDir "unins000.exe"
    if (Test-Path -LiteralPath $uninstaller) {
        Start-Process $uninstaller -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART" -Wait
    } elseif (Get-Command winget -ErrorAction SilentlyContinue) {
        winget uninstall --id Ollama.Ollama -e --silent --accept-source-agreements 2>&1 | Out-Host
    }
    if (Test-Path -LiteralPath $ollamaModels) { if (Remove-Folder $ollamaModels) { Say "  Modely Ollamy smazány." } else { $failed += $ollamaModels } }
    $dotOllama = Join-Path $env:USERPROFILE ".ollama"
    if (Test-Path -LiteralPath $dotOllama) { Remove-Folder $dotOllama | Out-Null }
    foreach ($var in @("OLLAMA_MODELS", "OLLAMA_CONTEXT_LENGTH", "OLLAMA_FLASH_ATTENTION", "OLLAMA_KV_CACHE_TYPE", "OLLAMA_MAX_LOADED_MODELS")) {
        [Environment]::SetEnvironmentVariable($var, $null, "User")
    }
    Say "  Ollama odinstalovaná." "Green"
} else { Say "  Ollama zůstává." }

Head "Hotovo"
Say "ORION je z PC odstraněný, včetně herního režimu." "Green"
if (Test-Path -LiteralPath $KeepDir) { Say "Budík zůstal: úloha 'Budik Spotify' a složka $KeepDir." "Green" }
if ($saveDocs) { Say "Dokumenty jsou na ploše ve složce ORION-dokumenty." }
if ($failed.Count) {
    Say "Tohle nešlo smazat (asi to něco drží otevřené; zkus to po restartu smazat ručně):" "Yellow"
    foreach ($f in $failed) { Say "  $f" "Yellow" }
}
Stop-Transcript | Out-Null
Copy-Item -LiteralPath $log (Join-Path ([Environment]::GetFolderPath("Desktop")) "odinstalace-orion-log.txt") -Force -ErrorAction SilentlyContinue
Read-Host "Enter pro konec"
exit 0
