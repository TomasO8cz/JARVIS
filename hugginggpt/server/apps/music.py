"""Music: Spotify (Web API) and the Windows media keys.

- Media keys (play/pause, next, previous, volume, mute) work with any player on Windows:
  Spotify, YouTube in the browser, VLC, Windows Media Player... No sign-in.
- Spotify adds: play a song, artist, album or playlist by name, add to queue, what is
  playing, shuffle, repeat, exact volume. Spotify's Web API controls playback only for
  Spotify Premium accounts, and since February 2026 a developer app also needs its owner
  to have Premium. Without Premium, JARVIS opens the search in the Spotify app instead.

Spotify setup (once, see README): create an app at https://developer.spotify.com/dashboard
with the redirect URI http://127.0.0.1:8888/callback and the Web API, put its Client ID into
`apps.spotify.client_id`, then run `python apps_setup.py login spotify`.
"""
import asyncio
import os
import re
import sys
import time
from urllib.parse import quote

from .common import AppError, ask_json, assistant_name, tr

SPOTIFY_SCOPES = "user-read-playback-state user-modify-playback-state user-read-currently-playing"

# Windows virtual-key codes of the media keys.
VK = {"next": 0xB0, "previous": 0xB1, "stop": 0xB2, "toggle": 0xB3,
      "mute": 0xAD, "volume_down": 0xAE, "volume_up": 0xAF}

SYSTEM = """You control music on the user's PC. Turn the request (Czech or English) into ONLY a JSON object:
{"action": one of "play", "pause", "toggle", "next", "previous", "volume_up", "volume_down", "set_volume", "mute",
 "play_query", "queue", "now_playing", "shuffle", "repeat",
 "query": what to play or queue (song, artist, album or playlist name) or "",
 "kind": "track", "artist", "album" or "playlist" (for play_query/queue; "track" if unsure),
 "volume": 0-100 for set_volume, "steps": how many steps for volume_up/volume_down (default 2),
 "state": true/false for shuffle, "off"/"track"/"context" for repeat}
"play" resumes; "play_query" starts something specific ("pusť Queen", "pusť playlist Na běhání")."""

# Fast path without the LLM for the commands people say most.
QUICK = [
    (r"(dalsi|další|next|preskoc|přeskoč|skip)( (pisnicka|písnička|pisnicku|písničku|song|track|skladba|skladbu|this song|this track))?", "next"),
    (r"(predchozi|předchozí|previous|zpet|zpět|back|go back)( (pisnicka|písnička|pisnicku|písničku|song|track|skladba|skladbu))?", "previous"),
    (r"(pauza|pauzni|pauzni to|pozastav|pozastav hudbu|zastav hudbu|stop music|pause|pause music|pause it|stop|stop it|stopni (to|hudbu))", "pause"),
    (r"(pokracuj|pokračuj|resume|play|play music|hraj|pust hudbu|pusť hudbu|pust to|pusť to|continue)", "play"),
    (r"(hlasit[eě]ji|zesil|zesil to|volume up|louder|turn it up)", "volume_up"),
    (r"(ti[sš]eji|ztlum|ztlum to|volume down|quieter|turn it down)", "volume_down"),
    (r"(ztlumit|mute|vypni zvuk)", "mute"),
]


def quick_action(text):
    clean = re.sub(r"[!?.,]", "", text.strip().lower())
    name = re.escape(assistant_name().lower())
    clean = re.sub(rf"^(hej |hey |ok )?{name}(i|e|u)?\s+", "", clean)  # "Jarvisi, další" (Czech vocative too)
    clean = re.sub(r"\s+(prosim|prosím|please)$", "", clean)
    for pattern, action in QUICK:
        if re.fullmatch(pattern, clean):
            return action
    return None


MAC_PLAYERS = ("Spotify", "Music")  # the Spotify app and Apple Music, controlled through AppleScript
MAC_PLAYER_COMMANDS = {"play": "play", "pause": "pause", "toggle": "playpause", "next": "next track",
                       "previous": "previous track"}
MAC_RUNNING = 'on run argv\nreturn application (item 1 of argv) is running\nend run'
MAC_NOW_PLAYING = {
    "Spotify": 'tell application "Spotify" to if player state is not stopped then return (name of current track) & " – " & (artist of current track)',
    "Music": 'tell application "Music" to if player state is not stopped then return (name of current track) & " – " & (artist of current track)',
}
MAC_VOLUME_STEP = ('on run argv\nset v to (output volume of (get volume settings)) + ((item 1 of argv) as integer)\n'
                   'if v < 0 then set v to 0\nif v > 100 then set v to 100\nset volume output volume v\nend run')
MAC_MUTE_TOGGLE = 'set volume output muted (not (output muted of (get volume settings)))'


