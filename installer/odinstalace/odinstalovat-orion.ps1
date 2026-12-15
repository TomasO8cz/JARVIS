# Odinstaluje ORIONa a nechá jen jeho herní režim s hlídáním výkonu PC.
#
#   Odinstalovat ORION.bat                      (dvojklik; zeptá se na práva správce)
#   odinstalovat-orion.ps1 -Nanecisto           jen vypíše, co by udělal, nic nemění
#   odinstalovat-orion.ps1 -Root "D:\ORION"     jiná složka ORIONa (výchozí T:\ORION local ai)
#
# Postup: najde všechno, co k ORIONovi patří, vypíše to a počká na „ANO“. Pak:
#   1. připraví herní režim do "<složka>\Herni rezim" (kód ORIONa pro herní režim a hlídání výkonu,
#      malé vlastní prostředí Pythonu, tvoje nastavení a seznam her) a ověří, že se spustí,
#   2. zastaví procesy ORIONa, smaže naplánované úlohy, autostart a zástupce,
#   3. smaže ze složky všechno ostatní (kód, modely, .venv, Hub, web, iPhone, učení),
#   4. volitelně odinstaluje Ollamu a smaže její modely,
#   5. nastaví autostart herního režimu po přihlášení a hned ho spustí.
# Když se krok 1 nepovede, nic se nesmaže.
param(
    [string]$Root = "T:\ORION local ai",
    [switch]$Nanecisto,
    [switch]$Elevated,
    [string]$Zip = ""
)
$ErrorActionPreference = "Continue"
$GameDirName = "Herni rezim"
$KnownTasks = @("ORION (spravce)", "Jarvis (spravce)", "Jarvis LoRA")
$ZipUrls = @(
    "https://raw.githubusercontent.com/TomasO8cz/JARVIS/main/installer/odinstalace/orion-herni-rezim.zip",
    "https://raw.githubusercontent.com/TomasO8cz/JARVIS/claude/project-thread-s2kyp4/installer/odinstalace/orion-herni-rezim.zip"
)
$Packages = @("psutil", "requests", "pyyaml", "tzdata")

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
    if (Test-Path -LiteralPath $path) {
        # long paths (node_modules, model caches) or read-only files
        cmd /c "rd /s /q `"\\?\$path`"" 2>$null | Out-Null
    }
    return -not (Test-Path -LiteralPath $path)
}

# --- 0) work from a copy in TEMP, as administrator (ORION may run as administrator) ----------------
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $Zip) { $Zip = Join-Path $PSScriptRoot "orion-herni-rezim.zip" }
if (-not $Nanecisto -and -not $Elevated) {
    $work = Join-Path $env:TEMP "orion-odinstalace"
    New-Item -ItemType Directory -Force $work | Out-Null
    Copy-Item -LiteralPath $PSCommandPath (Join-Path $work "odinstalovat-orion.ps1") -Force
    $zipCopy = Join-Path $work "orion-herni-rezim.zip"
    if (Test-Path -LiteralPath $Zip) { Copy-Item -LiteralPath $Zip $zipCopy -Force } else { Remove-Item $zipCopy -ErrorAction SilentlyContinue }
    $arguments = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$(Join-Path $work 'odinstalovat-orion.ps1')`"",
                   "-Root", "`"$Root`"", "-Zip", "`"$zipCopy`"", "-Elevated")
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
Write-Host "  ORION: odinstalace (zůstane jen herní režim a hlídání výkonu PC)" -ForegroundColor White
if ($Nanecisto) { Say "  NANEČISTO: jen vypíšu, co bych udělal. Nic se nezmění." "Yellow" }

# --- 1) find everything that belongs to ORION ---------------------------------------------------------
if (-not (Test-Path -LiteralPath $Root)) {
    Say "Složka $Root neexistuje. Zadej správnou: odinstalovat-orion.ps1 -Root `"X:\cesta`"" "Red"
    if (-not $Nanecisto) { Stop-Transcript | Out-Null; Read-Host "Enter pro konec" }
    exit 1
}
$Root = (Resolve-Path -LiteralPath $Root).Path.TrimEnd("\")
$GameDir = Join-Path $Root $GameDirName
$server = Get-ChildItem -LiteralPath $Root -Recurse -Depth 4 -Filter "awesome_chat.py" -File -ErrorAction SilentlyContinue |
    Where-Object { -not (Under $_.FullName $GameDir) } | Select-Object -First 1
$serverDir = if ($server) { $server.DirectoryName } else { $null }
$state = $null
if ($serverDir) {
    $stateFile = Join-Path $serverDir "data\installer\state.json"
    if (Test-Path -LiteralPath $stateFile) {
        try { $state = Get-Content -LiteralPath $stateFile -Raw -Encoding UTF8 | ConvertFrom-Json } catch { }
    }
}
$name = "ORION"
if ($state -and $state.plan -and $state.plan.name) { $name = [string]$state.plan.name }

Head "Co najdu a smažu"
Say "Složka ORIONa: $Root"
if ($serverDir) { Say "Kód ORIONa:    $serverDir" } else { Say "Kód ORIONa ve složce nevidím (možná už je smazaný). Pokračuji s tím, co najdu." "Yellow" }

# processes
$skipNames = @("cmd.exe", "powershell.exe", "pwsh.exe", "conhost.exe", "explorer.exe", "WindowsTerminal.exe")
$procs = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
    $_.ProcessId -ne $PID -and ($skipNames -notcontains $_.Name) -and (
        (Under $_.ExecutablePath $Root) -or ($_.CommandLine -and $_.CommandLine.ToLowerInvariant().Contains($Root.ToLowerInvariant())) -or
        ($_.Name -in @("ollama.exe", "ollama app.exe")))
})
Head "Procesy, které zastavím ($($procs.Count))"
foreach ($p in $procs) { Say ("  {0} (PID {1})" -f $p.Name, $p.ProcessId) }

# scheduled tasks
$tasks = @(Get-ScheduledTask -ErrorAction SilentlyContinue | Where-Object {
    $t = $_
    ($KnownTasks -contains $t.TaskName) -or (@($t.Actions | Where-Object {
        ("$($_.Execute) $($_.Arguments) $($_.WorkingDirectory)").ToLowerInvariant().Contains($Root.ToLowerInvariant())
    }).Count -gt 0)
})
Head "Naplánované úlohy, které smažu ($($tasks.Count))"
foreach ($t in $tasks) { Say "  $($t.TaskPath)$($t.TaskName)" }

# shortcuts (autostart, desktop, Start menu)
$shell = New-Object -ComObject WScript.Shell
$linkFolders = @("Startup", "CommonStartup", "Desktop", "CommonDesktopDirectory", "Programs", "CommonPrograms") |
    ForEach-Object { [Environment]::GetFolderPath($_) } | Where-Object { $_ -and (Test-Path -LiteralPath $_) } | Select-Object -Unique
$links = @()
foreach ($folder in $linkFolders) {
    foreach ($lnk in Get-ChildItem -LiteralPath $folder -Recurse -Filter "*.lnk" -File -ErrorAction SilentlyContinue) {
        try { $s = $shell.CreateShortcut($lnk.FullName) } catch { continue }
        $text = ("$($s.TargetPath) $($s.Arguments) $($s.WorkingDirectory)").ToLowerInvariant()
        if ($text.Contains($Root.ToLowerInvariant()) -and -not $text.Contains($GameDir.ToLowerInvariant())) { $links += $lnk.FullName }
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
        if ([string]$prop.Value -and ([string]$prop.Value).ToLowerInvariant().Contains($Root.ToLowerInvariant())) {
            $runValues += [pscustomobject]@{ Key = $key; Name = $prop.Name }
        }
    }
}
if ($runValues.Count) {
    Head "Autostart v registru, který smažu ($($runValues.Count))"
    foreach ($r in $runValues) { Say "  $($r.Key)\$($r.Name)" }
}

# folders: everything in the ORION folder except the game mode
$items = @(Get-ChildItem -LiteralPath $Root -Force -ErrorAction SilentlyContinue | Where-Object { $_.Name -ne $GameDirName })
Head "Ve složce $Root smažu ($($items.Count) položek)"
$total = 0
foreach ($i in $items) {
    if ($i.PSIsContainer) { $gb = Size-GB $i.FullName } else { $gb = [math]::Round($i.Length / 1GB, 2) }
    $total += $gb
    Say ("  {0,-45} {1,8} GB" -f $i.Name, $gb)
}
# expert models outside the folder (the installer may have put them on another drive)
$extraDirs = @()
if ($state -and $state.plan -and $state.plan.models_dirs) {
    foreach ($d in @($state.plan.models_dirs)) {
        if ($d -and (Test-Path -LiteralPath $d) -and -not (Under $d $Root)) { $extraDirs += [string]$d }
    }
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
Say "  $GameDir : herní režim ORIONa a hlídání výkonu PC (spustí se po přihlášení)" "Green"
Say "  Herní režim se zapne u tvých her i při spuštění Unreal Engine (UnrealEditor.exe, UE4Editor.exe)." "Green"
Say "  Tvoje nastavení herního režimu a seznam her se převezmou." "Green"
Say "  Programy Git, uv (Python), Node.js, FFmpeg, Claude Code, Codex a Tailscale zůstanou nainstalované." "Green"
if ($hasOllama) {
    $ogb = if (Test-Path -LiteralPath $ollamaModels) { Size-GB $ollamaModels } else { 0 }
    Say "  Ollama (lokální AI) je nainstalovaná, modely: $ollamaModels ($ogb GB). Zeptám se zvlášť." "Yellow"
}

# --- 2) confirm ------------------------------------------------------------------------------------
if ($Nanecisto) {
    Head "Nanečisto hotovo"
    Say "Nic se nezměnilo. Pro skutečnou odinstalaci spusť Odinstalovat ORION.bat."
    Read-Host "Enter pro konec" | Out-Null
    exit 0
}
Write-Host ""
$answer = Read-Host "Napiš ANO a stiskni Enter pro odinstalaci (cokoli jiného = zrušit)"
if ($answer.Trim().ToUpperInvariant() -ne "ANO") {
    Say "Zrušeno. Nic se nezměnilo." "Yellow"
    Stop-Transcript | Out-Null; Read-Host "Enter pro konec"; exit 1
}
$removeOllama = $false
if ($hasOllama) {
    $a = Read-Host "Odinstalovat i Ollamu a smazat její modely ($ollamaModels)? [A/n]"
    $removeOllama = -not ($a.Trim().ToLowerInvariant() -in @("n", "ne", "no"))
}

# --- 3) game mode first: if it cannot be prepared, nothing is deleted ------------------------------
Head "1/5 Připravuji herní režim"
if (-not (Test-Path -LiteralPath $Zip)) {
    foreach ($url in $ZipUrls) {
        try {
            [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
            Invoke-WebRequest $url -OutFile $Zip -UseBasicParsing -TimeoutSec 60
            if ((Get-Item -LiteralPath $Zip).Length -gt 10000) { Say "  Staženo: $url"; break }
        } catch { }
    }
}
if (-not (Test-Path -LiteralPath $Zip)) {
    Say "Nemám soubor orion-herni-rezim.zip (dej ho vedle skriptu) a nejde stáhnout. Nic se nesmazalo." "Red"
    Stop-Transcript | Out-Null; Read-Host "Enter pro konec"; exit 1
}
$staging = Join-Path $Root "$GameDirName.new"
Remove-Folder $staging | Out-Null
New-Item -ItemType Directory -Force $staging | Out-Null
Expand-Archive -LiteralPath $Zip -DestinationPath $staging -Force
# the user's settings and games (and an unfinished game mode, so the PC gets put back)
if ($serverDir) {
    $userCfg = Join-Path $serverDir "configs\config.user.yaml"
    if (Test-Path -LiteralPath $userCfg) { Copy-Item -LiteralPath $userCfg (Join-Path $staging "configs\config.user.yaml") -Force; Say "  Nastavení převzato (config.user.yaml)." }
    $modesData = Join-Path $serverDir "data\modes"
    if (Test-Path -LiteralPath $modesData) {
        New-Item -ItemType Directory -Force (Join-Path $staging "data") | Out-Null
        Copy-Item -LiteralPath $modesData (Join-Path $staging "data\modes") -Recurse -Force
        Say "  Seznam her a stav herního režimu převzaty."
    }
} elseif (Test-Path -LiteralPath $GameDir) {
    foreach ($keep in @("configs\config.user.yaml", "data")) {
        $src = Join-Path $GameDir $keep
        if (Test-Path -LiteralPath $src) { Copy-Item -LiteralPath $src (Join-Path $staging $keep) -Recurse -Force }
    }
}
# a small Python environment of its own (the big ORION .venv with PyTorch goes away)
function Find-BasePython {
    $uv = Get-Command uv -ErrorAction SilentlyContinue
    if ($uv) { return @{ uv = $uv.Source } }
    foreach ($candidate in @(Get-Command py, python -ErrorAction SilentlyContinue)) {
        if ($candidate.Source -like "*WindowsApps*") { continue }  # the Microsoft Store placeholder
        if (Under $candidate.Source $Root) { continue }
        return @{ python = $candidate.Source }
    }
    if ($serverDir) {
        foreach ($cfg in Get-ChildItem -LiteralPath (Split-Path (Split-Path $serverDir -Parent) -Parent) -Filter "pyvenv.cfg" -Recurse -Depth 2 -File -ErrorAction SilentlyContinue) {
            $line = (Get-Content -LiteralPath $cfg.FullName) | Where-Object { $_ -match "^home\s*=" } | Select-Object -First 1
            if ($line) {
                $home_ = ($line -split "=", 2)[1].Trim()
                $exe = Join-Path $home_ "python.exe"
                if ((Test-Path -LiteralPath $exe) -and -not (Under $exe $Root)) { return @{ python = $exe } }
            }
        }
    }
    return $null
}
$venv = Join-Path $staging ".venv"
$base = Find-BasePython
$ok = $false
if ($base -and $base.uv) {
    & $base.uv venv --python 3.10 "$venv" 2>&1 | Out-Host
    if (Test-Path (Join-Path $venv "Scripts\python.exe")) {
        & $base.uv pip install --python (Join-Path $venv "Scripts\python.exe") @Packages 2>&1 | Out-Host
    }
} elseif ($base -and $base.python) {
    if ($base.python -like "*\py.exe") { & $base.python -3 -m venv "$venv" 2>&1 | Out-Host } else { & $base.python -m venv "$venv" 2>&1 | Out-Host }
    if (Test-Path (Join-Path $venv "Scripts\python.exe")) {
        & (Join-Path $venv "Scripts\python.exe") -m pip install --disable-pip-version-check -q @Packages 2>&1 | Out-Host
    }
}
$py = Join-Path $venv "Scripts\python.exe"
if (Test-Path -LiteralPath $py) {
    Push-Location $staging
    & $py orion_herni_rezim.py --check 2>&1 | Out-Host
    $ok = ($LASTEXITCODE -eq 0)
    Pop-Location
}
if (-not $ok) {
    Say "Herní režim se nepodařilo připravit (chybí Python nebo balíčky, viz výpis výše). Nic se nesmazalo." "Red"
    Say "Nainstaluj uv (winget install astral-sh.uv) nebo Python 3.10+ z python.org a spusť odinstalaci znovu." "Yellow"
    Remove-Folder $staging | Out-Null
    Stop-Transcript | Out-Null; Read-Host "Enter pro konec"; exit 1
}
Say "  Herní režim je připravený a ověřený." "Green"

# --- 4) stop and remove ORION ----------------------------------------------------------------------
Head "2/5 Zastavuji ORIONa"
$old = Join-Path $GameDir ".venv\Scripts\python.exe"
if (Test-Path -LiteralPath $old) { Push-Location $GameDir; & $old orion_herni_rezim.py --stop 2>&1 | Out-Null; Pop-Location }
foreach ($p in $procs) { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }
Get-Process "ollama app", "ollama" -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Seconds 2
# anything still started from the folder (e.g. started meanwhile)
Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
    $_.ProcessId -ne $PID -and ($skipNames -notcontains $_.Name) -and (Under $_.ExecutablePath $Root) -and -not (Under $_.ExecutablePath $staging)
} | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
foreach ($t in $tasks) {
    Unregister-ScheduledTask -TaskName $t.TaskName -TaskPath $t.TaskPath -Confirm:$false -ErrorAction SilentlyContinue
    Say "  Úloha smazána: $($t.TaskName)"
}
foreach ($l in $links) { Remove-Item -LiteralPath $l -Force -ErrorAction SilentlyContinue; Say "  Zástupce smazán: $(Split-Path $l -Leaf)" }
foreach ($m in $menuFolders) {
    if (-not (Get-ChildItem -LiteralPath $m -Recurse -File -ErrorAction SilentlyContinue | Where-Object { $_.Extension -ne ".lnk" })) {
        Remove-Folder $m | Out-Null
    }
}
foreach ($r in $runValues) { Remove-ItemProperty -Path $r.Key -Name $r.Name -ErrorAction SilentlyContinue }
if ($tailscaleFunnel) { try { tailscale funnel reset 2>$null | Out-Null; Say "  Zveřejnění pro iPhone (Tailscale Funnel) vypnuto." } catch { } }

Head "3/5 Mažu ORIONa ze složky"
$failed = @()
foreach ($i in $items) {
    if ($i.FullName -eq $staging) { continue }
    if ($i.PSIsContainer) { $gone = Remove-Folder $i.FullName } else { Remove-Item -LiteralPath $i.FullName -Force -ErrorAction SilentlyContinue; $gone = -not (Test-Path -LiteralPath $i.FullName) }
    if ($gone) { Say "  smazáno: $($i.Name)" } else { $failed += $i.FullName; Say "  NEŠLO smazat: $($i.Name)" "Yellow" }
}
foreach ($d in $extraDirs) {
    if (Remove-Folder $d) { Say "  smazáno: $d" } else { $failed += $d; Say "  NEŠLO smazat: $d" "Yellow" }
}
# the new game mode takes the place of the old one
if (Test-Path -LiteralPath $GameDir) { Remove-Folder $GameDir | Out-Null }
try {
    Rename-Item -LiteralPath $staging $GameDirName -ErrorAction Stop
} catch {
    $GameDir = $staging  # the old folder is held open: game mode runs from the new one
    Say "  Herní režim zůstává ve složce $staging (starou složku něco drží otevřenou)." "Yellow"
}

Head "4/5 Ollama"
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
} else {
    Say "  Ollama zůstává."
}

# --- 5) autostart of game mode and start it now ----------------------------------------------------
Head "5/5 Spouštím herní režim"
$pyw = Join-Path $GameDir ".venv\Scripts\pythonw.exe"
$script = Join-Path $GameDir "orion_herni_rezim.py"
$startup = Join-Path ([Environment]::GetFolderPath("Startup")) "ORION herní režim.lnk"
$lnk = $shell.CreateShortcut($startup)
$lnk.TargetPath = $pyw
$lnk.Arguments = "`"$script`""
$lnk.WorkingDirectory = $GameDir
$lnk.Description = "ORION: herní režim a hlídání výkonu PC"
$lnk.Save()
$desktop = Join-Path ([Environment]::GetFolderPath("Desktop")) "ORION stav PC.lnk"
$lnk = $shell.CreateShortcut($desktop)
$lnk.TargetPath = Join-Path $GameDir "Stav PC.cmd"
$lnk.WorkingDirectory = $GameDir
$lnk.Description = "ORION: co dělá herní režim a jak je na tom PC"
$lnk.Save()
# start it as the normal user (not as administrator): through Explorer
Start-Process explorer.exe -ArgumentList "`"$startup`""
Start-Sleep -Seconds 8
$running = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -and $_.CommandLine -like "*orion_herni_rezim.py*" }).Count -gt 0
if ($running) { Say "  Herní režim běží a spustí se po každém přihlášení." "Green" }
else { Say "  Herní režim se nespustil sám; spusť $GameDir\Spustit.cmd. Log: $GameDir\data\herni-rezim\herni-rezim.log" "Yellow" }

Head "Hotovo"
Say "ORION je odinstalovaný. Zůstal jen herní režim v $GameDir." "Green"
Say "Na ploše je zástupce 'ORION stav PC'. Hru přidáš přes $GameDir\Pridat hru.cmd."
if ($failed.Count) {
    Say "Tohle nešlo smazat (asi to něco drží otevřené; zkus to po restartu smazat ručně):" "Yellow"
    foreach ($f in $failed) { Say "  $f" "Yellow" }
}
Stop-Transcript | Out-Null
Copy-Item -LiteralPath $log (Join-Path $GameDir "odinstalace-log.txt") -Force -ErrorAction SilentlyContinue
Read-Host "Enter pro konec"
exit 0
