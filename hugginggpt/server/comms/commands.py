"""Short commands for the phone channels, understood without any LLM call (Czech and English):

    zavolej mi                      -> Jarvis calls right away (the call page)
    zavolej mi v 6:45 ať vstanu     -> a call at that time (also: zítra v 7, za 20 minut, za hodinu)
    připomeň mi v 17:00 koupit mléko
    napiš mi za 10 minut vyndat prádlo
    ranní přehled / briefing        -> the briefing now
    připomínky / zruš připomínky
"""
import datetime as dt
import re

from .proactive import fold

NUMBERS = {"jednu": 1, "jedna": 1, "dve": 2, "dva": 2, "tri": 3, "ctyri": 4, "pet": 5, "deset": 10, "patnact": 15,
           "dvacet": 20, "tricet": 30, "ctyricet": 40, "padesat": 50, "pul": 30}
CALL = r"(?:zavolej(?: mi)?|prozvon(?: me)?|call me)"
REMIND = r"(?:pripomen(?: mi)?|napis mi|remind me(?: to)?)"


def _number(word):
    word = fold(word)
    if word.isdigit():
        return int(word)
    return NUMBERS.get(word)


def parse_when(text, now):
    """(datetime, rest of the text) for "v 7:30 ...", "zítra v 7 ...", "za 20 minut ...", "za hodinu ...";
    None if the text has no time."""
    t = fold(text).strip()
    m = re.match(r"^(?:(dnes|zitra|pozitri|today|tomorrow)\s+)?(?:v|ve|at|o)\s+(\d{1,2})(?:[:.](\d{2}))?(?:\s*(?:h|hod|hodin))?\b\s*(.*)$", t)
    if m:
        day, hour, minute, rest = m.groups()
        if int(hour) > 23 or int(minute or 0) > 59:
            return None
        offset = {"zitra": 1, "tomorrow": 1, "pozitri": 2}.get(day or "", 0)
        when = dt.datetime.combine(now.date() + dt.timedelta(days=offset), dt.time(int(hour), int(minute or 0)), now.tzinfo)
        if not day and when <= now:
            when += dt.timedelta(days=1)  # "v 7" said in the evening means tomorrow
        return when, _original_rest(text, rest)
    m = re.match(r"^(?:za|in)\s+(?:(\w+)\s+)?(minut[uy]?|min|hodin[uy]?|hod|h|minutes?|hours?)\b\s*(.*)$", t)
    if m:
        count, unit, rest = m.groups()
        if count is None:
            amount = 1
        else:
            amount = _number(count)
            if amount is None:
                return None
        if count and fold(count) == "pul":  # "za půl hodiny"
            minutes = 30
        else:
            minutes = amount * (60 if unit.startswith(("h", "hod")) else 1)
        return now + dt.timedelta(minutes=minutes), _original_rest(text, rest)
    return None


def _original_rest(original, folded_rest):
    """The rest of the sentence in its original spelling (with diacritics)."""
    if not folded_rest:
        return ""
    return original[len(original) - len(folded_rest):].strip() if len(original) >= len(folded_rest) else folded_rest


def clean_reason(text):
    text = re.sub(r"^(?:at|ať|abych|že|ze|kvůli|kvuli|because|to)\s+", "", str(text or "").strip(), flags=re.I)
    return text.strip(" .,!")


def parse(text, now):
    """A command dict, or None if the text is not a phone command."""
    raw = str(text or "").strip()
    t = fold(raw).strip(" .!?")
    if len(t) > 200:
        return None
    if t in ("ranni prehled", "prehled dne", "briefing", "morning briefing", "brifink", "dej mi prehled"):
        return {"action": "briefing"}
    if t in ("pripominky", "moje pripominky", "reminders", "jake mam pripominky"):
        return {"action": "list"}
    if t in ("zrus pripominky", "smaz pripominky", "cancel reminders", "zrus vsechny pripominky"):
        return {"action": "clear"}
    m = re.match(rf"^{CALL}\b\s*(.*)$", t)
    if m:
        rest = raw[len(raw) - len(m.group(1)):] if m.group(1) else ""
        if not rest.strip():
            return {"action": "call_now"}
        when = parse_when(rest, now)
        if when:
            return {"action": "schedule", "kind": "call", "at": when[0], "text": clean_reason(when[1])}
        return {"action": "call_now", "text": clean_reason(rest)}
    m = re.match(rf"^{REMIND}\b\s*(.*)$", t)
    if m and m.group(1):
        rest = raw[len(raw) - len(m.group(1)):]
        when = parse_when(rest, now)
        if when and clean_reason(when[1]):
            return {"action": "schedule", "kind": "message", "at": when[0], "text": clean_reason(when[1])}
    return None
