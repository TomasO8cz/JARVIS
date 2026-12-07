"""Tests of the ORION installer that run on any OS (Windows calls are rehearsed with --dry-run).

    cd installer && python -m pytest -q tests
"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
INSTALLER = os.path.dirname(HERE)
ROOT = os.path.dirname(INSTALLER)
SERVER = os.path.join(ROOT, "hugginggpt", "server")
FIX = os.path.join(HERE, "fixtures")
sys.path.insert(0, INSTALLER)

from orion_setup import bundle, hardware, plan  # noqa: E402
from orion_setup.i18n import set_lang, t  # noqa: E402


def hw(name):
    with open(os.path.join(FIX, f"ps_{name}.json"), encoding="utf-8") as f:
        raw = f.read()
    smi_file = os.path.join(FIX, f"smi_{name}.csv")
    smi = open(smi_file, encoding="utf-8").read() if os.path.exists(smi_file) else ""
    return hardware.parse(raw, smi)


TIERS = plan.load_tiers(SERVER)


class Hardware(unittest.TestCase):
    def test_tomas_pc(self):
        h = hw("tomas")
        self.assertTrue(h["cuda"])
        self.assertEqual(h["gpu"]["name"], "NVIDIA GeForce RTX 4060")
        self.assertEqual(h["gpu"]["vram_gb"], 8.0)  # nvidia-smi, not the capped 4 GB from the registry
        self.assertEqual(round(h["ram_gb"]), 16)
        self.assertEqual([(d["letter"], d["kind"]) for d in h["disks"]], [("C", "SSD"), ("D", "HDD")])
        self.assertEqual(h["system_drive"], "C")

    def test_single_item_arrays_from_powershell_51(self):
        h = hw("laptop")
        self.assertFalse(h["cuda"])
        self.assertEqual(h["gpu"]["vendor"], "intel")
        self.assertEqual(len(h["disks"]), 1)
        self.assertEqual(h["disks"][0]["kind"], "SSD")  # NVMe bus, media "Unspecified"

    def test_describe(self):
        set_lang("cs")
        lines = hardware.describe(hw("tomas"), t)
        self.assertTrue(any("RTX 4060 (8 GB VRAM)" in line for line in lines))
        self.assertTrue(any(line.startswith("Disk D: HDD") for line in lines))


class Plan(unittest.TestCase):
    def test_tomas_pro_and_go(self):
        p = plan.build(hw("tomas"), {"name": "ORION", "claude": "pro", "chatgpt": "go", "tier": "auto"}, TIERS)
        self.assertEqual(p["primary_provider"], "both")
        self.assertTrue(p["install_claude_code"] and p["install_codex"])
        self.assertEqual(p["local_model"], "qwen3:8b")  # same as tiers.py for 8 GB
        self.assertEqual(p["tier"], "full")
        self.assertEqual(p["fast_dir"], "C:\\ORION\\models")
        self.assertEqual(p["slow_dir"], "D:\\ORION\\models")
        self.assertEqual(p["models_dirs"], ["C:\\ORION\\models", "D:\\ORION\\models"])
        self.assertIsNone(p["ollama_dir"])  # fast drive is the system drive: Ollama's default folder
        self.assertEqual(p["device"], "cuda:0")
        self.assertEqual(p["lazy_ram_gb"], 6)

    def test_no_subscription_is_local(self):
        p = plan.build(hw("tomas"), {"claude": "none", "chatgpt": "none"}, TIERS)
        self.assertEqual(p["primary_provider"], "local")
        self.assertFalse(p["install_claude_code"] or p["install_codex"])

    def test_claude_free_cannot_lead(self):
        p = plan.build(hw("tomas"), {"claude": "free", "chatgpt": "plus"}, TIERS)
        self.assertEqual(p["primary_provider"], "chatgpt")
        self.assertFalse(p["install_claude_code"])

    def test_every_choice_combination(self):
        for c in plan.CLAUDE_CHOICES:
            for g in plan.CHATGPT_CHOICES:
                p = plan.build(hw("laptop"), {"claude": c, "chatgpt": g}, TIERS)
                self.assertIn(p["primary_provider"], ["claude", "chatgpt", "both", "local"])
                if TIERS is not None:  # same answer as the server's own presets
                    config = {"subscriptions": {"claude": c, "chatgpt": g}, "primary_provider": "auto"}
                    TIERS.apply(config, log=lambda *_: None)
                    self.assertEqual(config["primary_provider"], p["primary_provider"], (c, g))

    def test_laptop_without_gpu(self):
        p = plan.build(hw("laptop"), {"claude": "none", "chatgpt": "none"}, TIERS)
        self.assertEqual(p["device"], "cpu")
        self.assertEqual(p["torch"], "cpu")
        self.assertEqual(p["tier"], "none")  # 8 GB RAM, no CUDA: expert models online
        self.assertEqual(p["local_model"], "qwen3:1.7b")
        self.assertIsNone(p["slow_dir"])

    def test_big_pc_two_ssds(self):
        h = hw("rtx5070")
        p = plan.build(h, {"claude": "max20", "chatgpt": "pro"}, TIERS)
        self.assertEqual(p["local_model"], "qwen3:14b")
        self.assertEqual(p["vision_model"], "qwen2.5vl:7b")
        self.assertEqual(p["fast_dir"], "E:\\ORION\\models")  # the NVMe C: is almost full
        self.assertIsNone(p["slow_dir"])  # no HDD
        self.assertEqual(p["install_dir"], "E:\\ORION")  # C: has only 15 GB free
        from orion_setup.main import torch_flavour
        self.assertEqual(torch_flavour(p, h), "cu128")  # RTX 50xx needs CUDA 12.8 PyTorch
        self.assertEqual(torch_flavour(plan.build(hw("tomas"), {}, TIERS), hw("tomas")), "cu118")

    def test_drive_override_and_small_disk(self):
        h = hw("tomas")
        p = plan.build(h, {"fast_drive": "D", "slow_drive": "-"}, TIERS)
        self.assertEqual(p["models_dirs"], ["D:\\ORION\\models"])
        self.assertEqual(p["ollama_dir"], "D:\\ORION\\ollama")
        small = dict(h, disks=[dict(h["disks"][0], free_gb=18)])
        self.assertEqual(plan.build(small, {}, TIERS)["tier"], "minimal")

    def test_summary_both_languages(self):
        p = plan.build(hw("tomas"), {"name": "Pepa", "claude": "pro", "chatgpt": "none"}, TIERS)
        for language in ["cs", "en"]:
            set_lang(language)
            text = "\n".join(plan.summary(p, t))
            self.assertIn("Pepa", text)
            self.assertIn("qwen3:8b", text)
        set_lang("cs")


@unittest.skipUnless(__import__("importlib").util.find_spec("ruamel"), "ruamel.yaml not installed")
class ConfigGen(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.out = os.path.join(self.tmp, "config.user.yaml")
        self.plan = dict(plan.build(hw("tomas"), {"name": "Pátek", "claude": "none", "chatgpt": "plus", "language": "en"}, TIERS),
                         timezone="Europe/London")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def load(self):
        import yaml
        with open(self.out, encoding="utf-8") as f:
            return yaml.safe_load(f)

    def test_new_install(self):
        from orion_setup import configgen
        configgen.generate(os.path.join(SERVER, "configs", "config.pc.yaml"), self.out, self.plan)
        c = self.load()
        self.assertEqual(c["assistant_name"], "Pátek")
        self.assertEqual(c["language"], "en")
        self.assertEqual(c["subscriptions"], {"claude": "none", "chatgpt": "plus"})
        self.assertEqual(c["primary_provider"], "auto")
        self.assertEqual(c["local"]["model"], "auto")
        self.assertEqual(c["models_dirs"], ["C:\\ORION\\models", "D:\\ORION\\models"])
        self.assertEqual(c["local_deployment"], "full")
        self.assertEqual(c["apps"]["timezone"], "Europe/London")
        self.assertEqual(c["modes"]["game"]["games"], [])
        self.assertFalse(c["apps"]["icloud"]["enabled"])
        # comments are kept for the Hub and for people reading the file
        text = open(self.out, encoding="utf-8").read()
        self.assertIn("# who leads", text)
        # and the server resolves the presets: ChatGPT Plus leads, the local model by VRAM
        if TIERS is not None:
            with mock.patch.object(TIERS, "gpu_memory_gb", return_value=8.0), mock.patch.object(TIERS, "ram_gb", return_value=16.0):
                resolved = TIERS.apply(c, log=lambda *_: None)
            self.assertEqual(resolved["primary_provider"], "chatgpt")
            self.assertEqual(resolved["local"]["model"], self.plan["local_model"])

    def test_update_keeps_user_values(self):
        from orion_setup import configgen
        base = os.path.join(SERVER, "configs", "config.pc.yaml")
        configgen.generate(base, self.out, self.plan)
        configgen.set_values(self.out, [("pc_control.permission_level", "careful"), ("local.model", "llama3.1:8b"),
                                        ("apps.icloud.enabled", True)])
        configgen.generate(base, self.out, None)  # update: new base, user's values win
        c = self.load()
        self.assertEqual(c["pc_control"]["permission_level"], "careful")
        self.assertEqual(c["local"]["model"], "llama3.1:8b")
        self.assertTrue(c["apps"]["icloud"]["enabled"])
        self.assertEqual(c["assistant_name"], "Pátek")
        self.assertTrue(os.listdir(os.path.join(self.tmp, "backups")))

    def test_cli(self):
        plan_file = os.path.join(self.tmp, "plan.json")
        json.dump(self.plan, open(plan_file, "w", encoding="utf-8"))
        r = subprocess.run([sys.executable, "-m", "orion_setup.configgen", "--base", os.path.join(SERVER, "configs", "config.pc.yaml"),
                            "--out", self.out, "--plan", plan_file], cwd=INSTALLER, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        r = subprocess.run([sys.executable, "-m", "orion_setup.configgen", "--base", "x", "--out", self.out,
                            "--set", 'assistant_name="Max"'], cwd=INSTALLER, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.load()["assistant_name"], "Max")


class Models(unittest.TestCase):
    def test_split_between_drives(self):
        from orion_setup import models
        dl = models.load_download(SERVER)
        fast, slow = models.split(dl, "full")
        self.assertIn("runwayml/stable-diffusion-v1-5", fast)
        self.assertIn("damo-vilab/text-to-video-ms-1.7b", slow)
        self.assertEqual(set(fast) | set(slow), set(dl.TIERS["full"]))
        self.assertEqual(models.split(dl, "minimal")[1], [])

    def test_bundle_copy_and_missing(self):
        from orion_setup import models
        tmp = tempfile.mkdtemp()
        try:
            usb = os.path.join(tmp, "usb")
            for name in ["runwayml/stable-diffusion-v1-5", "lllyasviel/ControlNet"]:
                os.makedirs(os.path.join(usb, "models", name, "unet"))
                open(os.path.join(usb, "models", name, "unet", "w.safetensors"), "wb").write(b"x" * 10)
            fast = os.path.join(tmp, "ssd")
            models.install(SERVER, "minimal", fast, None, bundle=usb, log=lambda *_: None, download=False)
            self.assertTrue(os.path.exists(os.path.join(fast, "runwayml/stable-diffusion-v1-5/unet/w.safetensors")))
            gone = models.missing(SERVER, "minimal", [fast])
            self.assertNotIn("runwayml/stable-diffusion-v1-5", gone)
            self.assertIn("lllyasviel/sd-controlnet-canny", gone)
            # a model already on the HDD is not fetched again onto the SSD
            hdd = os.path.join(tmp, "hdd")
            os.makedirs(os.path.join(hdd, "lllyasviel/sd-controlnet-canny"))
            open(os.path.join(hdd, "lllyasviel/sd-controlnet-canny/x.bin"), "wb").write(b"1")
            self.assertEqual(models.where("lllyasviel/sd-controlnet-canny", [fast, hdd]), hdd)
        finally:
            shutil.rmtree(tmp)


class OllamaBundle(unittest.TestCase):
    def test_copy_model_with_blobs(self):
        tmp = tempfile.mkdtemp()
        try:
            src, dst = os.path.join(tmp, "src"), os.path.join(tmp, "dst")
            manifest = bundle.manifest_path(src, "qwen3:8b")
            self.assertTrue(manifest.endswith(os.path.join("registry.ollama.ai", "library", "qwen3", "8b")))
            os.makedirs(os.path.dirname(manifest))
            os.makedirs(os.path.join(src, "blobs"))
            json.dump({"config": {"digest": "sha256:aaa"}, "layers": [{"digest": "sha256:bbb"}, {"digest": "sha256:ccc"}]},
                      open(manifest, "w"))
            for b in ["aaa", "bbb"]:
                open(os.path.join(src, "blobs", f"sha256-{b}"), "wb").write(b"data")
            self.assertFalse(bundle.copy_ollama_model("qwen3:8b", src, dst))  # a blob is missing: nothing copied
            open(os.path.join(src, "blobs", "sha256-ccc"), "wb").write(b"data")
            self.assertTrue(bundle.copy_ollama_model("qwen3:8b", src, dst))
            self.assertEqual(sorted(os.listdir(os.path.join(dst, "blobs"))), ["sha256-aaa", "sha256-bbb", "sha256-ccc"])
            self.assertTrue(os.path.exists(bundle.manifest_path(dst, "qwen3:8b")))
            self.assertFalse(bundle.copy_ollama_model("qwen3:14b", src, dst))
            self.assertTrue(bundle.manifest_path(src, "user/model").endswith(os.path.join("user", "model", "latest")))
        finally:
            shutil.rmtree(tmp)


class Privacy(unittest.TestCase):
    def test_private_ollama_models_stay_home(self):
        public = [m for _, m in TIERS.LOCAL_MODELS + TIERS.VISION_MODELS] if TIERS else ["qwen3:8b", "gemma3:4b"]
        listed = ["qwen3:8b", "orion-local:latest", "jarvis-local", "orion-local", "gemma3:4b", "someones/private:7b", "llama3.1:8b"]
        self.assertEqual(bundle.shareable_models(listed, public), ["qwen3:8b", "gemma3:4b"])

    def test_personal_data_is_git_ignored(self):
        """The USB bundle carries the code as a git bundle, so ignored files can never be in it."""
        for path in ["hugginggpt/server/data/profile.json", "hugginggpt/server/data/distill/x.jsonl",
                     "hugginggpt/server/data/finetune/gguf/model.gguf", "hugginggpt/server/data/apps/google_token.json",
                     "hugginggpt/server/data/comms/telegram.json", "hugginggpt/server/data/memory.jsonl", "hugginggpt/server/configs/config.user.yaml",
                     "hugginggpt/remote/config.yaml", "hugginggpt/server/logs/install.log"]:
            r = subprocess.run(["git", "-C", ROOT, "check-ignore", "-q", path])
            self.assertEqual(r.returncode, 0, path)
        r = subprocess.run(["git", "-C", ROOT, "check-ignore", "-q", "hugginggpt/server/data/p0_models.jsonl"])
        self.assertEqual(r.returncode, 1)  # shipped model list stays in the repo


class DryRun(unittest.TestCase):
    """The whole install, update and check, with every Windows command only printed."""

    def run_cli(self, *args, fixture="tomas"):
        fake = os.path.join(tempfile.mkdtemp(), "hw.json")
        json.dump(hw(fixture), open(fake, "w"))
        from orion_setup import main as m
        out = io.StringIO()
        with mock.patch("sys.stdout", out), mock.patch.dict(os.environ, {"ORION_UV": "uv"}):
            code = m.main(["--dry-run", "--fake-hw", fake, "--root", ROOT, *args])
        return code, out.getvalue()

    def test_install_everything(self):
        code, out = self.run_cli("install", "--yes", "--lang", "cs", "--claude", "pro", "--chatgpt", "go", "--iphone", "--no-start")
        self.assertEqual(code, 0, out)
        self.assertIn("Plán instalace", out)
        self.assertIn("Kdo řídí: Claude i ChatGPT", out)
        self.assertIn("Učení lokálního modelu", out)  # on by default with an 8 GB NVIDIA card and a subscription
        for step in ["Programy", "Prostředí Python", "Ollama a lokální model", "Expertní modely", "Zástupci", "iPhonu", "Kontrola"]:
            self.assertIn(step, out)

    def test_install_no_subscription_english(self):
        code, out = self.run_cli("install", "--yes", "--lang", "en", "--claude", "none", "--chatgpt", "none", "--no-start",
                                 fixture="laptop")
        self.assertEqual(code, 0, out)
        self.assertIn("local model only", out)
        self.assertIn("Local model learning: off", out)  # no NVIDIA GPU and nobody to learn from
        self.assertNotIn("] Local model learning", out)
        self.assertNotIn("Claude Code", out.split("Install plan")[1].split("[2/")[0].replace("Claude Code / Codex / Tailscale as chosen", ""))

    def test_commands_recorded(self):
        from orion_setup import main as m
        fake = os.path.join(tempfile.mkdtemp(), "hw.json")
        json.dump(hw("tomas"), open(fake, "w"))
        args = m.parse_args(["install", "--dry-run", "--yes", "--fake-hw", fake, "--root", ROOT, "--claude", "max5",
                             "--chatgpt", "none", "--no-start"])
        log = __import__("logging").getLogger("dry")
        ctx = m.Context(ROOT, args, log)
        with mock.patch.dict(os.environ, {"ORION_UV": "uv"}):
            p = plan.build(hw("tomas"), {"claude": "max5", "chatgpt": "none"}, TIERS)
            m.step_tools(ctx, p)
            m.step_python(ctx, p, hw("tomas"))
            m.step_ollama(ctx, p)
            m.step_models(ctx, p)
            m.step_shortcuts(ctx, p)
        joined = "\n".join(ctx.sys.commands)
        self.assertIn("winget install --id Ollama.Ollama", joined)
        self.assertIn("irm https://claude.ai/install.ps1 | iex", joined)
        self.assertNotIn("codex", joined.lower())
        self.assertIn("torch==2.0.1", joined)
        self.assertIn("download.pytorch.org/whl/cu118", joined)
        self.assertIn("ollama pull qwen3:8b", joined)
        self.assertIn("setenv OLLAMA_CONTEXT_LENGTH=8192", joined)
        self.assertIn("--tier full --fast C:\\ORION\\models --slow D:\\ORION\\models", joined)
        self.assertIn("start-orion.ps1", joined)
        # autostart as administrator by default: the Task Scheduler task, not the Startup folder
        self.assertIn("admin-autostart-orion.ps1 -TaskName", joined)
        self.assertNotIn("-Remove", joined)
        self.assertNotIn("autostart.lnk", joined.replace(" ", ""))
        self.assertNotIn("unsloth", joined)  # learning is opt-in
        m.step_finetune(ctx, dict(p, finetune=True))
        joined = "\n".join(ctx.sys.commands)
        self.assertIn("unsloth", joined)
        self.assertIn('/TN "Jarvis LoRA" /SC WEEKLY /D SUN', joined)
        self.assertIn("lora_scheduled.py", joined)

    def test_admin_autostart_opt_out(self):
        self.assertTrue(plan.build(hw("tomas"), {"claude": "pro"}, TIERS)["admin"])
        self.assertFalse(plan.build(hw("tomas"), {"claude": "pro", "admin": False}, TIERS)["admin"])
        self.assertFalse(plan.build(hw("tomas"), {"claude": "pro", "autostart": False}, TIERS)["admin"])
        code, out = self.run_cli("install", "--yes", "--lang", "cs", "--claude", "pro", "--chatgpt", "none", "--no-start", "--no-admin")
        self.assertEqual(code, 0, out)
        self.assertIn("Automatické spuštění: ano, bez práv správce", out)
        code, out = self.run_cli("install", "--yes", "--lang", "cs", "--claude", "pro", "--chatgpt", "none", "--no-start")
        self.assertIn("Automatické spuštění: jako správce", out)

    def test_uninstall_removes_admin_task(self):
        from orion_setup import main as m
        fake = os.path.join(tempfile.mkdtemp(), "hw.json")
        json.dump(hw("tomas"), open(fake, "w"))
        args = m.parse_args(["uninstall", "--dry-run", "--yes", "--fake-hw", fake, "--root", ROOT])
        ctx = m.Context(ROOT, args, __import__("logging").getLogger("dry"))
        ctx.ui.yes_no = lambda *a, **k: True
        m.cmd_uninstall(ctx)
        joined = "\n".join(ctx.sys.commands)
        self.assertIn("admin-autostart-orion.ps1 -TaskName", joined)
        self.assertIn("-Remove", joined)
        self.assertIn('/Delete /F /TN "Jarvis LoRA"', joined)

    def test_learning_task_name_follows_the_hub(self):
        from orion_setup import main as m
        hub = tempfile.mkdtemp()
        open(os.path.join(hub, "lora_schedule.py"), "w").write('TASK = "ORION LoRA"\n')
        self.assertEqual(m.hub_lora_task(hub), "ORION LoRA")
        self.assertEqual(m.hub_lora_task(tempfile.mkdtemp()), m.LORA_TASK)

    def test_plan_command(self):
        code, out = self.run_cli("plan", "--claude", "api", "--chatgpt", "api")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["primary_provider"], "both")


class Scripts(unittest.TestCase):
    def test_bootstrap_is_ascii(self):
        """`irm | iex` and Windows PowerShell 5.1 read an ASCII script without surprises."""
        for name in ["install.ps1", "scripts/start-orion.ps1", "scripts/stop-orion.ps1", "scripts/update-orion.ps1",
                     "scripts/admin-autostart-orion.ps1"]:
            data = open(os.path.join(INSTALLER, name), "rb").read()
            self.assertTrue(all(b < 128 for b in data), name)

    def test_nsis_script_lists_files(self):
        nsi = open(os.path.join(INSTALLER, "ORIONSetup.nsi"), encoding="utf-8").read()
        self.assertIn("install.ps1", nsi)
        self.assertIn("-Bundle", nsi)


if __name__ == "__main__":
    unittest.main()
