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
