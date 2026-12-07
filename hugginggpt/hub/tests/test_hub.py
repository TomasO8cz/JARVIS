"""Tests of the Jarvis Hub (no Windows, GPU or network needed): python -m pytest hugginggpt/hub/tests"""
import hashlib
import hmac
import json
import os
import shutil
import sys
import urllib.error
import urllib.request

import pytest
import yaml

HUB = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HUB)

import autoconfig  # noqa: E402
import hub as hub_mod  # noqa: E402
import schema  # noqa: E402
from config_store import ConfigStore, get_path  # noqa: E402
from remote_ops import RemoteState  # noqa: E402

TEMPLATE = """\
# Tuned for this PC.
assistant_name: Jarvis # the assistant's name
language: cs # cs or en
subscriptions: # what you pay for
  claude: pro # none, free, pro, max5, max20 or api
  chatgpt: go
primary_provider: auto # who leads
anthropic:
  backend: auto # auto, claude_code or api
  claude_code:
    model: opus # Claude Opus
    effort: # empty = default
  api_key: # backend api only
local:
  model: auto # picked for your GPU
  context_length: 8192 # keep equal to OLLAMA_CONTEXT_LENGTH
routing:
  mode: auto
  fallback_order: [claude, chatgpt, local] # after the preferred backend
  budget:
    enabled: true
    weekly_budget_usd: auto # Pro 25
online:
  allow_paid: false # paid services
apps:
  tasks: [music-control, calendar, email]
  calendar:
    providers: [google, microsoft] # first = where new events go
  launcher:
    aliases: {} # your own names
modes:
  enabled: true
  modes:
    normal:
      notifications: {default: pc}
    school:
      notifications: {urgent: phone, default: later}
      digest_to: phone # where the summary goes
  game:
    games: [] # exe names
lazy_loading:
  max_ram_gb: 6 # RAM for models
models_dirs: # searched in order
  - models
http_listen:
  host: 127.0.0.1
  port: 8004
tprompt:
  parse_task: >-
    #1 Task Planning Stage: a very long line that must not be re-wrapped by the YAML writer, a very long line that must not be re-wrapped by the YAML writer.
"""

REMOTE_TEMPLATE = """\
language: cs # cs or en
public_url: https://REPLACE-ME.ts.net
listen:
  host: 127.0.0.1
  port: 8010
security:
  state_file: data/oauth_state.json
"""


@pytest.fixture
def tree(tmp_path, monkeypatch):
    server = tmp_path / "server"
    (server / "configs").mkdir(parents=True)
    (server / "configs" / "config.pc.yaml").write_text(TEMPLATE, encoding="utf-8")
    remote = tmp_path / "remote"
    remote.mkdir()
    (remote / "config.example.yaml").write_text(REMOTE_TEMPLATE, encoding="utf-8")
    tiers_src = os.path.join(os.path.dirname(HUB), "server", "tiers.py")
    if os.path.isfile(tiers_src):
        shutil.copy(tiers_src, server / "tiers.py")
    monkeypatch.setattr(hub_mod, "SERVER", str(server))
    monkeypatch.setattr(hub_mod, "REMOTE", str(remote))
    monkeypatch.setattr(hub_mod, "ROOT", str(tmp_path))
    return tmp_path


def make_hub(tree):
    h = hub_mod.Hub(str(tree / "server" / "configs" / "config.user.yaml"), str(tree / "remote" / "config.yaml"))
    h.ensure()
    return h


# --- config store ------------------------------------------------------------------------
def test_creates_user_config_from_template(tree):
    h = make_hub(tree)
    assert h.created
    assert (tree / "server" / "configs" / "config.user.yaml").read_text(encoding="utf-8") == TEMPLATE
    assert not make_hub(tree).created  # second time: kept


def test_update_keeps_comments_and_long_lines(tree):
    h = make_hub(tree)
    h.main.update({"assistant_name": "Pepa", "local.context_length": 16384, "anthropic.claude_code.effort": "high",
                   "routing.fallback_order": ["local", "claude"]})
    text = (tree / "server" / "configs" / "config.user.yaml").read_text(encoding="utf-8")
    import re
    assert re.search(r"assistant_name: Pepa +# the assistant's name", text)
    assert re.search(r"context_length: 16384 +# keep equal to OLLAMA_CONTEXT_LENGTH", text)
    assert re.search(r"effort: high +# empty = default", text)
    assert re.search(r"fallback_order: \[local, claude\] +# after the preferred backend", text)
    assert "a very long line that must not be re-wrapped by the YAML writer, a very long line" in text
    assert "# Tuned for this PC." in text
    data = yaml.safe_load(text)
    assert data["tprompt"]["parse_task"].startswith("#1 Task Planning Stage")
    assert data["anthropic"]["claude_code"]["model"] == "opus"


