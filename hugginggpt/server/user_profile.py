"""What Jarvis learns about its user: preferences and habits, kept on this PC only.

After each conversation the local model (no subscription usage) reads the request and the
answer and picks out durable preferences ("I listen to music on Spotify", "call me Tomáš")
and things to forget ("zapomeň, že ..."), plus a one-word topic of the request. Topics are
counted per part of the day and weekday/weekend, which gives the user's habits. Both go
into Jarvis's instructions, so it acts the way the user wants without asking.

Everything is in data/profile.json: readable, editable, and deletable by the user.
"""
import json
import os
import re
import threading
import time

EXTRACT_INSTRUCTION = (
    "From the user's message (and the assistant's answer) below, extract what is worth remembering "
    "about the user for the long term: lasting preferences, habits, facts about them, people, apps and "
    "services they use, how they want things done. Ignore one-off requests and anything sensitive such "
    "as passwords, health or bank details. If the user asks to forget something, list it under forget. "
    "Also give a one-word topic of the request in English (e.g. music, calendar, email, weather, files, "
    "coding, chat). If something went wrong (the problems listed below, or the user says the previous "
    "answer was wrong or not what they wanted), write one short, general lesson for next time in the "
    "user's language; otherwise leave lesson empty. Reply with only JSON: "
    '{"remember": ["short fact in the user\'s language", ...], "forget": ["...", ...], "topic": "word", "lesson": ""}\n\n'
    "Previous answer of the assistant: {previous}\nProblems during this request: {problems}\n"
    "User: {question}\nAssistant: {answer}"
)
DAY_PARTS = [(5, "morning"), (12, "afternoon"), (18, "evening"), (23, "night")]


def day_part(hour):
    part = "night"
    for start, name in DAY_PARTS:
        if hour >= start:
            part = name
    return part


def normalize(text):
    return re.sub(r"\s+", " ", (text or "").strip().lower())


class ProfileStore:
    def __init__(self, settings, logger):
        settings = settings or {}
        self.enabled = settings.get("enabled", True)
        self.path = settings.get("file", "data/profile.json")
        self.max_facts = settings.get("max_facts", 60)
        self.max_lessons = settings.get("max_lessons", 40)
        self.min_habit_count = settings.get("min_habit_count", 3)
        self.logger = logger
        self.lock = threading.Lock()
        self.data = self._load()

    def _load(self):
        if os.path.exists(self.path):
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except (OSError, ValueError):
                self.logger.warning(f"Cannot read {self.path}; starting a new profile.")
        return {"facts": [], "habits": {}}

    def _save(self):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)

    # --- facts ---------------------------------------------------------------------
    def remember(self, fact):
        fact = (fact or "").strip()
        if not fact or len(fact) > 300:
            return False
        with self.lock:
            facts = self.data.setdefault("facts", [])
            if any(normalize(f["text"]) == normalize(fact) for f in facts):
                return False
            facts.append({"text": fact, "time": time.strftime("%Y-%m-%dT%H:%M:%S")})
            del facts[:-self.max_facts]  # keep the newest
            self._save()
        self.logger.info(f"profile: remembered '{fact}'")
        return True

    def forget(self, what):
        words = {w for w in re.findall(r"\w+", normalize(what)) if len(w) > 2}
        if not words:
            return 0
        with self.lock:
            facts = self.data.setdefault("facts", [])
            keep = [f for f in facts if len(words & set(re.findall(r"\w+", normalize(f["text"])))) < max(1, len(words) // 2)]
            removed = len(facts) - len(keep)
            if removed:
                self.data["facts"] = keep
                self._save()
        if removed:
            self.logger.info(f"profile: forgot {removed} fact(s) about '{what}'")
        return removed

    # --- lessons from mistakes -----------------------------------------------------------
    def add_lesson(self, lesson):
        lesson = (lesson or "").strip()
        if not lesson or len(lesson) > 300:
            return False
        with self.lock:
            lessons = self.data.setdefault("lessons", [])
            if any(normalize(l["text"]) == normalize(lesson) for l in lessons):
                return False
            lessons.append({"text": lesson, "time": time.strftime("%Y-%m-%dT%H:%M:%S")})
            del lessons[:-self.max_lessons]
            self._save()
        self.logger.info(f"profile: learned the lesson '{lesson}'")
        return True

    # --- habits --------------------------------------------------------------------
    def record_topic(self, topic, when=None):
        topic = re.sub(r"[^a-z_-]", "", (topic or "").lower())[:30]
        if not topic or topic == "chat":
            return
        when = time.localtime(when or time.time())
        slot = f"{'weekend' if when.tm_wday >= 5 else 'weekday'} {day_part(when.tm_hour)}"
        with self.lock:
            counts = self.data.setdefault("habits", {}).setdefault(slot, {})
            counts[topic] = counts.get(topic, 0) + 1
            self._save()

    def habits(self):
        lines = []
        for slot, counts in sorted(self.data.get("habits", {}).items()):
            top = [f"{t} ({n}x)" for t, n in sorted(counts.items(), key=lambda x: -x[1]) if n >= self.min_habit_count][:3]
            if top:
                lines.append(f"{slot}: {', '.join(top)}")
        return lines

    # --- prompt --------------------------------------------------------------------
    def prompt(self):
        """The part of the system instructions that says what Jarvis knows about the user."""
        if not self.enabled:
            return ""
        facts = [f["text"] for f in self.data.get("facts", [])]
        lessons = [l["text"] for l in self.data.get("lessons", [])]
        habits = self.habits()
        if not facts and not habits and not lessons:
            return ""
        text = ("\nWhat you know about the user (learned from earlier conversations; use it to act the way "
                "they would want without asking, e.g. their preferred apps, settings and style):")
        if facts:
            text += "\n- " + "\n- ".join(facts)
        if lessons:
            text += "\nLessons from earlier mistakes (do not repeat them):\n- " + "\n- ".join(lessons)
        if habits:
            now = time.localtime()
            text += ("\nTheir habits (what they usually ask for, by time): " + "; ".join(habits)
                     + f". Now it is a {'weekend' if now.tm_wday >= 5 else 'weekday'} {day_part(now.tm_hour)}; "
                     "when it fits, offer what they usually want at this time.")
        return text

    # --- learning ------------------------------------------------------------------
    def learn(self, question, answer, ask_model, previous="", problems=()):
        """ask_model(prompt) -> text, e.g. the local model. Runs in the background."""
        if not self.enabled or not isinstance(question, str) or not question.strip():
            return

        def work():
            try:
                prompt = (EXTRACT_INSTRUCTION.replace("{previous}", str(previous or "none")[:800])
                          .replace("{problems}", "; ".join(str(p) for p in problems)[:800] or "none")
                          .replace("{question}", question[:2000]).replace("{answer}", str(answer)[:1000]))
                reply = ask_model(prompt)
                if not isinstance(reply, str):
                    return
                match = re.search(r"\{.*\}", reply, re.DOTALL)
                if not match:
                    return
                found = json.loads(match.group(0))
                for what in found.get("forget") or []:
                    self.forget(str(what))
                for fact in found.get("remember") or []:
                    self.remember(str(fact))
                self.record_topic(str(found.get("topic") or ""))
                if found.get("lesson"):
                    self.add_lesson(str(found["lesson"]))
            except Exception as e:  # learning must never break a conversation
                self.logger.warning(f"profile: could not learn from this conversation: {e}")

        threading.Thread(target=work, daemon=True).start()
