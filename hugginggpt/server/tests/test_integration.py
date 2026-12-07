"""JARVIS end to end with the apps: planning -> app task -> answer, with the LLM and the
apps faked. Loads awesome_chat.py with configs/config.pc.yaml (inference on Hugging Face
so no local model server is needed)."""
import json
import os
import runpy
import sys
import tempfile
import types
import unittest
from unittest import mock

import yaml

SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_jarvis():
    tmp = tempfile.mkdtemp()
    with open(os.path.join(SERVER, "configs", "config.pc.yaml"), encoding="utf-8") as f:
        config = yaml.safe_load(f)
    config.update(inference_mode="huggingface", log_file=os.path.join(tmp, "debug.log"))
    config["huggingface"]["token"] = "hf_test"
    config["apps"]["data_dir"] = os.path.join(tmp, "apps")
    config["modes"]["data_dir"] = os.path.join(tmp, "modes")
    config["modes"]["signal_file"] = os.path.join(tmp, "modes", "game_mode.json")
    config["pc_control"]["data_dir"] = os.path.join(tmp, "pc")
    config["comms"]["data_dir"] = os.path.join(tmp, "comms")
    config["routing"]["learning"]["dataset_dir"] = os.path.join(tmp, "distill")
    path = os.path.join(tmp, "config.yaml")
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(config, f, allow_unicode=True)
    stubs = {"diffusers": types.ModuleType("diffusers"), "diffusers.utils": types.ModuleType("diffusers.utils")}
    stubs["diffusers.utils"].load_image = lambda *a, **k: None
    stubs["pydub"] = types.ModuleType("pydub")  # needs audioop, which Python 3.13 removed; audio is not under test
    stubs["pydub"].AudioSegment = object
    tokens = types.ModuleType("get_token_ids")  # tiktoken needs a download; counting is not under test
    tokens.get_token_ids_for_task_parsing = tokens.get_token_ids_for_choose_model = lambda *a: []
    tokens.count_tokens = lambda enc, text: len(text) // 4
    tokens.get_max_context_length = lambda model: 200000
    tokens.is_openai_model = lambda model: False
    tokens.set_default_max_context_length = lambda n: None
    stubs["get_token_ids"] = tokens
    cwd, argv = os.getcwd(), sys.argv
    os.chdir(SERVER)
    sys.path.insert(0, SERVER)
    sys.argv = ["awesome_chat.py", "--config", path, "--mode", "none"]
    try:
        with mock.patch.dict(sys.modules, stubs):
            copy = runpy.run_path(os.path.join(SERVER, "awesome_chat.py"), run_name="__main__")
            return copy["chat_huggingface"].__globals__  # run_path returns a copy; patch the real globals
    finally:
        sys.argv = argv
        os.chdir(cwd)