def mac_player(action):
    """macOS: control the running player (Spotify app first, then Apple Music). None when none runs."""
    import jarvis_platform as plat
    for player in MAC_PLAYERS:
        try:
            if plat.osascript(MAC_RUNNING, player, timeout=10) != "true":
                continue
            if action == "now_playing":
                title = plat.osascript(MAC_NOW_PLAYING[player], timeout=10)
                return (tr(f"Hraje ({player}): ", f"Playing ({player}): ") + title + ".") if title else None
            plat.osascript(f'tell application "{player}" to {MAC_PLAYER_COMMANDS[action]}', timeout=10)
        except plat.CommandError:
            continue
        return {"play": tr("Přehrávám", "Playing"), "pause": tr("Pozastaveno", "Paused"), "toggle": "Play/Pause",
                "next": tr("Další skladba", "Next track"), "previous": tr("Předchozí skladba", "Previous track")}[action] + f" ({player})."
    return None


def mac_media_key(action, times=1):
    import jarvis_platform as plat
    try:
        if action in ("volume_up", "volume_down"):
            plat.osascript(MAC_VOLUME_STEP, (3 if action == "volume_up" else -3) * max(1, times), timeout=10)
        elif action == "mute":
            plat.osascript(MAC_MUTE_TOGGLE, timeout=10)
        elif mac_player(action) is None:
            raise AppError(tr("Nehraje žádný přehrávač (Spotify ani Hudba).", "No player is running (Spotify or Music)."))
    except plat.CommandError as e:
        raise AppError(str(e))


def press_media_key(action, times=1):
    import jarvis_platform as plat
    if plat.is_mac():
        return mac_media_key(action, times)
    if sys.platform != "win32":
        raise AppError(tr("Mediální klávesy fungují jen ve Windows.", "Media keys work on Windows only."))
    import ctypes
    user32 = ctypes.windll.user32
    for _ in range(max(1, times)):
        user32.keybd_event(VK[action], 0, 1, 0)      # KEYEVENTF_EXTENDEDKEY
        user32.keybd_event(VK[action], 0, 1 | 2, 0)  # ... | KEYEVENTF_KEYUP
        time.sleep(0.05)


def open_uri(uri):
    import jarvis_platform as plat
    if plat.is_mac():
        plat.open_target(uri)  # the Spotify app registers spotify: on macOS too
    elif sys.platform == "win32":
        os.startfile(uri)  # opens the Spotify app at this URI
    else:
        raise AppError(tr("Otevření Spotify funguje jen ve Windows.", "Opening Spotify works on Windows only."))


def media_session(action):
    """Control the player Windows shows in its media overlay (Spotify app, browser, VLC...)
    through the System Media Transport Controls. Needs the optional packages
    winrt-Windows.Media.Control and winrt-Windows.Foundation; returns None when they are
    missing or no player is open, and the media keys are used instead.
    On macOS the running Spotify app or Apple Music is asked directly through AppleScript."""
    import jarvis_platform as plat
    if plat.is_mac():
        return mac_player(action)
    if sys.platform != "win32":
        return None
    try:
        from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Manager
    except ImportError:
        return None

    async def run():
        session = (await Manager.request_async()).get_current_session()
        if session is None:
            return None
        app = session.source_app_user_model_id or tr("přehrávač", "player")
        if action == "now_playing":
            info = await session.try_get_media_properties_async()
            if not info or not info.title:
                return None
            return tr(f"Hraje ({app}): ", f"Playing ({app}): ") + info.title + (f" – {info.artist}" if info.artist else "") + "."
        ok = await {"play": session.try_play_async, "pause": session.try_pause_async,
                    "toggle": session.try_toggle_play_pause_async, "next": session.try_skip_next_async,
                    "previous": session.try_skip_previous_async}[action]()
        if not ok:
            return None
        return {"play": tr("Přehrávám", "Playing"), "pause": tr("Pozastaveno", "Paused"), "toggle": "Play/Pause",
                "next": tr("Další skladba", "Next track"), "previous": tr("Předchozí skladba", "Previous track")}[action] + f" ({app})."

    try:
        return asyncio.run(run())
    except Exception:
        return None


