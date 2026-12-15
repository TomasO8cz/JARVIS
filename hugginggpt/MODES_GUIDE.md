# ORION modes: game, school, work, night

A mode decides where ORION sends its notifications; game mode also makes room on the PC for the game.

| Mode | Turns on | Notifications (default) |
|---|---|---|
| normal | otherwise | PC |
| game | a game you marked is running, or "game mode on" | all to the iPhone, nothing on the PC |
| school | "I'm at school until 14:30", or a (two-week) timetable | iPhone: urgent, calendar, reminders; the rest as a summary after school |
| work | during a shift event in the calendar, or "I'm at work" | iPhone: urgent, calendar, reminders, e-mail; the rest as a summary |
| night | 23:00–07:00 | urgent only; the rest as a summary in the morning |

Everything is in `configs/config.pc.yaml`, section `modes`. Per mode and per category (`urgent`, `calendar`, `reminder`, `email`, `jarvis` = finished tasks, `system`, `default` = the rest) choose `pc`, `phone`, `both`, `later` (summary when the mode ends) or `off`.

## 1. iPhone notifications (free, once)

1. Install **ntfy** from the App Store and allow notifications.
2. In `hugginggpt/server` run `python modes_setup.py phone`. It prints a secret topic and sends a test.
3. In ntfy tap **+**, enter the topic and server `https://ntfy.sh`.

Keep the topic secret: anyone who knows it can read the notifications (`--new-topic` makes a new one). You can also run your own ntfy server (`modes.phone.server`, `token`).

## 2. Games

Any .exe can be a game: say **"this is a game"** while it runs in front, **"add game cs2.exe"**, run `python modes_setup.py add "C:\Games\X\x.exe"`, or list it in `modes.game.games`. Remove: "remove game cs2.exe"; list: "list games".

**Unreal Engine** turns game mode on by itself (`UnrealEditor.exe` for UE5, `UE4Editor.exe` for UE4): High performance, higher priority and a free GPU, but other windows stay where they are and no app is closed, because you work in them. The list is `modes.game.heavy_apps` (`[]` turns it off).

While a game runs (each step can be switched off in `modes.game`, and all of it is undone after the game, even after a crash: `data/modes/restore.json`, manual `python modes_setup.py restore`):

- Ollama's model is unloaded from VRAM; ORION answers through Claude/ChatGPT and uses the local model only as a last resort (`local_llm_while_gaming`).
- Expert models run online instead of on the GPU; background work (e-mail watcher) waits.
- High performance power plan; the previous plan comes back unless you changed it meanwhile.
- The game gets `high` priority (never realtime); ORION, Ollama and models_server get below normal.
- Heavy background work is paused (suspended, then resumed): LoRA training (`train_lora.py`) by default, plus anything in `suspend_while_gaming`; a training that would start waits. models_server.py unloads its expert models. Windows services in `stop_services_while_gaming` are stopped (administrator only) and started again.
- Other windows are minimized to the taskbar (`minimize_other_windows`); nothing closes.
- Apps in `close_apps` (default Word, Excel, PowerPoint) are saved and closed: Office saves every document through COM (new ones to Documents\ORION\Uloženo před hrou) and quits only when all saved; other apps close like clicking X and stay open if they have unsaved work. After the game ORION offers to reopen them ("restore" / "don't restore"), per app `restore: ask|auto|never`; browsers come back with their tabs.
- The PC changes start `apply_delay_seconds` (5) after the signal, so PC control's performance monitor first reverts its own changes; during the game the monitor only watches temperatures.

No registry edits, no overclocking, no services stopped. For other apps' notifications turn on Windows' own *Settings → System → Notifications → Turn on do not disturb automatically → When playing a game*; ORION does not change that setting (Windows has no supported API for it).

## 3. School, work, night

- School by command ("I'm at school until 14:30"; without an end time at most `manual_max_hours`) or by a timetable with `cycle_start` and `week: 1|2` per block (or `week: odd|even`), plus `except_dates` for holidays. See the example in the config.
- Work follows calendar events whose title contains one of `modes.modes.work.calendar.keywords`.
- Precedence: a command or a game starting (whichever came later) → calendar → schedule → normal. "automatic mode" drops the command.

## 4. For other programs

The shared signal `data/modes/game_mode.json` (`modes/signal.py`: `game_active()`, `read_signal()`) says which mode is on and whether a game runs; models_server.py, train_lora.py and PC control read it. It is refreshed every 30 s and counts as off after 90 s without a refresh.

`POST /notify` (`{"category", "title", "text", "priority"}`) and `GET /mode` on the ORION server. Tests: `python -m pytest tests -q` in `server`.
