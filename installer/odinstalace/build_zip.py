"""Builds orion-herni-rezim.zip: ORION's game mode and performance monitor without the rest of ORION.

The uninstaller (odinstalovat-orion.ps1) unpacks it into "<ORION folder>\\Herni rezim".
Run after changing modes/, pc_control/ or orion_herni_rezim.py:
    python installer/odinstalace/build_zip.py
"""
import os
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.join(os.path.dirname(os.path.dirname(HERE)), "hugginggpt", "server")
OUT = os.path.join(HERE, "orion-herni-rezim.zip")

PACKAGES = ["apps", "modes", "pc_control"]  # apps: only for apps.common (texts, state files)
FILES = ["orion_herni_rezim.py", "modes_setup.py", os.path.join("configs", "config.pc.yaml")]
EXTRA = os.path.join(HERE, "herni-rezim")  # Stav PC.cmd, Spustit.cmd, Zastavit.cmd, Pridat hru.cmd
DOC = os.path.join(HERE, "NAVOD.md")


def build(out=OUT):
    fixed = (2026, 12, 15, 0, 0, 0)  # same bytes for the same files

    def add(z, path, name):
        info = zipfile.ZipInfo(name.replace(os.sep, "/"), fixed)
        info.compress_type = zipfile.ZIP_DEFLATED
        with open(path, "rb") as f:
            z.writestr(info, f.read())

    names = []
    with zipfile.ZipFile(out, "w") as z:
        for package in PACKAGES:
            for folder, dirs, files in os.walk(os.path.join(SERVER, package)):
                dirs[:] = sorted(d for d in dirs if d != "__pycache__")
                for f in sorted(files):
                    if f.endswith(".py"):
                        path = os.path.join(folder, f)
                        names.append(os.path.relpath(path, SERVER))
                        add(z, path, names[-1])
        for f in FILES:
            names.append(f)
            add(z, os.path.join(SERVER, f), f)
        for f in sorted(os.listdir(EXTRA)):
            names.append(f)
            add(z, os.path.join(EXTRA, f), f)
        if os.path.exists(DOC):
            names.append("NAVOD.md")
            add(z, DOC, "NAVOD.md")
    return names


if __name__ == "__main__":
    print(f"{OUT}: {len(build())} files")
