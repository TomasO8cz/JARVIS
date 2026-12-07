"""Self-test of PC control on your Windows PC. It only reads things or changes them and puts them
straight back (volume, clipboard); it never deletes, closes, sends or installs anything.

    python pc_selftest.py

Each line says OK or what is missing (usually a package: pip install -r requirements.txt).
"""
import os
import sys
import tempfile
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

RESULTS = []


def check(name, fn):
    start = time.time()
    try:
        detail = fn()
        RESULTS.append(True)
        print(f"OK    {name}" + (f": {detail}" if detail else "") + f"  ({time.time() - start:.1f} s)")
    except Exception as e:
        RESULTS.append(False)
        print(f"CHYBA {name}: {e}")
        if "-v" in sys.argv:
            traceback.print_exc()


def main():
    if sys.platform != "win32":
        sys.exit("Tento samotest je pro Windows.")
    from pc_control.system_windows import WindowsSystem
    from pc_control import known_folders
    from pc_control.policy import Policy, READ, FORBIDDEN, classify_command
    s = WindowsSystem()
    print(f"Spuštěno jako správce: {'ANO – doporučuji spouštět JARVIS jako běžný uživatel' if s.is_admin() else 'ne (správně)'}")

    check("Známé složky", lambda: ", ".join(f"{k}={v}" for k, v in known_folders().items()))

    def volume():
        level, muted = s.get_volume()
        s.set_volume(level)  # same value back
        return f"{level} %{' (ztlumeno)' if muted else ''}"
    check("Hlasitost (pycaw)", volume)
    check("Jas (screen-brightness-control)", lambda: f"{s.get_brightness()} %")
    check("Wi-Fi (netsh)", lambda: s.wifi_status())
    check("Sítě v dosahu", lambda: ", ".join(s.wifi_networks()[:5]) or "žádné")

    def clipboard():
        old = s.get_clipboard()
        s.set_clipboard("JARVIS selftest ěščřžýáíé")
        ok = s.get_clipboard() == "JARVIS selftest ěščřžýáíé"
        s.set_clipboard(old or "")
        if not ok:
            raise RuntimeError("schránka nevrátila zapsaný text")
        return "zápis a čtení i s diakritikou, původní obsah vrácen"
    check("Schránka (pyperclip)", clipboard)

    def screenshot():
        path = os.path.join(tempfile.gettempdir(), "jarvis-selftest.png")
        w, h = s.screenshot(path)
        os.remove(path)
        return f"{w}x{h}"
    check("Snímek obrazovky (pyautogui)", screenshot)
    check("Okna (pywinauto)", lambda: f"{len(s.list_windows())} oken, aktivní: {s.foreground_title()}")
    check("Ovládací prvky aktivního okna (UI Automation)", lambda: f"{len(s.ui_elements())} prvků")
    check("Tmavý režim (registr)", lambda: "zapnutý" if s.get_dark_mode() else "vypnutý")
    check("Grafická karta (nvidia-smi)", lambda: s.gpu_info())
    check("PowerShell", lambda: s.run_command("Get-Date -Format 'dd.MM.yyyy HH:mm'", timeout=30)[1].strip())
    check("winget", lambda: s.winget(["--version"], timeout=30)[1].strip())

    check("Režimy napájení (powercfg)", lambda: ", ".join(p["name"] + (" *" if p["active"] else "") for p in s.power_plans().values()))
    check("Grafika – teplota, VRAM, škrcení", lambda: s.gpu_stats())
    check("Teplota procesoru (LibreHardwareMonitor)", lambda: s.cpu_temperature() or "není k dispozici – spusť LibreHardwareMonitor")
    check("Neodpovídající okna", lambda: s.hung_windows() or "žádná")
    check("Registr (čtení)", lambda: s.registry_get(r"HKCU\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize", "AppsUseLightTheme"))
    check("Služby (psutil)", lambda: f"{len(s.services())} služeb")
    check("Priorita procesu", lambda: s.get_priority(os.getpid()))

    def processes():
        import psutil
        return f"{len(psutil.pids())} procesů"
    check("Procesy (psutil)", processes)

    def safety():
        p = Policy({}, os.path.dirname(os.path.abspath(__file__)))
        assert p.change_risk(os.environ.get("SystemRoot", r"C:\Windows") + r"\System32\x.dll")[0] == FORBIDDEN
        assert p.change_risk(os.path.join(os.path.dirname(os.path.abspath(__file__)), "configs", "x.yaml"))[0] == FORBIDDEN
        assert classify_command("format C:")[0] == FORBIDDEN
        assert classify_command("Get-Process")[0] == READ
        return "Windows, programy i JARVIS jsou chráněné"
    check("Bezpečnostní pravidla", safety)

    print(f"\n{sum(RESULTS)} z {len(RESULTS)} v pořádku.")
    print("Pro ovládání myší můžeš kdykoli zastavit JARVIS přesunutím myši do rohu obrazovky.")


if __name__ == "__main__":
    main()
