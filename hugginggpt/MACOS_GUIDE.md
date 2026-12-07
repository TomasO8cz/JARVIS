# ORION on a Mac

The assistant is now called ORION. The name can be changed at any time in `assistant_name` (configs/config.pc.yaml), and the Mac follows it, the installer's texts included.

ORION runs on macOS 13 Ventura and later. Apple Silicon Macs (M1 to M5) work best. Intel Macs work too, but the local model runs on the CPU, so it is slower. Every Windows feature has a macOS counterpart, and the Windows version is unchanged. Czech guide: [MACOS_NAVOD.md](MACOS_NAVOD.md).

## Install

1. Get the repository (Code → Download ZIP, or `git clone`).
2. In Finder, open `hugginggpt/macos` and double-click **Instalovat ORION.command** (if macOS warns about an unidentified developer: right-click → Open → Open), or run `./install_mac.sh` in Terminal.
3. The script installs Homebrew (asks for your Mac password), Python 3.12, Ollama, Node, Claude Code and Codex. It then picks and pulls the local model for your Mac's memory and sets ORION to start at login (LaunchAgents).
4. Sign in once: `claude` (your Pro plan) and `codex login` (ChatGPT).
5. Grant the permissions below, then check: `cd hugginggpt/server && .venv/bin/python pc_selftest.py`.

Options: `--experts` adds the local expert models (PyTorch on Metal, needs 24 GB+), `--tailscale` adds Tailscale for the iPhone, and `--no-models` skips the model download. You can re-run the script at any time to update. `./uninstall_mac.sh` removes the autostart but keeps your data and sign-ins.

## Hardware tiers (unified memory)

The GPU shares RAM with macOS and your apps, and Metal lets it use about two thirds by default. `configs/config.mac.yaml` sets `local.model: auto`:

| Mac memory | Local model | Context | Expert models |
|---|---|---|---|
| 8 GB | qwen3:4b | 4k | online |
| 16 GB | qwen3:8b (like the PC's RTX 4060) | 8k | online or one at a time |
| 24–36 GB | qwen3:14b | 16k | local (standard) |
| 48 GB+ | qwen3:32b | 32k | local (standard, full from 96 GB) |

The model comes from the same table as on the PC (`tiers.py`, unified-memory branch), sized by the Mac's memory instead of the graphics card's. Run `.venv/bin/python -m jarvis_platform.hardware` to see what ORION found. To use a different model, set `local.model` in `config.mac.yaml`.

## Permissions

ORION runs in the background as the Python path that the installer prints. In **System Settings → Privacy & Security**, allow it:

- **Full Disk Access**: Messages, calls and the Photos library.
- **Accessibility**: keyboard, mouse and app windows.
- **Screen Recording**: screenshots and operating apps through the screen.
- **Automation**: macOS asks by itself the first time ORION controls Messages, Music or System Events.

Then restart ORION: `launchctl kickstart -k gui/$(id -u)/cz.jarvis-assistant.server`. The Hub app reads the missing permissions from `GET /platform`.

## iPhone: real iMessage and calls

On a Mac signed in to the same Apple ID as the iPhone, ORION reads new iMessages, SMS and incoming or missed calls from the Mac itself, with names from Contacts. It sends a text through Messages only after you say "send", trying iMessage first and then SMS. Calls go through the iPhone via FaceTime (`apps.iphone.call_via` switches to FaceTime audio or video). On the iPhone, turn on Messages → **Text Message Forwarding** and Phone → **Calls on Other Devices** for this Mac.

## iCloud

- **Calendar and Contacts**: same as on the PC.
- **Photos**: read straight from the Photos library with real capture dates. With "Optimize Mac Storage", only the originals stored on the Mac are available.
- **iCloud Drive**: `~/Library/Mobile Documents/com~apple~CloudDocs`.

## Modes and Focus

The modes work as on the PC, and notifications go to Notification Center or to the iPhone through ntfy. Other apps can change Focus only through Shortcuts. Make one shortcut per mode with the action **Set Focus** (e.g. "ORION Focus Hraní"), then add `focus_shortcut: "ORION Focus Hraní"` to that mode in `config.mac.yaml`.

When game mode turns on, ORION unloads the local model, keeps the Mac awake with `caffeinate`, lowers Ollama and ORION, and politely quits listed apps (like Cmd+Q). macOS has no power plans, and raising a game's priority needs root, which ORION never uses. List games by process name, by app path (`/Applications/Game.app`), or say "tohle je hra" while one runs.

## Controlling the Mac

ORION handles volume, Wi-Fi, sleep, lock and shutdown (in 60 s, and "vrať to" cancels it). It also handles dark mode, the clipboard, app windows, System Settings panes, screenshots, typing, Cmd shortcuts and zsh commands. It installs apps through Homebrew after you confirm. Exact brightness needs the `brightness` tool, which the installer adds; without it, ORION presses the brightness keys. macOS has no command for mirroring or extending displays, so ORION opens Settings → Displays instead.

The same safety rules apply as on Windows. System folders and ORION itself are never changed. The keychain, Messages, Mail and browser profiles are private. `sudo`, `diskutil erase`, `csrutil`, `curl … | sh` and similar commands never run.

## Tested here vs. needs a real Mac

These parts are tested without a Mac (45 macOS tests in `tests/test_macos.py`):

- hardware tiers and the `base:` config
- the exact commands ORION runs (faked, nothing is executed)
- reading Messages, call history, Contacts and Photos from test databases with the same tables
- sending only after a confirmation
- Focus and caffeinate in game mode
- the launchd plists
- one full request from planning to AppleScript

These need checking on a real Mac (`pc_selftest.py`, `apps_setup.py check`):

- that macOS accepts the AppleScript and shows its permission prompts
- Retina scaling
- the output of `networksetup` and `system_profiler` on your macOS version
- actually sending an iMessage and placing a call

**.pkg/.dmg**: a package that opens without warnings must be signed and notarized through the paid Apple Developer Program (99 USD/year), so it waits for your approval. Until then, the install is the script and the double-clickable `.command` file.
