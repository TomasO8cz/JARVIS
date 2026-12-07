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
# "Zapamatuj si, že ..." is stored at once, word for word, without asking a model.
REMEMBER_COMMAND = re.compile(r"^\s*(zapamatuj si|pamatuj si|zapiš si|remember)(?:\s*(?:,|:|že\b|that\b))*\s*", re.IGNORECASE)
WORD = re.compile(r"\w+", re.UNICODE)


def words(text):
    return {w.lower() for w in WORD.findall(text or "") if len(w) > 2}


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
        self.max_facts = settings.get("max_facts", 300)
        self.facts_in_prompt = settings.get("facts_in_prompt", 30)  # the most relevant ones, if there are more
        self.memory_file = settings.get("memory_file", "data/memory.jsonl")  # every conversation, kept
        self.recall = settings.get("recall_conversations", 3)
        self.memory = []  # (words, time, question, answer)
        self._load_memory()
        self.max_lessons = settings.get("max_lessons", 40)
        self.use_memory = settings.get("memory", True)    # store and recall conversations (memory.jsonl)
        self.use_lessons = settings.get("lessons", True)  # record and use lessons from mistakes
        self.min_habit_count = settings.get("min_habit_count", 3)
        self.logger = logger
        self.lock = threading.Lock()
        self._mtime = None
        self.data = self._load()

    @staticmethod
    def _stat(path):
        try:
            st = os.stat(path)
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    def _refresh(self):
        """Reload when another program (e.g. Jarvis Hub) changed the file; call with the lock held."""
        if self._stat(self.path) != self._mtime:
            self.data = self._load()
        if self._stat(self.memory_file) != self._memory_mtime:
            self.memory = []
            self._load_memory()

    def _load(self):
        self._mtime = self._stat(self.path)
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
        self._mtime = self._stat(self.path)

    # --- facts ---------------------------------------------------------------------
    def remember(self, fact):
        fact = (fact or "").strip()
        if not fact or len(fact) > 300:
            return False
        with self.lock:
            self._refresh()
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
            self._refresh()
            facts = self.data.setdefault("facts", [])
            keep = [f for f in facts if len(words & set(re.findall(r"\w+", normalize(f["text"])))) < max(1, len(words) // 2)]
            removed = len(facts) - len(keep)
            if removed:
                self.data["facts"] = keep
                self._save()
        if removed:
            self.logger.info(f"profile: forgot {removed} fact(s) about '{what}'")
        return removed

    # --- long-term memory of conversations ------------------------------------------
    def _load_memory(self):
        self._memory_mtime = self._stat(self.memory_file)
        if not os.path.exists(self.memory_file):
            return
        try:
            with open(self.memory_file, "r", encoding="utf-8") as f:
                for line in f:
                    try:
                        m = json.loads(line)
                        self.memory.append((words(m["question"] + " " + m["answer"]), m["time"], m["question"], m["answer"]))
                    except (ValueError, KeyError):
                        continue
        except OSError:
            pass

    def remember_conversation(self, question, answer):
        if not self.use_memory:
            return
        entry = {"time": time.strftime("%Y-%m-%d %H:%M"), "question": question[:2000], "answer": str(answer)[:2000]}
        with self.lock:
            self._refresh()
            os.makedirs(os.path.dirname(self.memory_file) or ".", exist_ok=True)
            with open(self.memory_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
            self._memory_mtime = self._stat(self.memory_file)
            self.memory.append((words(question + " " + str(answer)), entry["time"], entry["question"], entry["answer"]))

    def recall_conversations(self, query, exclude=""):
        """Earlier conversations most related to the query, oldest first."""
        q = words(query)
        if not q or not self.recall or not self.use_memory:
            return []
        scored = []
        with self.lock:
            self._refresh()
            for w, when, question, answer in self.memory:
                if question == exclude:
                    continue
                overlap = len(q & w)
                if overlap >= 2 or (overlap and len(q) <= 3):
                    scored.append((overlap / (len(q) ** 0.5 * len(w) ** 0.5 + 1e-9), when, question, answer))
        scored.sort(key=lambda x: -x[0])
        return sorted([(when, question, answer) for _, when, question, answer in scored[:self.recall]])

    # --- lessons from mistakes -----------------------------------------------------------
    def add_lesson(self, lesson):
        if not self.use_lessons:
            return False
        lesson = (lesson or "").strip()
        if not lesson or len(lesson) > 300:
            return False
        with self.lock:
            self._refresh()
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
            self._refresh()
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
    def prompt(self, query=""):
        """The part of the system instructions that says what Jarvis knows about the user,
        with the facts and earlier conversations most related to the current request."""
        if not self.enabled:
            return ""
        with self.lock:
            self._refresh()
        facts = [f["text"] for f in self.data.get("facts", [])]
        if len(facts) > self.facts_in_prompt:
            q = words(query)
            ranked = sorted(range(len(facts)), key=lambda i: (len(q & words(facts[i])), i), reverse=True)
            facts = [facts[i] for i in sorted(ranked[:self.facts_in_prompt])]
        recalled = self.recall_conversations(query, exclude=query) if query else []
        lessons = [l["text"] for l in self.data.get("lessons", [])] if self.use_lessons else []
        habits = self.habits()
        if not facts and not habits and not lessons and not recalled:
            return ""
        text = ("\nWhat you know about the user (learned from earlier conversations; use it to act the way "
                "they would want without asking, e.g. their preferred apps, settings and style):")
        if facts:
            text += "\n- " + "\n- ".join(facts)
        if recalled:
            text += "\nRelated earlier conversations with the user (your memory; use them when relevant):"
            for when, question, answer in recalled:
                text += f"\n- [{when}] User: {question[:300]} | You: {answer[:300]}"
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
        self.remember_conversation(question, answer)
        command = REMEMBER_COMMAND.match(question)
        if command and question[command.end():].strip():
            self.remember(question[command.end():].strip().rstrip("."))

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
