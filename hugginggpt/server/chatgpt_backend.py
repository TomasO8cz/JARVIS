"""ChatGPT through the OpenAI Codex CLI, signed in with a ChatGPT plan.

Runs `codex exec` (Codex in non-interactive mode) on this PC with the account you signed
in with `codex login`, so requests count against the ChatGPT plan's Codex limits instead
of an API key. Read-only sandbox, nothing saved to disk.

Whether a plan can use Codex this way is OpenAI's decision and has changed during 2026
(some sources list ChatGPT Go with Codex CLI access, others without). If the plan cannot,
`codex exec` fails, JARVIS sets ChatGPT aside for a while and uses the other backends.

Setup: install the Codex CLI, run `codex login` and sign in with the ChatGPT account.
"""
import os
import re
import shutil
import subprocess
import tempfile
import base64

import requests

USAGE_LIMIT = re.compile(r"usage limit|rate limit|limit reached|try again (in|at)|upgrade", re.IGNORECASE)
NOT_ALLOWED = re.compile(r"not (available|included|supported)|login|log in|sign in|unauthori[sz]ed|forbidden|plan", re.IGNORECASE)

SYSTEM_PREFIX = "Follow these instructions:\n{system}\n\n"
TRANSCRIPT_SUFFIX = (
    "\n\nThe text above is a conversation transcript. Write only the next reply of the "
    "Assistant to the last User turn, with no preamble and no role label. Do not run commands or edit files."
)


class ChatGPTError(Exception):
    def __init__(self, message, unavailable=False):
        super().__init__(message)
        self.unavailable = unavailable


def _save_image(block, folder, index):
    source = block["source"]
    if source["type"] == "url":
        response = requests.get(source["url"], timeout=30)
        response.raise_for_status()
        data, ext = response.content, os.path.splitext(source["url"].split("?")[0])[1] or ".png"
    else:
        data, ext = base64.b64decode(source["data"]), "." + source["media_type"].split("/")[-1].replace("jpeg", "jpg")
    path = os.path.join(folder, f"image_{index}{ext}")
    with open(path, "wb") as f:
        f.write(data)
    return path


def _render(content, folder, images):
    if isinstance(content, str):
        return content
    parts = []
    for block in content:
        if block.get("type") == "text":
            parts.append(block["text"])
        elif block.get("type") == "image":
            images.append(_save_image(block, folder, len(images)))
            parts.append(f"[Image {len(images)} is attached]")
    return "\n".join(parts)


def complete(system, messages, settings, timeout=None):
    """Send one request through `codex exec`. Returns the reply text."""
    timeout = timeout or settings.get("timeout", 180)
    codex = shutil.which("codex")
    if not codex:
        raise ChatGPTError("The Codex CLI (`codex`) is not installed or not on PATH.", unavailable=True)
    with tempfile.TemporaryDirectory(prefix="jarvis-chatgpt-") as folder:
        images = []
        if len(messages) == 1:
            prompt = _render(messages[0]["content"], folder, images)
        else:
            prompt = "\n\n".join(f"{'User' if m['role'] == 'user' else 'Assistant'}: {_render(m['content'], folder, images)}" for m in messages) + TRANSCRIPT_SUFFIX
        if system:
            prompt = SYSTEM_PREFIX.format(system=system) + prompt
        output_file = os.path.join(folder, "reply.txt")
        command = [codex, "exec", "--skip-git-repo-check", "--sandbox", "read-only", "--ephemeral",
                   "--output-last-message", output_file]
        if settings.get("model"):
            command += ["--model", settings["model"]]
        for image in images:
            command.append(f"--image={image}")  # = form: --image takes several values and would swallow "-"
        command.append("-")  # prompt from stdin
        try:
            run = subprocess.run(command, input=prompt, capture_output=True, text=True, encoding="utf-8",
                                 cwd=folder, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise ChatGPTError(f"Codex did not answer within {timeout} s.")
        reply = ""
        if os.path.exists(output_file):
            with open(output_file, "r", encoding="utf-8") as f:
                reply = f.read().strip()
        if run.returncode != 0 or not reply:
            detail = (run.stderr or run.stdout or "no output").strip()[-500:]
            if USAGE_LIMIT.search(detail):
                raise ChatGPTError(f"ChatGPT usage limit reached: {detail}", unavailable=True)
            raise ChatGPTError(f"Codex failed: {detail}", unavailable=bool(NOT_ALLOWED.search(detail)))
        return reply
