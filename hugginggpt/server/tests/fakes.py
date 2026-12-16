import datetime as dt
import json
import logging

LOG = logging.getLogger("test")


class FakeLLM:
    """Returns queued answers (dicts are sent as JSON) and records the prompts."""
    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []

    def __call__(self, system, user):
        self.calls.append((system, user))
        answer = self.answers.pop(0)
        return answer if isinstance(answer, str) else json.dumps(answer)


class FakeCalendar:
    def __init__(self, name="google", tz=None, events=None):
        self.name = name
        self.label = f"Fake {name}"
        self.tz = tz
        self.events = list(events or [])
        self.created, self.updated, self.deleted = [], [], []
        self.next_id = 1

    def list(self, start, end, query=None):
        return [e for e in self.events if e["start"] < end and e["end"] > start]

    def create(self, event):
        e = dict(event, id=f"ev{self.next_id}", provider=self.name)
        self.next_id += 1
        self.events.append(e)
        self.created.append(e)
        return e

    def update(self, event, changes):
        e = {**event, **changes}
        self.updated.append((event, changes))
        return e

    def delete(self, event):
        self.deleted.append(event)
        self.events = [e for e in self.events if e["id"] != event["id"]]


class FakeMail:
    name = "google"
    label = "Fake mail"

    def __init__(self, messages):
        self.messages = messages
        self.calls = []

    def find(self, sender=None, subject=None, days=14, limit=5, words=None):
        self.calls.append(dict(sender=sender, subject=subject, days=days, limit=limit))
        result = [m for m in self.messages if not sender or sender.lower() in m["from"].lower()]
        return result[:limit]


class Chain:
    """Stand-in for a googleapiclient resource: every call returns itself and records it;
    .execute() returns the next queued result for that method name."""
    def __init__(self, results=None):
        self.results = results or {}
        self.calls = []
        self._last = None

    def __getattr__(self, name):
        def call(*args, **kwargs):
            self.calls.append((name, kwargs))
            self._last = name
            return self
        return call

    def execute(self):
        queue = self.results.get(self._last)
        if isinstance(queue, list):
            return queue.pop(0) if queue else {}
        return queue if queue is not None else {}

    def named(self, name):
        return [kw for n, kw in self.calls if n == name]