class Integration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.g = load_jarvis()

    def test_planner_knows_apps(self):
        self.assertIn('"email-to-calendar"', self.g["parse_task_tprompt"])
        demos = json.loads(self.g["parse_task_demos_or_presteps"])
        self.assertTrue(any("music-control" in m["content"] for m in demos))

    def test_app_task_runs_and_answers_directly(self):
        g = self.g
        stages = []

        def fake_send_request(data):
            stages.append(data["stage"])
            if data["stage"] == "parse_task":
                return json.dumps([{"task": "calendar", "id": 0, "dep": [-1], "args": {"text": "co mám zítra"}}])
            if data["stage"] == "app_command":
                self.assertEqual(data["messages"][1]["content"], "co mám zítra")
                return json.dumps({"action": "list", "start": "2026-12-08T00:00", "end": "2026-12-08T23:59"})
            raise AssertionError(f"unexpected stage {data['stage']}")

        calendar = mock.MagicMock()
        calendar.list.return_value = []
        with mock.patch.dict(g, {"send_request": fake_send_request}), \
                mock.patch("apps.calendars.GoogleCalendar.list", return_value=[]), \
                mock.patch("apps.calendars.OutlookCalendar.list", return_value=[]):
            answer = g["chat_huggingface"]([{"role": "user", "content": "co mám zítra?"}], "", "auto", "auto")
        self.assertEqual(stages, ["parse_task", "app_command"])  # no extra response_results call
        self.assertIn("V kalendáři nic není", answer["message"])

    def test_quick_music_skips_llm(self):
        g = self.g
        with mock.patch.dict(g, {"send_request": lambda data: self.fail("no LLM call expected")}), \
                mock.patch("apps.music.media_session", return_value=None), mock.patch("apps.music.press_media_key") as key:
            answer = g["chat_huggingface"]([{"role": "user", "content": "další"}], "", "auto", "auto")
        key.assert_called_with("next", 1)
        self.assertEqual(answer["message"], "Další skladba.")

    def test_app_error_is_reported(self):
        g = self.g

        def fake_send_request(data):
            if data["stage"] == "parse_task":
                return '[{"task": "google-docs", "id": 0, "dep": [-1], "args": {"text": "přečti dokument Plán"}}]'
            return '{"action": "read", "file": "Plán"}'

        with mock.patch.dict(g, {"send_request": fake_send_request}):
            answer = g["chat_huggingface"]([{"role": "user", "content": "přečti dokument Plán"}], "", "auto", "auto")
        self.assertIn("Google účet není připojený", answer["message"])

    def test_delete_needs_yes(self):
        g = self.g
        event = {"id": "a", "provider": "google", "title": "Zubař", "start": None, "end": None, "all_day": False, "location": "", "description": ""}
        import datetime as dt
        from zoneinfo import ZoneInfo
        tz = ZoneInfo("Europe/Prague")
        event.update(start=dt.datetime(2026, 12, 9, 8, tzinfo=tz), end=dt.datetime(2026, 12, 9, 9, tzinfo=tz))

        def fake_send_request(data):
            if data["stage"] == "parse_task":
                return '[{"task": "calendar", "id": 0, "dep": [-1], "args": {"text": "zruš zubaře ve středu"}}]'
            return '{"action": "delete", "match": {"query": "zubař", "start": "2026-12-09T00:00", "end": "2026-12-09T23:59"}}'

        with mock.patch.dict(g, {"send_request": fake_send_request}), \
                mock.patch("apps.calendars.GoogleCalendar.list", return_value=[event]), \
                mock.patch("apps.calendars.OutlookCalendar.list", return_value=[]), \
                mock.patch("apps.calendars.GoogleCalendar.delete") as delete:
            ask = g["chat_huggingface"]([{"role": "user", "content": "zruš zubaře ve středu"}], "", "auto", "auto")
            self.assertIn("Opravdu zrušit Zubař", ask["message"])
            delete.assert_not_called()
            done = g["chat_huggingface"]([{"role": "user", "content": "ano"}], "", "auto", "auto")
        delete.assert_called_once()
        self.assertIn("Zrušeno: Zubař", done["message"])

    def test_route_prefers_claude_for_app_command(self):
        self.assertEqual(self.g["choose_backends"]("app_command", {"messages": [{"content": "x"}]})[0], "claude")


    # --- modes ---
    def test_planner_knows_modes(self):
        self.assertIn('"jarvis-mode"', self.g["parse_task_tprompt"])

    def test_quick_mode_command_skips_llm(self):
        g = self.g
        modes = g["MODES"]
        try:
            with mock.patch.dict(g, {"send_request": lambda data: self.fail("no LLM call expected")}):
                answer = g["chat_huggingface"]([{"role": "user", "content": "jsem ve škole do 23:59"}], "", "auto", "auto")
            self.assertIn("školní režim do 23:59", answer["message"])
            self.assertEqual(modes.current, "school")
            with mock.patch.dict(g, {"send_request": lambda data: self.fail("no LLM call expected")}):
                answer = g["chat_huggingface"]([{"role": "user", "content": "automatický režim"}], "", "auto", "auto")
            self.assertIn("automatické", answer["message"])
        finally:
            modes.state.put("modes", "manual", None)

    def test_mode_task_from_planner_answers_directly(self):
        g = self.g
        modes = g["MODES"]
        stages = []

        def fake_send_request(data):
            stages.append(data["stage"])
            if data["stage"] == "parse_task":
                return json.dumps([{"task": "jarvis-mode", "id": 0, "dep": [-1],
                                    "args": {"text": "přepni na režim, kdy jsem ve vyučování, do 23:58"}}])
            if data["stage"] == "app_command":
                return json.dumps({"action": "set", "mode": "school", "until": "23:58"})
            raise AssertionError(f"unexpected stage {data['stage']}")

        try:
            with mock.patch.dict(g, {"send_request": fake_send_request}):
                answer = g["chat_huggingface"]([{"role": "user", "content": "přepni mě prosím na ten režim, kdy jsem ve vyučování, až do 23:58 dnes večer"}], "", "auto", "auto")
            self.assertEqual(stages, ["parse_task", "app_command"])
            self.assertIn("školní režim do 23:58", answer["message"])
        finally:
            modes.state.put("modes", "manual", None)
            modes.tick()

    def test_game_mode_keeps_local_model_off_the_gpu(self):
        g = self.g
        modes = g["MODES"]
        data = {"messages": [{"content": "x"}]}
        self.assertEqual(g["choose_backends"]("chitchat", data)[0], "local")
        with mock.patch.object(modes, "current", "game"):
            order = g["choose_backends"]("chitchat", data)
            self.assertEqual(order[-1], "local")  # only as the last resort
            self.assertNotEqual(order[0], "local")
            with mock.patch.dict(modes.game_cfg, {"local_llm_while_gaming": "never"}):
                self.assertNotIn("local", g["choose_backends"]("chitchat", data))
            with mock.patch("requests.post") as post:
                result = g["local_model_inference"]("runwayml/stable-diffusion-v1-5", {"text": "kočka"}, "text-to-image")
            post.assert_not_called()
            self.assertIn("Game mode", result["error"])

    def test_notify_and_mode_endpoints(self):
        g = self.g
        captured = {}
        with mock.patch.object(g["waitress"], "serve", lambda app, host, port: captured.setdefault("app", app)):
            g["server"]()
        client = captured["app"].test_client()
        modes = g["MODES"]
        toasts = []
        with mock.patch.object(modes.system, "toast", lambda title, text: toasts.append((title, text))), \
                mock.patch.object(modes, "resolve", return_value=("normal", "default")):
            modes.tick()
            self.assertEqual(client.get("/mode").json["mode"], "normal")
            answer = client.post("/notify", json={"category": "calendar", "title": "Za 10 min", "text": "Trénink"}).json
            self.assertEqual(answer, {"sent": "pc", "mode": "normal"})
            self.assertEqual(toasts, [(f"{modes.name}: Za 10 min", "Trénink")])
            self.assertEqual(modes.name, g["config"].get("assistant_name") or "ORION")
            self.assertEqual(client.post("/notify", json={}).status_code, 400)

    def test_comms_is_wired_in(self):
        g = self.g
        comms = g["COMMS"]
        self.assertIsNotNone(comms)
        self.assertEqual(type(g["MODES"].phone).__name__, "PhoneFanout")  # phone pushes also go to Telegram
        self.assertEqual(comms.name, g["config"].get("assistant_name") or "Jarvis")

    def test_quick_reminder_skips_llm(self):
        g = self.g
        with mock.patch.dict(g, {"send_request": lambda data: self.fail("no LLM call expected")}):
            answer = g["chat_huggingface"]([{"role": "user", "content": "připomeň mi za 20 minut vyndat prádlo"}], "", "auto", "auto")
        self.assertTrue(answer["message"].startswith("Připomenu ti to dnes v") or answer["message"].startswith("Připomenu ti to zítra v"))
        self.assertEqual(g["COMMS"].proactive.list_reminders()[-1]["text"], "vyndat prádlo")
        g["COMMS"].proactive.clear_reminders()

    def test_phone_message_runs_the_whole_pipeline(self):
        g = self.g
        seen = []

        def fake_chat(messages, *a, **k):
            seen.append(messages)
            return {"message": "Ahoj"}
        with mock.patch.dict(g, {"chat_huggingface": fake_chat}):
            self.assertEqual(g["_comms_ask"]("ahoj", [{"role": "assistant", "content": "Tady Jarvis."}]), "Ahoj")
        self.assertEqual(seen[0][-1], {"role": "user", "content": "ahoj"})
        self.assertEqual(len(seen[0]), 2)

    def test_comms_endpoints_for_jarvis_hub(self):
        g = self.g
        captured = {}
        with mock.patch.object(g["waitress"], "serve", lambda app, host, port: captured.setdefault("app", app)):
            g["server"]()
        client = captured["app"].test_client()
        status = client.get("/comms/status").json
        self.assertFalse(status["phone"]["enabled"])
        self.assertEqual(status["policy"]["school"], "urgent_only")
        answer = client.post("/comms/test-call", json={"kind": "phone"})
        self.assertEqual(answer.status_code, 400)  # no Twilio credentials in the test config
        self.assertIn("missing", answer.json["error"])
        self.assertFalse(client.post("/comms/test-call", json={"kind": "check"}).json["ok"])
        self.assertEqual(client.post("/comms/test-call", json={"kind": "nope"}).status_code, 400)


class PCIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.g = load_jarvis()

    def test_planner_knows_pc_control(self):
        self.assertIn('"pc-control"', self.g["parse_task_tprompt"])
        self.assertEqual(self.g["choose_backends"]("pc_command", {"messages": [{"content": "x"}]})[0], "claude")

    def test_delete_waits_for_code_then_runs(self):
        g = self.g
        folder = tempfile.mkdtemp()
        target = os.path.join(folder, "stare.tmp")
        open(target, "w").close()

        def fake_send_request(data):
            if data["stage"] == "parse_task":
                return json.dumps([{"task": "pc-control", "id": 0, "dep": [-1], "args": {"text": "smaž stare.tmp"}}])
            if data["stage"] == "pc_command":
                return json.dumps({"steps": [{"action": "delete", "args": {"paths": [target]}}]})
            raise AssertionError(data["stage"])

        with mock.patch.dict(g, {"send_request": fake_send_request}):
            answer = g["chat_huggingface"]([{"role": "user", "content": "smaž stare.tmp"}], "", "auto", "auto")["message"]
        self.assertIn("potvrzení", answer)
        self.assertTrue(os.path.exists(target))
        code = answer.split("ano ")[1][:4]
        with mock.patch.dict(g, {"send_request": lambda data: self.fail("no LLM call expected")}):
            done = g["chat_huggingface"]([{"role": "user", "content": f"ano {code}"}], "", "auto", "auto")["message"]
        self.assertIn("Smazáno", done)
        self.assertFalse(os.path.exists(target))
        with mock.patch.dict(g, {"send_request": lambda data: self.fail("no LLM call expected")}):
            g["chat_huggingface"]([{"role": "user", "content": "vrať to"}], "", "auto", "auto")
        self.assertTrue(os.path.exists(target))

    def test_claude_always_checks_local_pc_steps(self):
        g = self.g
        plan = json.dumps({"steps": [{"action": "set_volume", "args": {"level": 10}}]})
        stages = dict(g["config"]["routing"].get("stages") or {}, pc_command="local")
        reviews = []

        def claude(data, api_key, pool="primary"):
            reviews.append(pool)
            return "APPROVED"

        with mock.patch.dict(g["config"]["routing"], {"stages": stages}), \
                mock.patch.dict(g, {"send_local_request": lambda data: plan, "send_anthropic_request": claude}), \
                mock.patch.object(g["LEARNING"], "should_review", return_value=False):
            ask = g["pc_llm"]("", "auto", "auto")
            self.assertEqual(ask("system", "ztlum to"), plan)
            self.assertTrue(ask.verified)
            self.assertEqual(reviews, ["review"])  # reviewed although learning would skip it

        def claude_down(data, api_key, pool="primary"):
            return {"error": {"message": "limit"}, "unavailable": False}

        with mock.patch.dict(g["config"]["routing"], {"stages": stages}), \
                mock.patch.dict(g, {"send_local_request": lambda data: plan, "send_anthropic_request": claude_down}):
            ask = g["pc_llm"]("", "auto", "auto")
            ask("system", "ztlum to")
            self.assertFalse(ask.verified)  # so PC control will ask before any change

    def test_pc_questions_go_to_the_phone_as_proposals(self):
        g = self.g
        with mock.patch.object(g["COMMS"], "propose", return_value="telegram") as propose:
            self.assertEqual(g["_pc_notify"]("Aplikace neodpovídá", "Word visí.\nPotvrď odpovědí „ano 1234“ (platí 10 min), nebo „ne“.", "high"),
                             "telegram")
            propose.assert_called_once()
            with mock.patch.object(g["MODES"], "notify", return_value="pc") as notify:
                g["_pc_notify"]("Grafika horká", "85 °C", "high")
            propose.assert_called_once()
            notify.assert_called_once_with("system", "Grafika horká", "85 °C", "high")


if __name__ == "__main__":
    unittest.main()
