# The assistant controls the PC

The `pc-control` task lets the assistant work with files and folders, programs, Windows settings
(sound, brightness, Wi-Fi, power, display, dark mode, settings pages), the clipboard, screenshots and
shell commands, and operate any app with mouse and keyboard by looking at the screen (Claude with screenshots).
Czech version with examples: [PC_NAVOD.md](PC_NAVOD.md).

Setup: `pip install -r requirements.txt`, keep `pc_control.enabled: true` in `configs/config.pc.yaml`,
run `python pc_selftest.py` on the PC (read-only checks), and run the assistant as a normal user, not as administrator.

Safety (enforced in code, `pc_control/policy.py`):
- Reversible steps run without asking and can be undone with "undo" / "vrať to".
- Irreversible or risky steps wait for "yes 1234" / "ano 1234" (random code, 10 minutes, three wrong codes
  cancel): deleting, closing programs, shutdown, Wi-Fi off, installing, changing commands, running executables,
  reading private files, and in apps sending, deleting, paying, buying, installing, publishing (every click in banking windows).
- Forbidden: Windows, program and the assistant's own folders, disk formatting, boot changes, disabling antivirus,
  adding users, download-and-run commands, system processes.
- Plans from the local model or ChatGPT are always checked by Claude; if Claude cannot check them, every change asks first.
- Every step is logged in `data/pc/actions.jsonl`; deleted files stay in `data/pc/trash` for 30 days.
- "stop" or moving the mouse into a screen corner stops it at once. Passwords, PINs and codes are never typed.

Full system access (`system_access: full`, on by default for Tomáš): HKLM registry, services, power plans, GPU power limit,
Windows and program folders, drivers and admin commands. A restore point is made before the first system change of a task;
registry values are backed up and services remembered so "undo" works; deep changes still ask; disk formatting, deleting
restore points, Windows passwords (SAM), essential services and the assistant's own config and log stay forbidden.
Run `start_as_admin.ps1` once as administrator so it starts elevated at sign-in without UAC prompts. The installer (`ORIONSetup.exe`) sets up the same "ORION (spravce)" task itself unless you opt out.

Performance monitor (`pc_control.monitor`): every 15 s CPU, RAM, disks, GPU load/temperature/VRAM/throttling, CPU temperature
(with LibreHardwareMonitor) and frozen windows. Reversible fixes run on their own and are put back once the PC is fine
(lower priority of a greedy background program, unload the local model, Balanced plan, lower GPU power limit); closing
apps and cleaning temp files are proposed with a code. While game mode is on (shared signal `data/modes/game_mode.json`)
the monitor changes nothing, never touches the game and only sends urgent alerts; "stav PC" shows the status.

Overloaded PC (CPU over 90 % or RAM over 92 % for 2 min, not during game mode): ORION says it aloud on the PC (never the
code) and sends the same proposal with a code to the phone and the chat: save and close the heaviest apps one by one.
You can also do it yourself if the PC is not frozen. After "ano <code>" it focuses each window, saves (Ctrl+S, not in
browsers or players) and closes it; a "Save as" or "Do you want to save" question is left open for you.