def test_new_nested_keys_and_dicts(tree):
    h = make_hub(tree)
    h.main.update({"apps.launcher.aliases": {"hra.exe": "C:\\Games\\hra.exe", "banka": "https://x.cz"},
                   "pc_control.files.allowed_folders": ["D:\\Data"], "apps.icloud.enabled": True})
    data = yaml.safe_load((tree / "server" / "configs" / "config.user.yaml").read_text(encoding="utf-8"))
    assert data["apps"]["launcher"]["aliases"] == {"hra.exe": "C:\\Games\\hra.exe", "banka": "https://x.cz"}
    assert data["pc_control"]["files"]["allowed_folders"] == ["D:\\Data"]
    assert data["apps"]["icloud"]["enabled"] is True


def test_backups_and_restore(tree):
    h = make_hub(tree)
    h.main.update({"assistant_name": "A"})
    h.main.update({"assistant_name": "B"})
    backups = h.main.backups()
    assert len(backups) == 2
    oldest = backups[-1]["name"]
    h.main.restore(oldest)
    assert h.main.plain()["assistant_name"] == "Jarvis"
    assert len(h.main.backups()) == 3  # the state before the restore was backed up
    with pytest.raises(FileNotFoundError):
        h.main.restore("../config.user.yaml")


def test_backups_are_pruned(tree, monkeypatch):
    import config_store
    monkeypatch.setattr(config_store, "KEEP_BACKUPS", 3)
    h = make_hub(tree)
    for i in range(6):
        h.main.update({"assistant_name": f"N{i}"})
    assert len(h.main.backups()) == 3


