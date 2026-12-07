"""Short commands for the modes, in Czech or English, understood without any LLM call.

Returns a command dict, or None when the text is not (only) a mode command; longer
requests go to the planner, which can still hand the mode part to `ModeManager.run`.
"""
import datetime as dt
import re

from .schedule import fold

MODE_WORDS = {
    "game": ["herni", "hra", "hrani", "game", "gaming"],
    "school": ["skola", "skolni", "skole", "skoly", "school"],
    "work": ["prace", "pracovni", "praci", "work"],
    "night": ["noc", "nocni", "spanek", "night", "sleep"],
    "normal": ["normalni", "bezny", "normal"],
}
PHRASES = [  # (pattern on folded text, mode)
    (r"\b(jdu|budu) (si )?(hrat|pařit|parit)\b|\bjdu gamit\b|\bgoing to play\b", "game"),
    (r"\b(jsem|jdu|budu) (ve|do) skol[ey]\b|\b(i'?m|i am) at school\b|\bgoing to school\b", "school"),
    (r"\b(jsem|jdu|budu) (v|do) prac[ei]\b|\b(i'?m|i am) at work\b|\bgoing to work\b", "work"),
    (r"\bjdu spat\b|\bdobrou noc\b|\bgoing to (bed|sleep)\b|\bgood night\b", "night"),
    (r"\b(jsem|uz jsem) doma\b|\bkonec (skoly|prace|smeny|hrani)\b|\b(i'?m|i am) (back )?home\b", "normal"),
]
OFF = r"\b(vypni|vypnout|ukonci|ukoncit|zrus|zrusit|off|stop|disable|turn off|end)\b"
ON = r"\b(zapni|zapnout|spust|aktivuj|prepni|nastav|on|start|enable|turn on|switch)\b"
AUTO = r"\b(automaticky|automaticke|podle rozvrhu|auto|automatic)\b"
STATUS = r"\b(stav|jaky|jakem|v jakem|status|what|which|current)\b"


def _duration(text, now):
    """"na 2 hodiny", "na 30 minut", "do 14:30", "for 2 hours", "until 14:30" -> datetime or None."""
    m = re.search(r"\b(?:na|for)\s+(\d+(?:[.,]\d+)?)\s*(h|hod\w*|hour\w*|min\w*)", text)
    if m:
        amount = float(m.group(1).replace(",", "."))
        minutes = amount if m.group(2).startswith("min") else amount * 60
        return now + dt.timedelta(minutes=minutes)
    m = re.search(r"\b(?:do|until|till|to)\s+(\d{1,2})(?:[:.](\d{2}))?\b", text)
    if m:
        target = now.replace(hour=int(m.group(1)) % 24, minute=int(m.group(2) or 0), second=0, microsecond=0)
        if target <= now:
            target += dt.timedelta(days=1)
        return target
    if re.search(r"\b(na|for) (hodinu|an hour|one hour)\b", text):
        return now + dt.timedelta(hours=1)
    return None


EXE = re.compile(r'"([^"]+\.exe)"|([A-Za-z]:\\[^"<>|?*\n]*?\.exe)\b|(\S+\.exe)\b', re.IGNORECASE)


def _exe(original):
    m = EXE.search(original)
    if not m:
        return None
    return next(g for g in m.groups() if g).strip()


def _game_name(text):
    """The word(s) after "hru"/"game" when no .exe is given: "přidej hru Minecraft" -> "minecraft"."""
    m = re.search(r"\b(?:hru|hra|game)\s+(.+?)(?:\s+(?:jako|as)\b.*)?$", text)
    if m:
        name = m.group(1).strip(" .!?\"'")
        return name if name and name not in ("je", "is") else None
    m = re.search(r"^(?:oznac|nastav|mark|set)\s+(.+?)\s+(?:jako|as)\s+(?:hru|a game|game)\b", text)
    return m.group(1).strip(" .!?\"'") if m else None


def parse(text, modes, now):
    """`modes` = names of the configured modes. Returns a command dict or None."""
    original = str(text or "").strip()
    t = fold(original).rstrip(" .!?")
    if not t or len(t.split()) > 12:
        return None

    # --- games ---
    is_game_list = re.search(r"\b(seznam|jake|ktere|list|show)\b.*\b(her|hry|games)\b|^(hry|games)$", t)
    if is_game_list:
        return {"action": "list_games"}
    if re.search(r"\b(tohle|tahle|toto|this|current)\b.*\b(je|is)\b.*\b(hra|game)\b|\b(oznac|mark)\b.*\b(tohle|this|aktualni|current)\b.*\b(hru|game)\b", t):
        return {"action": "add_game", "foreground": True}
    if re.search(r"\b(odeber|odstran|smaz|vyrad|remove|delete|unmark)\b.*\b(hru|her|hry|game)\b|\b(neni|is not|isn't)\b\s+(hra|a game)\b", t):
        return {"action": "remove_game", "game": _exe(original) or _game_name(t)}
    if re.search(r"\b(pridej|oznac|nastav|zaregistruj|add|mark|register)\b.*\b(hru|hra|game|games)\b|\.exe\b.*\b(je|is)\b.*\b(hra|game)\b", t):
        game = _exe(original) or _game_name(t)
        if game and not game.lower().endswith(".exe") and len(game.split()) > 3:
            return None  # a longer request about games; the planner handles it
        return {"action": "add_game", "game": game}

    # --- the apps closed for a game ---
    if re.search(r"^(ne\s*,?\s*)?(neobnovuj|neotevirej|nech (to|je) zavren\w*|don'?t restore|no restore)\b", t):
        return {"action": "discard_session"}
    if re.search(r"^(ano\s*,?\s*)?(obnov|obnovit|otevri (to )?znovu|restore)\b", t) and len(t.split()) <= 6 \
            and not re.search(r"\b(soubor|slozk|kos|kosi|file|folder|trash)\w*", t):
        return {"action": "restore_session"}

    # --- status / test ---
    if re.search(r"\b(test|vyzkousej|zkus)\b.*\b(oznameni|notifikac\w*|mobil\w*|telefon\w*|iphone|notification|phone)\b", t):
        return {"action": "test_phone"}
    if re.search(r"\b(rezim\w*|mode)\b", t) and re.search(STATUS, t) and not re.search(ON + "|" + OFF, t):
        return {"action": "status"}
    if re.search(AUTO, t) and re.search(r"\b(rezim\w*|mode)\b", t):
        return {"action": "auto"}

    until = _duration(t, now)
    # --- natural phrases ("jsem ve škole do 14:30") ---
    for pattern, mode in PHRASES:
        if re.search(pattern, t) and mode in modes and len(t.split()) <= 8:
            return {"action": "set", "mode": mode, "until": until}

    # --- "zapni herní režim", "vypni školní režim", "režim práce", "game mode on" ---
    if not re.search(r"\b(rezim\w*|mode)\b", t):
        return None
    named = None
    for mode in modes:
        words = MODE_WORDS.get(mode, []) + [fold(mode)]
        if any(re.search(rf"\b{re.escape(w)}\b", t) for w in words):
            named = mode
            break
    if re.search(OFF, t):
        return {"action": "set", "mode": "normal", "until": until, "off": named}
    if named:
        return {"action": "set", "mode": named, "until": until}
    return None
