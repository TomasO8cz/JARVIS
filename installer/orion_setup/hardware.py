"""What this PC has: graphics card and its memory, RAM, processor, and the drives (SSD or HDD, free space).

Read through PowerShell (CIM/Storage cmdlets) and nvidia-smi; nothing is changed.
"""
import json
import os
import shutil
import subprocess
import sys

PS_SCRIPT = r"""
$ErrorActionPreference = 'SilentlyContinue'
$gpus = @()
$class = 'HKLM:\SYSTEM\ControlSet001\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}'
foreach ($key in Get-ChildItem $class) {
    $p = Get-ItemProperty $key.PSPath
    if ($p.DriverDesc) {
        $mem = $p.'HardwareInformation.qwMemorySize'
        if (-not $mem) { $mem = $p.'HardwareInformation.MemorySize' }
        if ($mem -is [byte[]]) { $mem = [BitConverter]::ToUInt32($mem, 0) }
        $gpus += [pscustomobject]@{ name = [string]$p.DriverDesc; vram_bytes = [double]$mem }
    }
}
if (-not $gpus) {
    foreach ($v in Get-CimInstance Win32_VideoController) {
        $gpus += [pscustomobject]@{ name = [string]$v.Name; vram_bytes = [double]$v.AdapterRAM }
    }
}
$cs = Get-CimInstance Win32_ComputerSystem
$cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
$os = Get-CimInstance Win32_OperatingSystem
$disks = @()
foreach ($vol in Get-Volume | Where-Object { $_.DriveType -eq 'Fixed' -and $_.DriveLetter }) {
    $media = 'Unknown'; $bus = ''
    $part = Get-Partition -DriveLetter $vol.DriveLetter
    if ($part) {
        $pd = Get-PhysicalDisk | Where-Object { $_.DeviceId -eq [string]$part.DiskNumber } | Select-Object -First 1
        if ($pd) { $media = [string]$pd.MediaType; $bus = [string]$pd.BusType }
    }
    $disks += [pscustomobject]@{ letter = [string]$vol.DriveLetter; label = [string]$vol.FileSystemLabel;
        size_bytes = [double]$vol.Size; free_bytes = [double]$vol.SizeRemaining; media = $media; bus = $bus }
}
[pscustomobject]@{
    gpus = @($gpus); ram_bytes = [double]$cs.TotalPhysicalMemory
    cpu = [string]$cpu.Name; cores = [int]$cpu.NumberOfCores; threads = [int]$cpu.NumberOfLogicalProcessors
    os = [string]$os.Caption; os_build = [string]$os.BuildNumber; disks = @($disks)
    system_drive = [string]$env:SystemDrive
} | ConvertTo-Json -Depth 4 -Compress
"""

GB = 1024 ** 3


def run_powershell(script, timeout=120):
    out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                          "-Command", script], capture_output=True, text=True, timeout=timeout,
                         encoding="utf-8", errors="replace")
    return out.stdout


def nvidia_smi():
    exe = shutil.which("nvidia-smi") or r"C:\Windows\System32\nvidia-smi.exe"
    if not os.path.exists(exe) and not shutil.which("nvidia-smi"):
        return ""
    try:
        return subprocess.run([exe, "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"],
                              capture_output=True, text=True, timeout=30).stdout
    except Exception:
        return ""


def vendor_of(name):
    n = (name or "").lower()
    if "nvidia" in n or "geforce" in n or "rtx" in n or "quadro" in n:
        return "nvidia"
    if "amd" in n or "radeon" in n:
        return "amd"
    if "intel" in n or "arc" in n:
        return "intel"
    return "other"


def as_list(value):
    """ConvertTo-Json in Windows PowerShell 5.1 writes a one-item array as a plain object."""
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def parse(raw_json, smi_csv=""):
    """Turns the PowerShell JSON and the nvidia-smi output into the hardware dict the plan uses."""
    data = json.loads(raw_json) if raw_json and raw_json.strip() else {}
    gpus = []
    for g in as_list(data.get("gpus")):
        name = (g.get("name") or "").strip()
        if not name or "basic display" in name.lower() or "remote" in name.lower() or "virtual" in name.lower():
            continue
        gpus.append({"name": name, "vendor": vendor_of(name), "vram_gb": round((g.get("vram_bytes") or 0) / GB, 1),
                     "driver": ""})
    # nvidia-smi knows the real VRAM (the registry/WMI value can be capped at 4 GB).
    smi = [line.split(",") for line in (smi_csv or "").strip().splitlines() if line.count(",") >= 1]
    for row in smi:
        name, mem = row[0].strip(), row[1].strip()
        driver = row[2].strip() if len(row) > 2 else ""
        vram = float(round(float(mem) / 1024)) if mem.replace(".", "").isdigit() else 0  # whole GB, like tiers.py
        match = next((g for g in gpus if g["vendor"] == "nvidia"), None)
        if match:
            match.update(name=name, vram_gb=vram or match["vram_gb"], driver=driver)
        else:
            gpus.append({"name": name, "vendor": "nvidia", "vram_gb": vram, "driver": driver})
    # The best card first: NVIDIA (CUDA), then by memory.
    gpus.sort(key=lambda g: (g["vendor"] != "nvidia", -g["vram_gb"]))
    disks = []
    for d in as_list(data.get("disks")):
        media = (d.get("media") or "Unknown").upper()
        bus = (d.get("bus") or "").upper()
        kind = "SSD" if media == "SSD" or bus == "NVME" else "HDD" if media == "HDD" else "UNKNOWN"
        disks.append({"letter": (d.get("letter") or "").strip(":").upper(), "label": d.get("label") or "",
                      "size_gb": round((d.get("size_bytes") or 0) / GB, 1), "free_gb": round((d.get("free_bytes") or 0) / GB, 1),
                      "kind": kind, "nvme": bus == "NVME"})
    disks.sort(key=lambda d: d["letter"])
    return {
        "gpus": gpus,
        "gpu": gpus[0] if gpus else None,
        "cuda": bool(gpus and gpus[0]["vendor"] == "nvidia"),
        "ram_gb": round((data.get("ram_bytes") or 0) / GB, 1),
        "cpu": (data.get("cpu") or "").strip(), "cores": data.get("cores") or 0, "threads": data.get("threads") or 0,
        "os": data.get("os") or "", "os_build": str(data.get("os_build") or ""),
        "disks": disks,
        "system_drive": (data.get("system_drive") or "C:").strip(":").upper(),
    }


def detect():
    if sys.platform != "win32":
        raise RuntimeError("hardware detection runs on Windows")
    return parse(run_powershell(PS_SCRIPT), nvidia_smi())


def describe(hw, t):
    gpu = hw.get("gpu")
    lines = [
        t("Procesor", "Processor") + f": {hw['cpu']} ({hw['cores']} " + t("jader", "cores") + ")",
        f"RAM: {hw['ram_gb']:.0f} GB",
        t("Grafika", "Graphics") + ": " + (f"{gpu['name']} ({gpu['vram_gb']:.0f} GB VRAM)" if gpu else t("nenalezena", "not found")),
    ]
    for d in hw["disks"]:
        lines.append(t("Disk", "Drive") + f" {d['letter']}: {d['kind']}{' NVMe' if d['nvme'] else ''}, "
                     + t(f"volno {d['free_gb']:.0f} z {d['size_gb']:.0f} GB", f"{d['free_gb']:.0f} of {d['size_gb']:.0f} GB free"))
    return lines