def test_write_is_atomic_on_error(tree, monkeypatch):
    h = make_hub(tree)
    path = tree / "server" / "configs" / "config.user.yaml"
    before = path.read_text(encoding="utf-8")

    def boom(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        h.main.update({"assistant_name": "X"})
    assert path.read_text(encoding="utf-8") == before


# --- validation ------------------------------------------------------------------------------
@pytest.mark.parametrize("key,value,ok", [
    ("assistant_name", "Friday", True), ("assistant_name", "", False), ("assistant_name", "a\nb", False),
    ("language", "en", True), ("language", "de", False),
    ("subscriptions.claude", "max5", True), ("subscriptions.claude", "max", False),
    ("primary_provider", "auto", True), ("primary_provider", "both", True), ("primary_provider", "gpt", False),
    ("routing.budget.weekly_budget_usd", "auto", True), ("routing.budget.weekly_budget_usd", "40", True),
    ("routing.budget.weekly_budget_usd", -1, False), ("routing.budget.weekly_budget_usd", "abc", False),
    ("local.context_length", 1000, False), ("local.context_length", "8192", True), ("local.context_length", 8192.5, False),
    ("http_listen.port", 80, False), ("http_listen.port", 8004, True),
    ("anthropic.api_key", "sk-ant-abc", True), ("anthropic.api_key", "abc", False), ("anthropic.api_key", "", True),
    ("apps.microsoft.client_id", "1234", False), ("apps.microsoft.client_id", "12345678-1234-1234-1234-123456789abc", True),
    ("modes.game.games", ["cs2.exe", "C:\\Games\\X\\x.exe"], True), ("modes.game.games", ["notepad"], False),
    ("apps.tasks", ["calendar", "email"], True), ("apps.tasks", ["hack"], False),
    ("routing.fallback_order", [], False), ("models_dirs", [], False), ("models_dirs", ["D:/m", "E:/m"], True),
    ("modes.modes.school.except_dates", ["2026-12-21"], True), ("modes.modes.school.except_dates", ["21.12."], False),
    ("modes.phone.topic", "jarvis_abc-123", True), ("modes.phone.topic", "bad topic", False),
    ("routing.decider", "chatgpt", True), ("routing.decider", "local", False),
    ("routing.lead_stages", ["app_command", "pc_command"], True), ("routing.lead_stages", ["chitchat"], False),
    ("local.model", "qwen3:8b", True), ("local.model", "auto", True),
    ("apps.icloud.apple_id", "a@b.cz", True), ("apps.icloud.apple_id", "nope", False),
    ("apps.iphone.default_country_prefix", "+420", True), ("apps.iphone.default_country_prefix", "420", False),
])
def test_validate(key, value, ok):
    f = schema.find(key)
    assert f is not None, key
    if ok:
        schema.validate(f, value)
    else:
        with pytest.raises(schema.Invalid):
            schema.validate(f, value)


def test_validate_numbers_are_typed():
    assert schema.validate(schema.find("local.context_length"), "16384") == 16384
    assert schema.validate(schema.find("lazy_loading.max_ram_gb"), "7,5") == 7.5
    assert schema.validate(schema.find("routing.budget.week_start_weekday"), "3") == 3


def test_validate_school_schedule():
    f = schema.find("modes.modes.school.schedule")
    rows = [{"week": 1, "days": ["po", "st"], "from": "8:00", "to": "14:30"},
            {"week": 2, "days": ["pá"], "from": "08:00", "to": "12:45"}]
    assert schema.validate(f, rows)[0] == {"week": 1, "days": ["po", "st"], "from": "08:00", "to": "14:30"}
    with pytest.raises(schema.Invalid):
        schema.validate(f, [{"week": 3, "days": ["po"], "from": "08:00", "to": "09:00"}])
    with pytest.raises(schema.Invalid):
        schema.validate(f, [{"week": 1, "days": ["po"], "from": "10:00", "to": "09:00"}])
    with pytest.raises(schema.Invalid):  # overlap
        schema.validate(f, [{"week": 1, "days": ["po"], "from": "08:00", "to": "12:00"},
                            {"week": 1, "days": ["po", "út"], "from": "11:00", "to": "13:00"}])
    with pytest.raises(schema.Invalid):
        schema.validate(f, [{"week": 1, "days": [], "from": "08:00", "to": "09:00"}])


def test_validate_notify():
    f = schema.find("modes.modes.*.notifications")
    out = schema.validate(f, {"game": {"urgent": "phone", "email": ""}})
    assert out == {"game": {"urgent": "phone", "default": "pc"}}
    with pytest.raises(schema.Invalid):
        schema.validate(f, {"game": {"urgent": "fax"}})
    with pytest.raises(schema.Invalid):
        schema.validate(f, {"party": {}})


def test_every_field_default_is_valid():
    for f in schema.fields():
        d = f.get("default")
        if d in (None, "") and f["type"] in ("text", "secret", "date", "select"):
            continue
        schema.validate(f, d)


# --- hub: values and save ----------------------------------------------------------------------
def test_values_defaults_and_present(tree):
    h = make_hub(tree)
    values, present, _ = h.values()
    assert values["main"]["assistant_name"] == "Jarvis"
    assert "assistant_name" in present["main"]
    assert values["main"]["pc_control.permission_level"] == "standard"  # default, missing in the file
    assert "pc_control.permission_level" not in present["main"]
    assert values["main"]["anthropic.claude_code.effort"] == ""  # empty YAML value
    notif = values["main"]["modes.modes.*.notifications"]
    assert notif["school"] == {"urgent": "phone", "default": "later"} and notif["game"]["default"] == "phone"


def test_save_validates_and_writes(tree):
    h = make_hub(tree)
    r = h.save({"main": {"assistant_name": "", "language": "xx"}})
    assert not r["ok"] and set(r["errors"]) == {"main:assistant_name", "main:language"}
    assert h.main.plain()["assistant_name"] == "Jarvis"  # nothing written
    r = h.save({"main": {"assistant_name": "Friday", "lazy_loading.max_ram_gb": "8"}})
    assert r["ok"] and r["restart"]
    cfg = h.main.plain()
    assert cfg["assistant_name"] == "Friday" and cfg["lazy_loading"]["max_ram_gb"] == 8
    r = h.save({"main": {"nonsense.key": 1}})
    assert not r["ok"]


def test_save_notify_keeps_other_mode_keys(tree):
    h = make_hub(tree)
    r = h.save({"main": {"modes.modes.*.notifications": {"school": {"urgent": "both", "default": "off"}, "night": {"default": "later"}}}})
    assert r["ok"]
    cfg = h.main.plain()
    assert cfg["modes"]["modes"]["school"] == {"notifications": {"urgent": "both", "default": "off"}, "digest_to": "phone"}
    assert cfg["modes"]["modes"]["night"]["notifications"] == {"default": "later"}


def test_save_school_schedule_and_remote(tree):
    h = make_hub(tree)
    r = h.save({"main": {"modes.modes.school.schedule": [{"week": 2, "days": ["út"], "from": "08:00", "to": "13:00"}],
                         "modes.modes.school.cycle_start": "2026-09-01", "language": "en"},
                "remote": {"public_url": "https://pc.tail1.ts.net", "listen.port": 8010}})
    assert r["ok"], r
    cfg = h.main.plain()
    assert cfg["modes"]["modes"]["school"]["schedule"][0]["days"] == ["út"]
    assert cfg["modes"]["modes"]["school"]["cycle_start"] == "2026-09-01"
    remote = h.remote.plain()
    assert remote["public_url"] == "https://pc.tail1.ts.net"
    assert remote["language"] == "en"  # follows the main language
    assert "# cs or en" in (tree / "remote" / "config.yaml").read_text(encoding="utf-8")


def test_resolved_auto_values(tree):
    if not os.path.isfile(tree / "server" / "tiers.py"):
        pytest.skip("tiers.py comes with the core PR")
    h = make_hub(tree)
    res = h.resolved(h.main.plain())
    assert res["primary_provider"] == "both"  # Claude Pro + ChatGPT Go
    assert res["routing.budget.weekly_budget_usd"] == 25
    h.save({"main": {"subscriptions.claude": "max20", "subscriptions.chatgpt": "none"}})
    h._resolved = (0, None, None)
    res = h.resolved(h.main.plain())
    assert res["primary_provider"] == "claude" and res["routing.budget.weekly_budget_usd"] == 500


def test_cross_check_warnings():
    w = schema.cross_check({"subscriptions.claude": "none", "primary_provider": "claude", "online.allow_paid": True,
                            "http_listen.host": "0.0.0.0", "lazy_loading.max_ram_gb": 14}, 16)
    assert len(w) == 4 and all(x["cs"] and x["en"] for x in w)


def test_autoconfig_recommend():
    r = autoconfig.recommend({"ram_gb": 16, "vram_gb": 8, "language": "cs"})
    assert "language" not in r  # the installer and the user choose the language
    assert r["local.context_length"] == 8192 and r["lazy_loading.max_ram_gb"] == 6 and r["device"] == "cuda:0"
    assert r["modes.game.unload_local_llm"] is True
    r = autoconfig.recommend({"ram_gb": 8, "vram_gb": 0, "language": "en"})
    assert r["device"] == "cpu" and r["local.context_length"] == 4096 and r["lazy_loading.max_ram_gb"] == 2
    r = autoconfig.recommend({"ram_gb": 64, "vram_gb": 24, "language": "en"})
    assert r["local.context_length"] == 16384 and r["lazy_loading.max_ram_gb"] == 32
    assert autoconfig.recommend({"ram_gb": 16, "vram_gb": 8})["routing.learning.lora.schedule"] == "weekly"
    assert autoconfig.recommend({"ram_gb": 16, "vram_gb": 0})["routing.learning.lora.schedule"] == "off"
    rec = autoconfig.recommend({"ram_gb": 16, "vram_gb": 8})
    assert rec["profile.memory"] and rec["profile.lessons"] and rec["routing.learning.recall_examples"] == 2
    for key, value in autoconfig.recommend({"ram_gb": 16, "vram_gb": 8}).items():
        schema.validate(schema.find(key), value)  # every recommendation passes validation


def test_autoconfig_apply(tree, monkeypatch):
    import lora_schedule
    monkeypatch.setattr(lora_schedule, "sync", lambda settings, *a, **k: {"ok": True, "state": settings.get("schedule")})
    monkeypatch.setattr(autoconfig, "detect", lambda: {"ram_gb": 32, "vram_gb": 8, "gpu": "RTX 4060", "language": "cs"})
    h = make_hub(tree)
    r = h.auto_apply()
    assert r["applied"]["lazy_loading.max_ram_gb"] == 14
    assert r["lora"] == {"ok": True, "state": "weekly"}
    assert h.main.plain()["lazy_loading"]["max_ram_gb"] == 14
    assert h.auto_preview()["changes"] == []


# --- iPhone connector state ------------------------------------------------------------------------
def test_remote_state_matches_connector_format(tmp_path):
    rs = RemoteState(str(tmp_path / "data" / "oauth_state.json"))
    assert rs.summary()["has_password"] is False
    with pytest.raises(ValueError):
        rs.set_password("short")
    rs.set_password("tajneheslo123")
    state = json.loads((tmp_path / "data" / "oauth_state.json").read_text())
    p = state["password"]
    digest = hashlib.pbkdf2_hmac("sha256", b"tajneheslo123", bytes.fromhex(p["salt"]), int(p["iterations"]))
    assert hmac.compare_digest(digest.hex(), p["hash"])  # what remote/oauth.check_password does
    key = rs.new_api_key("PocketPal")
    assert key.startswith("jarvis-") and hashlib.sha256(key.encode()).hexdigest() in json.loads(
        (tmp_path / "data" / "oauth_state.json").read_text())["api_keys"]
    assert key not in (tmp_path / "data" / "oauth_state.json").read_text()  # never stored in plain text
    rs.sign_out_all()
    assert rs.summary() == {"has_password": True, "api_keys": 0, "devices": 0, "clients": 0}


# --- HTTP ----------------------------------------------------------------------------------------
@pytest.fixture
def served(tree):
    h = make_hub(tree)
    httpd, url = hub_mod.serve(h)
    yield h, url, hub_mod.Handler.token
    httpd.shutdown()


def call(url, path, token=None, body=None, host=None):
    req = urllib.request.Request(url.rstrip("/") + path, data=json.dumps(body).encode() if body is not None else None)
    if token:
        req.add_header("X-Hub-Token", token)
    if body is not None:
        req.add_header("Content-Type", "application/json")
    if host:
        req.add_header("Host", host)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_http_requires_token_and_local_host(served):
    h, url, token = served
    assert call(url, "/api/state")[0] == 401
    assert call(url, "/api/state", "wrong")[0] == 401
    assert call(url, "/api/state", token, host="evil.example:80")[0] in (401, 403)
    code, body = call(url, "/api/state", token)
    assert code == 200 and json.loads(body)["values"]["main"]["assistant_name"] == "Jarvis"
    code, page = call(url, "/")
    assert code == 200 and token.encode() in page and b"__HUB_TOKEN__" not in page
    assert call(url, "/../hub.py")[0] == 404
    assert call(url, "/app.js")[0] == 200


def test_http_save_roundtrip(served):
    h, url, token = served
    code, body = call(url, "/api/save", token, {"main": {"assistant_name": "Edith"}})
    assert code == 200 and json.loads(body)["ok"]
    assert h.main.plain()["assistant_name"] == "Edith"
    code, body = call(url, "/api/save", token, {"main": {"http_listen.port": 5}})
    assert json.loads(body)["ok"] is False
    code, body = call(url, "/api/status", token)
    st = json.loads(body)
    assert code == 200 and any(s["id"] == "jarvis" for s in st["services"]) and "system" in st
    code, body = call(url, "/api/remote/password", token, {"password": "dlouhehesloxx"})
    assert code == 200
    code, body = call(url, "/api/remote", token)
    assert json.loads(body)["state"]["has_password"] is True
    assert call(url, "/api/service", token, {"id": "evil", "action": "start"})[0] == 400
    assert call(url, "/api/login", token, {"service": "rm -rf"})[0] == 400


def test_pc_log(tree):
    h = make_hub(tree)
    d = tree / "server" / "data" / "pc"
    d.mkdir(parents=True)
    (d / "actions.jsonl").write_text('{"time": "2026-12-07T10:00:00", "action": "move", "summary": "x", "status": "done"}\nbad\n',
                                     encoding="utf-8")
    (d / "undo.json").write_text(json.dumps([{"batch": "b", "time": "t", "request": "r", "items": [{}, {}]}]), encoding="utf-8")
    log = h.pc_log()
    assert log["entries"][0]["action"] == "move" and log["undo"] == [{"time": "t", "request": "r", "items": 2}]


def test_real_config_pc_yaml_loads_and_saves(tmp_path):
    """The real config.pc.yaml of this branch goes through the Hub without losing anything."""
    src = os.path.join(os.path.dirname(HUB), "server", "configs", "config.pc.yaml")
    store = ConfigStore(str(tmp_path / "config.user.yaml"), template=src)
    store.ensure()
    before = yaml.safe_load(open(src, encoding="utf-8"))
    store.update({"assistant_name": "Test"})
    after = yaml.safe_load((tmp_path / "config.user.yaml").read_text(encoding="utf-8"))
    before["assistant_name"] = "Test"
    assert after == before
    # every value present in the real config passes the Hub's validation
    for f in schema.fields():
        if f["file"] != schema.MAIN or f.get("virtual"):
            continue
        v = get_path(before, f["key"], KeyError)
        if v is KeyError or v is None:
            continue
        schema.validate(f, v)


def test_times_and_words_stay_strings_for_pyyaml(tree):
    """Jarvis reads the config with PyYAML (YAML 1.1): 14:30 would be 870 and yes would be True."""
    h = make_hub(tree)
    r = h.save({"main": {"modes.modes.school.schedule": [{"week": 1, "days": ["po"], "from": "08:00", "to": "14:30"}],
                         "modes.modes.night.schedule": [{"days": "daily", "from": "23:00", "to": "07:00"}],
                         "pc_control.always_confirm": ["yes", "move"], "modes.game.games": ["cs2.exe"]}})
    assert r["ok"]
    data = yaml.safe_load((tree / "server" / "configs" / "config.user.yaml").read_text(encoding="utf-8"))
    assert data["modes"]["modes"]["school"]["schedule"][0]["to"] == "14:30"
    assert data["modes"]["modes"]["night"]["schedule"][0] == {"days": "daily", "from": "23:00", "to": "07:00"}
    assert data["pc_control"]["always_confirm"] == ["yes", "move"]
    assert data["modes"]["game"]["games"] == ["cs2.exe"]
    text = (tree / "server" / "configs" / "config.user.yaml").read_text(encoding="utf-8")
    assert "games: [cs2.exe] # exe names" in text  # the empty [] stays a one-line list with its comment


def test_autoconfig_keeps_a_chosen_model():
    rec = autoconfig.recommend({"ram_gb": 16, "vram_gb": 8})
    changes = autoconfig.diff({"local": {"model": "llama3.1:8b"}}, rec, get_path)
    assert not any(c["key"] == "local.model" for c in changes)
    changes = autoconfig.diff({"local": {}}, rec, get_path)
    assert any(c["key"] == "local.model" and c["new"] == "auto" for c in changes)


def test_remote_backups_are_separate(tree):
    h = make_hub(tree)
    h.save({"main": {"assistant_name": "A"}, "remote": {"listen.port": 8020}})
    h.save({"main": {"assistant_name": "B"}, "remote": {"listen.port": 8030}})
    assert len(h.main.backups()) == 2 and len(h.remote.backups()) == 2
    assert all(b["name"].startswith("remote-config.") for b in h.remote.backups())


def test_profile_read_edit_forget(tree):
    h = make_hub(tree)
    data = tree / "server" / "data"
    data.mkdir(parents=True)
    (data / "profile.json").write_text(json.dumps({
        "facts": [{"text": "Poslouchá hudbu na Spotify", "time": "2026-12-01T10:00:00"}, {"text": "Říkej mi Tome", "time": "t2"}],
        "habits": {"weekday evening": {"music": 5, "email": 1}}}, ensure_ascii=False), encoding="utf-8")
    import learning
    p = learning.read_profile(str(tree / "server"), h.main.plain())
    assert [f["text"] for f in p["facts"]] == ["Poslouchá hudbu na Spotify", "Říkej mi Tome"]
    assert p["habits"][0] == {"slot": "weekday evening", "topic": "music", "count": 5, "habit": True}
    p = learning.write_profile(str(tree / "server"), h.main.plain(), ["Poslouchá hudbu na Spotify", "  Má rád   kafe ", "", "má rád kafe"])
    assert [f["text"] for f in p["facts"]] == ["Poslouchá hudbu na Spotify", "Má rád kafe"]
    assert p["facts"][0]["time"] == "2026-12-01T10:00:00"  # kept
    assert (data / "profile.json.bak").exists()
    p = learning.write_profile(str(tree / "server"), h.main.plain(), None, clear_habits=True)
    assert p["habits"] == [] and len(p["facts"]) == 2
    with pytest.raises(ValueError):
        learning.write_profile(str(tree / "server"), h.main.plain(), ["x" * 301])


def test_learning_status(tree):
    h = make_hub(tree)
    d = tree / "server" / "data" / "distill"
    d.mkdir(parents=True)
    (d / "local_stats.json").write_text(json.dumps({"parse_task": {"reviewed": 60, "approved": 58, "recent": [1] * 58 + [0] * 2},
                                                   "chitchat": {"reviewed": 10, "approved": 5, "recent": [1, 0] * 5}}))
    lines = [json.dumps({"source": "claude", "time": f"2026-12-0{i}T00:00:00", "messages": []}) for i in range(1, 6)]
    lines.append(json.dumps({"source": "other", "time": "2026-12-09"}))
    (d / "parse_task.jsonl").write_text("\n".join(lines) + "\nbroken\n")
    (d / "finetuned.json").write_text(json.dumps({"model": "jarvis-local:latest", "trained_until": "2026-12-03T00:00:00"}))
    import learning
    s = learning.learning_status(str(tree / "server"), h.main.plain())
    assert s["examples"] == 5 and s["new_examples"] == 2 and not s["lora_ready"]
    by = {x["stage"]: x for x in s["stages"]}
    assert by["parse_task"]["trusted"] and not by["chitchat"]["trusted"]


def test_profile_http(served):
    h, url, token = served
    code, body = call(url, "/api/profile", token)
    assert code == 200 and json.loads(body)["profile"]["facts"] == []
    code, body = call(url, "/api/profile", token, {"facts": ["Bydlí v Brně"]})
    assert code == 200 and json.loads(body)["facts"][0]["text"] == "Bydlí v Brně"
    assert call(url, "/api/lora", token, {})[0] == 400  # no train_lora.py in the test tree


def test_lessons_edit(tree):
    h = make_hub(tree)
    import learning
    p = learning.write_profile(str(tree / "server"), h.main.plain(), lessons=["Ptej se na čas schůzky", "ptej se na čas schůzky"])
    assert [x["text"] for x in p["lessons"]] == ["Ptej se na čas schůzky"] and p["facts"] == []


def test_memory_search_and_delete(tree):
    h = make_hub(tree)
    d = tree / "server" / "data"
    d.mkdir(parents=True, exist_ok=True)
    rows = [{"time": f"2026-12-0{i} 10:00", "question": q, "answer": a} for i, (q, a) in enumerate(
        [("pusť hudbu", "Pouštím Spotify"), ("co mám zítra", "Zítra máš školu"), ("pusť rock hudbu", "Pouštím rock")], 1)]
    (d / "memory.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\nbroken\n", encoding="utf-8")
    import learning
    cfg = h.main.plain()
    r = learning.read_memory(str(tree / "server"), cfg)
    assert r["matches"] == 3 and r["items"][0]["question"] == "pusť rock hudbu"  # newest first
    r = learning.read_memory(str(tree / "server"), cfg, "HUDBU pusť")
    assert [x["question"] for x in r["items"]] == ["pusť rock hudbu", "pusť hudbu"]
    stale = {"i": 0, "time": "wrong"}
    assert learning.delete_memory(str(tree / "server"), cfg, [stale])["removed"] == 0  # time must match
    first = r["items"][1]
    assert learning.delete_memory(str(tree / "server"), cfg, [first])["removed"] == 1
    left = learning.read_memory(str(tree / "server"), cfg)
    assert [x["question"] for x in left["items"]] == ["pusť rock hudbu", "co mám zítra"]
    assert (d / "memory.jsonl.bak").exists()
    assert learning.delete_memory(str(tree / "server"), cfg, everything=True)["removed"] == 3  # incl. the broken line
    assert learning.read_memory(str(tree / "server"), cfg)["total"] == 0


def test_lora_schedule_args_and_sync():
    import lora_schedule
    assert lora_schedule.schtasks_args({"schedule": "off"}, "py", "/hub", "c.yaml") is None
    a = lora_schedule.schtasks_args({"schedule": "weekly", "weekday": 6, "time": "03:30"}, "C:/v/python.exe", "/hub", "c.yaml")
    assert a[:6] == ["schtasks", "/Create", "/F", "/TN", "Jarvis LoRA", "/TR"]
    assert a[-4:] == ["/SC", "WEEKLY", "/D", "SUN"] and "03:30" in a and "lora_scheduled.py" in a[6]
    calls = []

    class P:
        returncode = 0
        stdout = stderr = ""

    def fake(args, **kw):
        calls.append(args)
        return P()
    assert lora_schedule.sync({"schedule": "daily", "time": "02:00"}, "py", "/hub", "c", run=fake) == {"ok": True, "state": "daily"}
    assert calls[-1][-2:] == ["/SC", "DAILY"]
    assert lora_schedule.sync({"schedule": "off"}, "py", "/hub", "c", run=fake)["state"] == "off"
    assert calls[-1][:2] == ["schtasks", "/Delete"]


def test_save_lora_and_comms_fields(tree, monkeypatch):
    import lora_schedule
    seen = []
    monkeypatch.setattr(lora_schedule, "sync", lambda settings, *a, **k: seen.append(dict(settings)) or {"ok": True, "state": settings["schedule"]})
    h = make_hub(tree)
    r = h.save({"main": {"routing.learning.lora.schedule": "weekly", "routing.learning.lora.time": "4:15",
                         "profile.memory": False, "profile.lessons": False, "routing.learning.recall_examples": 0,
                         "comms.calls.phone.enabled": True, "comms.calls.phone.to_number": "+420777123456",
                         "comms.proactive.briefing.time": "06:45", "comms.proactive.briefing.weekend_time": "off"}})
    assert r["ok"], r
    assert r["lora"] == {"ok": True, "state": "weekly"} and seen[0]["time"] == "04:15"
    cfg = yaml.safe_load((tree / "server" / "configs" / "config.user.yaml").read_text(encoding="utf-8"))
    assert cfg["profile"]["memory"] is False and cfg["profile"]["lessons"] is False
    assert cfg["routing"]["learning"]["recall_examples"] == 0
    assert cfg["comms"]["calls"]["phone"]["enabled"] is True and cfg["comms"]["calls"]["phone"]["to_number"] == "+420777123456"
    assert cfg["comms"]["proactive"]["briefing"]["time"] == "06:45"  # a string for PyYAML, not 405
    assert any("Twilio" in w["en"] and "account_sid" in w["en"] for w in r["warnings"])  # sid and number missing
    bad = h.save({"main": {"comms.calls.phone.to_number": "777123456", "comms.calls.phone.account_sid": "XX1"}})
    assert set(bad["errors"]) == {"main:comms.calls.phone.to_number", "main:comms.calls.phone.account_sid"}


def test_comms_action_validates(tree):
    h = make_hub(tree)
    with pytest.raises(FileNotFoundError):
        h.actions.comms("test")  # comms_setup.py not in the test tree
    (tree / "server" / "comms_setup.py").write_text("print('ok')")
    with pytest.raises(ValueError):
        h.actions.comms("rm")


def test_comms_through_running_jarvis(tree, monkeypatch):
    h = make_hub(tree)
    import actions as actions_mod
    sent = []
    monkeypatch.setattr(actions_mod.status, "http_json", lambda url, timeout=0, data=None: sent.append((url, data)) or {"ok": True, "trial": False})
    job = h.actions.comms("twilio-check", "http://127.0.0.1:8004")
    assert sent == [("http://127.0.0.1:8004/comms/test-call", {"kind": "check"})]
    assert job["running"] is False and '"ok": true' in job["output"]


def test_finetune_python_prefers_venv_finetune(tmp_path):
    from actions import Actions
    root = tmp_path / "Jarvis"
    server = root / "hugginggpt" / "server"
    server.mkdir(parents=True)
    a = Actions({"root": str(root), "server": str(server), "remote": "", "hub": "", "config": "", "remote_config": ""})
    assert a.python_finetune() == a.python()  # no finetune env: the normal Python
    exe = root / ".venv-finetune" / "bin" / "python"
    exe.parent.mkdir(parents=True)
    exe.write_text("")
    assert a.python_finetune() == str(exe)


def test_close_apps_accepts_rules_and_names(tmp_path):
    f = schema.find("modes.game.close_apps", schema.MAIN)
    v = schema.validate(f, ["OneDrive.exe", {"name": "WINWORD.EXE", "restore": "ask"},
                            {"name": "EXCEL.EXE", "restore": "", "save": True}, {"name": "", "restore": "ask"}])
    assert v == ["OneDrive.exe", {"name": "WINWORD.EXE", "restore": "ask"}, {"name": "EXCEL.EXE", "save": True}]
    for bad in (["notes.txt"], [{"name": "a.exe", "restore": "sometimes"}], "WINWORD.EXE", [{"name": "a.exe", "save": "yes"}]):
        with pytest.raises(schema.Invalid):
            schema.validate(f, bad)
    # PR 4's config shape goes through the store and keeps the comment after the list
    path = tmp_path / "c.yaml"
    path.write_text("modes:\n  game:\n    close_apps:\n      - {name: WINWORD.EXE, restore: ask}\n"
                    "      - {name: EXCEL.EXE, restore: ask}\n    # - {name: OneDrive.exe, restore: auto}\n"
                    "    close_wait_seconds: 10\n", encoding="utf-8")
    store = ConfigStore(str(path), backup_dir=str(tmp_path / "b"))
    schema.validate(f, get_path(store.plain(), "modes.game.close_apps"))
    store.update({"modes.game.close_apps": [{"name": "WINWORD.EXE", "restore": "auto"}, "Teams.exe"]})
    text = path.read_text(encoding="utf-8")
    assert "# - {name: OneDrive.exe, restore: auto}" in text and "close_wait_seconds: 10" in text
    assert yaml.safe_load(text)["modes"]["game"]["close_apps"] == [{"name": "WINWORD.EXE", "restore": "auto"}, "Teams.exe"]


def test_updater_prefers_update_orion_and_admin_autostart(tmp_path):
    from actions import Actions
    repo = tmp_path / "ORION"
    root = repo / "hugginggpt"
    (root / "server").mkdir(parents=True)
    scripts = repo / "installer" / "scripts"
    scripts.mkdir(parents=True)
    for n in ("update-jarvis.ps1", "update-orion.ps1"):
        (scripts / n).write_text("")
    a = Actions({"root": str(root), "server": str(root / "server"), "remote": "", "hub": "", "config": "", "remote_config": ""})
    assert a.updater().endswith("update-orion.ps1")
    assert a.admin_script() is None
    (scripts / "admin-autostart-orion.ps1").write_text("")
    assert a.admin_script().endswith("admin-autostart-orion.ps1")
    st = a.admin_autostart_status()
    if os.name != "nt":
        assert st == {"supported": False, "enabled": False, "script": True}
        with pytest.raises(RuntimeError):
            a.admin_autostart(True)
