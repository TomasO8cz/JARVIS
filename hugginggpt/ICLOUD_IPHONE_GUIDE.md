# iCloud and iPhone in ORION

*[Česká verze](ICLOUD_IPHONE_NAVOD.md)*

ORION (name set by `assistant_name` in the config) uses only official Apple and Microsoft paths; the assistant never logs in to the Apple ID with unofficial libraries.

| Feature | Works? | How |
| - | - | - |
| iCloud Calendar (read, add, move, cancel) | yes | CalDAV + app-specific password; recurring events are read-only |
| Contacts (number, e-mail, birthday) | read-only | CardDAV + app-specific password |
| iPhone photos (newest, by day, count, open) | yes | iCloud for Windows photo folder |
| iCloud Drive (find, open, send a file to the iPhone) | yes | iCloud for Windows Drive folder |
| Incoming texts/iMessages, calls, app notifications | yes | Phone Link shows them in Windows; the assistant reads them and keeps them 14 days |
| Send a text | yes, always after confirmation | queued for the iPhone shortcut, or opened in Phone Link |
| Call | yes | Phone Link (`tel:`) |
| Siri voice control, files from the iPhone | yes | Apple Shortcuts + `iphone_bridge.py` |
| Group chats, pictures in messages, old message history | no | not supported by Phone Link for iPhone |
| Reminders, Notes, Find My, Health, reading messages from iCloud | no | no public Apple API |

Setup:
1. Install **iCloud for Windows**, turn on Photos and iCloud Drive.
2. Make an app-specific password at account.apple.com, run `python apps_setup.py login icloud`, set `apps.icloud.enabled: true` and add `icloud` to `apps.calendar.providers`.
3. Pair the iPhone in **Phone Link**; on the iPhone allow notifications, contacts and system notifications for the PC in Bluetooth settings.
4. `python iphone_bridge.py --new-token`, `python iphone_bridge.py`, `tailscale funnel --bg --set-path=/iphone localhost:8011`, then build the shortcuts described in the Czech guide (`/iphone/ask`, `/iphone/outbox`, `/iphone/file`, `/iphone/message`, `/iphone/event`, header `Authorization: Bearer <token>`).
5. `python apps_setup.py check`.

Messages are sent only after you say "send"/"pošli" (valid 10 minutes). Messages received through `/message` are stored, never run as commands.