class Music:
    def __init__(self, settings, logger):
        self.settings = settings.get("spotify") or {}
        self.data_dir = settings.get("data_dir", "data/apps")
        self.logger = logger
        self._client = None

    # --- Spotify -------------------------------------------------------------------
    def spotify_enabled(self):
        return bool(self.settings.get("client_id"))

    def auth_manager(self, open_browser=False):
        from spotipy.cache_handler import CacheFileHandler
        from spotipy.oauth2 import SpotifyPKCE
        return SpotifyPKCE(client_id=self.settings["client_id"],
                           redirect_uri=self.settings.get("redirect_uri") or "http://127.0.0.1:8888/callback",
                           scope=SPOTIFY_SCOPES, open_browser=open_browser,
                           cache_handler=CacheFileHandler(cache_path=os.path.join(self.data_dir, "spotify_token.json")))

    def spotify(self):
        if self._client is None:
            import spotipy
            auth = self.auth_manager()
            if not auth.validate_token(auth.cache_handler.get_cached_token()):
                raise AppError(tr("Spotify není připojené. Spusť na PC: python apps_setup.py login spotify",
                                  "Spotify is not connected. On the PC run: python apps_setup.py login spotify"))
            self._client = spotipy.Spotify(auth_manager=auth, requests_timeout=15, retries=1)
        return self._client

    def _device(self, sp):
        """The device to play on: the active one, the configured one, or this PC."""
        devices = sp.devices().get("devices", [])
        if not devices and (sys.platform == "win32" or sys.platform == "darwin"):
            open_uri("spotify:")  # start the Spotify app, then wait for it to show up
            for _ in range(10):
                time.sleep(1.5)
                devices = sp.devices().get("devices", [])
                if devices:
                    break
        if not devices:
            raise AppError(tr("Spotify neběží na žádném zařízení. Otevři Spotify na PC nebo v telefonu.",
                              "Spotify is not running on any device. Open Spotify on the PC or the phone."))
        wanted = (self.settings.get("device_name") or "").lower()
        for d in devices:
            if wanted and wanted in d["name"].lower():
                return d
        active = [d for d in devices if d.get("is_active")]
        if active:
            return active[0]
        computers = [d for d in devices if d.get("type") == "Computer"]
        return (computers or devices)[0]

    def _search(self, sp, query, kind):
        kind = kind if kind in ("track", "artist", "album", "playlist") else "track"
        items = sp.search(q=query, type=kind, limit=5).get(kind + "s", {}).get("items", [])
        items = [i for i in items if i]
        if not items:
            raise AppError(tr(f"Na Spotify jsem nenašel „{query}“.", f"I found nothing for \"{query}\" on Spotify."))
        item = items[0]
        artists = ", ".join(a["name"] for a in item.get("artists", [])) if kind in ("track", "album") else ""
        return item, kind, (f"{item['name']} – {artists}" if artists else item["name"])

    def _spotify_action(self, command):
        import spotipy
        sp = self.spotify()
        action = command["action"]
        try:
            if action == "now_playing":
                current = sp.current_playback()
                if not current or not current.get("item"):
                    return tr("Na Spotify teď nic nehraje.", "Nothing is playing on Spotify.")
                item = current["item"]
                artists = ", ".join(a["name"] for a in item.get("artists", []))
                state = tr("Hraje", "Playing") if current.get("is_playing") else tr("Pozastaveno", "Paused")
                device, volume = current['device']['name'], current['device'].get('volume_percent')
                return tr(f"{state}: {item['name']} – {artists} (zařízení {device}, hlasitost {volume} %).",
                          f"{state}: {item['name']} – {artists} (device {device}, volume {volume}%).")
            device = self._device(sp)
            device_id = device["id"]
            if action == "play_query":
                item, kind, label = self._search(sp, command["query"], command.get("kind"))
                if kind == "track":
                    sp.start_playback(device_id=device_id, uris=[item["uri"]])
                else:
                    sp.start_playback(device_id=device_id, context_uri=item["uri"])
                return tr(f"Pouštím na Spotify: {label} ({device['name']}).", f"Playing on Spotify: {label} ({device['name']}).")
            if action == "queue":
                item, kind, label = self._search(sp, command["query"], "track")
                sp.add_to_queue(item["uri"], device_id=device_id)
                return tr(f"Přidáno do fronty: {label}.", f"Added to the queue: {label}.")
            if action == "play":
                sp.start_playback(device_id=device_id)
                return tr("Pokračuju v přehrávání.", "Resuming playback.")
            if action == "pause":
                sp.pause_playback(device_id=device_id)
                return tr("Pozastaveno.", "Paused.")
            if action == "toggle":
                current = sp.current_playback()
                if current and current.get("is_playing"):
                    sp.pause_playback(device_id=device_id)
                    return tr("Pozastaveno.", "Paused.")
                sp.start_playback(device_id=device_id)
                return tr("Pokračuju v přehrávání.", "Resuming playback.")
            if action == "next":
                sp.next_track(device_id=device_id)
                return tr("Další skladba.", "Next track.")
            if action == "previous":
                sp.previous_track(device_id=device_id)
                return tr("Předchozí skladba.", "Previous track.")
            if action in ("set_volume", "volume_up", "volume_down"):
                volume = device.get("volume_percent")
                if action == "set_volume":
                    volume = int(command.get("volume"))
                elif volume is not None:
                    step = 10 * int(command.get("steps") or 2) / 2
                    volume = volume + step if action == "volume_up" else volume - step
                if volume is None:
                    return None  # this device does not report its volume: use the media keys
                volume = int(max(0, min(100, volume)))
                sp.volume(volume, device_id=device_id)
                return tr(f"Hlasitost Spotify: {volume} %.", f"Spotify volume: {volume}%.")
            if action == "shuffle":
                sp.shuffle(bool(command.get("state", True)), device_id=device_id)
                return tr("Náhodné pořadí zapnuto.", "Shuffle on.") if command.get("state", True) else tr("Náhodné pořadí vypnuto.", "Shuffle off.")
            if action == "repeat":
                state = command.get("state") if command.get("state") in ("off", "track", "context") else "context"
                sp.repeat(state, device_id=device_id)
                return {"off": tr("Opakování vypnuto.", "Repeat off."), "track": tr("Opakuju tuto skladbu.", "Repeating this track."),
                        "context": tr("Opakuju playlist/album.", "Repeating the playlist/album.")}[state]
        except spotipy.SpotifyException as e:
            if e.http_status == 403 or "PREMIUM_REQUIRED" in str(e):
                return None  # not Premium: fall back to the media keys / opening the app
            if e.http_status == 404 and "NO_ACTIVE_DEVICE" in str(e):
                raise AppError(tr("Spotify nemá aktivní zařízení. Pusť ve Spotify cokoliv a zkus to znovu.",
                                  "Spotify has no active device. Play anything in Spotify and try again."))
            detail = e.msg if hasattr(e, 'msg') else e
            raise AppError(tr(f"Spotify vrátilo chybu: {detail}", f"Spotify returned an error: {detail}"))
        return None

    # --- entry points --------------------------------------------------------------
    def run(self, text, llm):
        action = quick_action(text)
        command = {"action": action} if action else ask_json(llm, SYSTEM, text)
        if not isinstance(command, dict) or not command.get("action"):
            raise AppError(tr("Nerozuměl jsem, co mám s hudbou udělat.", "I didn't understand what to do with the music."))
        return {"generated text": self.execute(command), "command": command}

    def execute(self, command):
        action = command["action"]
        if action in ("play_query", "queue") and not str(command.get("query") or "").strip():
            action = command["action"] = "play"
        if self.spotify_enabled():
            try:
                answer = self._spotify_action(command)
            except AppError as e:
                if action in ("play_query", "queue", "now_playing", "shuffle", "repeat"):
                    raise
                self.logger.warning(f"Spotify failed ({e}); using the media keys")
                answer = None
            if answer:
                return answer
        return self._without_spotify_api(command)

    def _without_spotify_api(self, command):
        action = command["action"]
        if action == "play_query":
            open_uri("spotify:search:" + quote(command["query"]))
            return tr(f"Otevřel jsem ve Spotify hledání „{command['query']}“. Přehrávání konkrétní skladby "
                      "potřebuje Spotify Premium a připojené Spotify (python apps_setup.py login spotify).",
                      f"I opened a Spotify search for \"{command['query']}\". Playing a specific song "
                      "needs Spotify Premium and a connected Spotify (python apps_setup.py login spotify).")
        if action in ("play", "pause", "toggle", "next", "previous", "now_playing"):
            answer = media_session(action)  # any player that shows in the Windows media overlay
            if answer:
                return answer
        if action in ("queue", "now_playing", "shuffle", "repeat"):
            raise AppError(tr("Tohle umím jen přes Spotify s Premium účtem (apps.spotify v configu).",
                              "I can do this only through Spotify with a Premium account (apps.spotify in the config)."))
        if action == "set_volume":
            raise AppError(tr("Přesnou hlasitost umím nastavit jen přes Spotify. Řekni „hlasitěji“ nebo „tišeji“.",
                              "I can set an exact volume only through Spotify. Say \"louder\" or \"quieter\"."))
        key = {"play": "toggle", "pause": "toggle", "toggle": "toggle", "next": "next", "previous": "previous",
               "volume_up": "volume_up", "volume_down": "volume_down", "mute": "mute"}.get(action)
        if not key:
            raise AppError(tr(f"Neznámý příkaz pro hudbu: {action}", f"Unknown music command: {action}"))
        steps = int(command.get("steps") or 2) * (2 if key.startswith("volume") else 0) or 1
        press_media_key(key, steps)
        return {"play": tr("Přehrávání (mediální klávesa Play/Pause).", "Playing (Play/Pause media key)."),
                "pause": tr("Pauza (mediální klávesa Play/Pause).", "Paused (Play/Pause media key)."),
                "toggle": "Play/Pause.", "next": tr("Další skladba.", "Next track."),
                "previous": tr("Předchozí skladba.", "Previous track."), "volume_up": tr("Hlasitěji.", "Louder."),
                "volume_down": tr("Tišeji.", "Quieter."), "mute": tr("Zvuk ztlumen/zapnut.", "Sound muted/unmuted.")}[action]
