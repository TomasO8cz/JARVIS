# Jarvis installer for Windows (bootstrap). One line in PowerShell:
#
#   irm https://raw.githubusercontent.com/TomasO8cz/JARVIS/main/installer/install.ps1 | iex
#
# or with options:
#   & ([scriptblock]::Create((irm https://raw.githubusercontent.com/TomasO8cz/JARVIS/main/installer/install.ps1))) -Lang en
#
# It gets Git and uv (Python manager) if missing, downloads the Jarvis code (or takes it from a
# USB bundle), installs Python 3.10 and hands over to the installer wizard (installer/jarvis_setup),
# which asks a few questions and sets up everything else. Safe to run again: it continues where it
# stopped. No administrator rights needed (Windows may ask once for a program such as Git).
#
# This file is ASCII only on purpose: `irm | iex` and Windows PowerShell 5.1 read it reliably.
param(
    [string]$Lang = "",
    [string]$InstallDir = "",
    [string]$Branch = "",
    [string]$Bundle = "",
    [string]$Command = "install",
    [string]$Repo = "https://github.com/TomasO8cz/JARVIS.git",
    [switch]$Pause,
    [Parameter(ValueFromRemainingArguments = $true)][string[]]$Rest
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch {}

# Until the installer is on main, it comes from this branch (checked automatically).
$FallbackBranch = "claude/project-thread-qgfa60"
$RawBase = "https://raw.githubusercontent.com/TomasO8cz/JARVIS"

# Run through `irm | iex` there is no script file, and `exit` would close the user's window.
$Piped = -not $PSCommandPath

function Say([string]$cs, [string]$en) { if ($script:Lang -eq "en") { Write-Host $en } else { Write-Host $cs } }
function Fail([string]$cs, [string]$en) {
    Write-Host ""
    if ($script:Lang -eq "en") { Write-Host $en -ForegroundColor Red } else { Write-Host $cs -ForegroundColor Red }
    if ($Pause) { Read-Host "Enter" | Out-Null }
    if ($script:Piped) { throw "Jarvis install stopped." } else { exit 1 }
}
function Refresh-Path {
    $machine = [Environment]::GetEnvironmentVariable("Path", "Machine")
    $user = [Environment]::GetEnvironmentVariable("Path", "User")
    $extra = @("$env:USERPROFILE\.local\bin", "$env:ProgramFiles\Git\cmd", "$env:LOCALAPPDATA\Jarvis\mingit\cmd")
    $env:Path = (@($machine, $user) + $extra + @($env:Path) | Where-Object { $_ }) -join ";"
}
function Have([string]$name) { return [bool](Get-Command $name -ErrorAction SilentlyContinue) }

# --- language -----------------------------------------------------------------------------
if (-not $Lang) {
    if ($env:JARVIS_LANG) { $Lang = $env:JARVIS_LANG }
    else {
        Write-Host ""
        Write-Host "Jarvis - instalace / install"
        Write-Host "  1) Cestina"
        Write-Host "  2) English"
        $choice = Read-Host "1/2 [1]"
        $Lang = if ($choice -eq "2") { "en" } else { "cs" }
    }
}
$Lang = if ($Lang -like "en*") { "en" } else { "cs" }
$env:JARVIS_LANG = $Lang

if (-not [Environment]::Is64BitOperatingSystem) { Fail "Jarvis potrebuje 64bitova Windows." "Jarvis needs 64-bit Windows." }
if ([Environment]::OSVersion.Version.Major -lt 10) { Fail "Jarvis potrebuje Windows 10 nebo 11." "Jarvis needs Windows 10 or 11." }

Say "`n== Jarvis: priprava instalace ==" "`n== Jarvis: preparing the install =="
Refresh-Path

# --- offline bundle (USB) ----------------------------------------------------------------
if (-not $Bundle -and $PSScriptRoot -and (Test-Path (Join-Path $PSScriptRoot "bundle.json"))) { $Bundle = $PSScriptRoot }
if ($Bundle) {
    $Bundle = (Resolve-Path $Bundle).Path.TrimEnd("\")
    if (-not (Test-Path (Join-Path $Bundle "bundle.json"))) { $Bundle = "" }
}
if ($Bundle) { Say "Offline balicek: $Bundle" "Offline bundle: $Bundle" }

# --- Git ------------------------------------------------------------------------------------
if (-not (Have git)) {
    Say "Instaluji Git..." "Installing Git..."
    if (Have winget) {
        winget install --id Git.Git -e --source winget --silent --accept-source-agreements --accept-package-agreements --disable-interactivity | Out-Host
        Refresh-Path
    }
    if (-not (Have git)) {
        # portable MinGit, no installer and no admin rights
        $rel = Invoke-RestMethod "https://api.github.com/repos/git-for-windows/git/releases/latest" -Headers @{ "User-Agent" = "jarvis-installer" }
        $asset = $rel.assets | Where-Object { $_.name -match '^MinGit-[\d\.]+-64-bit\.zip$' } | Select-Object -First 1
        if (-not $asset) { Fail "Git se nepodarilo stahnout. Nainstaluj ho z https://git-scm.com a spust instalaci znovu." "Could not download Git. Install it from https://git-scm.com and run the install again." }
        $zip = Join-Path $env:TEMP "mingit.zip"
        Invoke-WebRequest $asset.browser_download_url -OutFile $zip -UseBasicParsing
        $target = "$env:LOCALAPPDATA\Jarvis\mingit"
        New-Item -ItemType Directory -Force $target | Out-Null
        Expand-Archive $zip -DestinationPath $target -Force
        $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
        if ($userPath -notlike "*$target\cmd*") { [Environment]::SetEnvironmentVariable("Path", "$userPath;$target\cmd", "User") }
        Refresh-Path
    }
    if (-not (Have git)) { Fail "Git chybi." "Git is missing." }
}

# --- uv (Python manager) and Python 3.10 ------------------------------------------------
if (-not (Have uv)) {
    Say "Instaluji uv (spravce Pythonu)..." "Installing uv (Python manager)..."
    $env:UV_NO_MODIFY_PATH = $null
    Invoke-RestMethod https://astral.sh/uv/install.ps1 | Invoke-Expression
    Refresh-Path
    if (-not (Have uv)) { Fail "uv se nepodarilo nainstalovat (https://docs.astral.sh/uv)." "Could not install uv (https://docs.astral.sh/uv)." }
}
$env:JARVIS_UV = (Get-Command uv).Source
& uv python install 3.10 | Out-Host
$python = (& uv python find 3.10).Trim()
if (-not $python -or -not (Test-Path $python)) { Fail "Python 3.10 se nepodarilo nainstalovat." "Could not install Python 3.10." }

# --- the Jarvis code ---------------------------------------------------------------------
$here = if ($PSScriptRoot) { Split-Path $PSScriptRoot -Parent } else { "" }
if (-not $InstallDir -and $here -and (Test-Path (Join-Path $here ".git")) -and (Test-Path (Join-Path $PSScriptRoot "jarvis_setup"))) {
    $InstallDir = $here  # run from an existing Jarvis folder
}
if (-not $InstallDir) { $InstallDir = "$env:SystemDrive\Jarvis" }
try { New-Item -ItemType Directory -Force $InstallDir | Out-Null }
catch { $InstallDir = "$env:USERPROFILE\Jarvis"; New-Item -ItemType Directory -Force $InstallDir | Out-Null }

if (-not $Branch) {
    $Branch = "main"
    try { Invoke-WebRequest "$RawBase/main/installer/jarvis_setup/main.py" -Method Head -UseBasicParsing | Out-Null }
    catch { $Branch = $FallbackBranch }
}

if (-not (Test-Path (Join-Path $InstallDir ".git"))) {
    if ((Get-ChildItem $InstallDir -Force | Measure-Object).Count -gt 0) {
        Fail "Slozka $InstallDir neni prazdna. Zvol jinou: -InstallDir D:\Jarvis" "Folder $InstallDir is not empty. Pick another one: -InstallDir D:\Jarvis"
    }
    if ($Bundle -and (Test-Path (Join-Path $Bundle "repo.bundle"))) {
        Say "Kopiruji kod Jarvise z USB..." "Copying the Jarvis code from the USB drive..."
        git -c core.longpaths=true clone (Join-Path $Bundle "repo.bundle") $InstallDir
        if ($LASTEXITCODE -ne 0) { Fail "Kopie kodu selhala." "Copying the code failed." }
        git -C $InstallDir remote set-url origin $Repo
    } else {
        Say "Stahuji kod Jarvise ($Branch)..." "Downloading the Jarvis code ($Branch)..."
        git -c core.longpaths=true clone --branch $Branch $Repo $InstallDir
        if ($LASTEXITCODE -ne 0) { Fail "Stazeni kodu selhalo (internet?). Spust instalaci znovu." "Downloading the code failed (internet?). Run the install again." }
    }
    git -C $InstallDir config core.longpaths true
}

# --- hand over to the wizard ---------------------------------------------------------------
$env:PYTHONPATH = Join-Path $InstallDir "installer"
$env:PYTHONUTF8 = "1"
$arguments = @("-m", "jarvis_setup", $Command, "--root", $InstallDir, "--lang", $Lang)
if ($Bundle) { $arguments += @("--bundle", $Bundle) }
if ($Rest) { $arguments += $Rest }
& $python @arguments
$code = $LASTEXITCODE
if ($Pause) { Read-Host "`nEnter" | Out-Null }
if (-not $Piped) { exit $code }
