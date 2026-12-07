"""Claude through Claude Code, signed in with a Claude Pro or Max subscription.

Runs `claude -p` (Claude Code in non-interactive mode) on this PC, so requests count
against the subscription's usage limits instead of being billed to an API key.

This is for personal use on your own computer: Anthropic does not allow offering
claude.ai login or subscription limits in a product for other people. Anyone else who runs
JARVIS should use an API key (`anthropic.backend: api`).

Setup: install Claude Code and run `claude` once to sign in with the Pro account.
"""
import base64
import json
import os
import re
import shutil
import subprocess
import tempfile
import time

import requests

USAGE_LIMIT = re.compile(r"usage limit|rate limit|limit reached|out of extra usage", re.IGNORECASE)
RESET_EPOCH = re.compile(r"\|(\d{10})")

SYSTEM_SUFFIX = (
    "\n\nThe conversation so far is given as a transcript in the user's message. Write only the "
    "next reply of the assistant to the last User turn, with no preamble and no role label."
)


class ClaudeCodeError(Exception):
    def __init__(self, message, unavailable=False, retry_at=None):
        super().__init__(message)
        self.unavailable = unavailable
        self.retry_at = retry_at


def find_claude():
    path = shutil.which("claude")
    if not path:
        raise ClaudeCodeError("Claude Code (`claude`) is not installed or not on PATH.", unavailable=True)
    return path


def _save_image(block, folder):
    source = block["source"]
    if source["type"] == "url":
        response = requests.get(source["url"], timeout=30)
        response.raise_for_status()
        data = response.content
        ext = os.path.splitext(source["url"].split("?")[0])[1] or ".png"
    else:
        data = base64.b64decode(source["data"])
        ext = "." + source["media_type"].split("/")[-1].replace("jpeg", "jpg")
    path = os.path.join(folder, f"image_{len(os.listdir(folder))}{ext}")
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
            path = _save_image(block, folder)
            images.append(path)
            parts.append(f"[Image: read the file {os.path.basename(path)} in the current folder]")
    return "\n".join(parts)


def complete(system, messages, settings, timeout=300):
    """Send one request through `claude -p`. Returns (reply text, API-equivalent cost in USD)."""
    claude = find_claude()
    with tempfile.TemporaryDirectory(prefix="jarvis-claude-") as folder:
        images = []
        if len(messages) == 1:
            prompt = _render(messages[0]["content"], folder, images)
            system_prompt = system or ""
        else:
            turns = [f"{'User' if m['role'] == 'user' else 'Assistant'}: {_render(m['content'], folder, images)}" for m in messages]
            prompt = "\n\n".join(turns)
            system_prompt = (system or "") + SYSTEM_SUFFIX
        command = [
            claude, "-p",
            "--output-format", "json",
            "--no-session-persistence",
            "--disable-slash-commands",
            "--strict-mcp-config",
            # Only the Read tool, and only when there is an image to look at.
            "--tools", "Read" if images else "",
            "--max-turns", "3" if images else "1",
            "--permission-prompts", "none",
        ]
        if images:
            command += ["--allowedTools", "Read"]
        if system_prompt:
            command += ["--system-prompt", system_prompt]
        if settings.get("model"):
            command += ["--model", settings["model"]]
        if settings.get("effort"):
            command += ["--effort", settings["effort"]]
        try:
            # The prompt goes in on stdin: no length limit of the command line, no quoting issues.
            run = subprocess.run(command, input=prompt, capture_output=True, text=True, encoding="utf-8",
                                 cwd=folder, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise ClaudeCodeError(f"Claude Code did not answer within {timeout} s.")
        output = run.stdout.strip()
        try:
            result = json.loads(output.splitlines()[-1]) if output else {}
        except ValueError:
            result = {"is_error": True, "result": output}
        text = str(result.get("result") or run.stderr.strip() or "no output")
        if result.get("is_error") or run.returncode != 0:
            if USAGE_LIMIT.search(text):
                reset = RESET_EPOCH.search(text)
                raise ClaudeCodeError(f"Claude Pro usage limit reached: {text}", unavailable=True,
                                      retry_at=int(reset.group(1)) if reset else None)
            unavailable = "login" in text.lower() or "auth" in text.lower()
            raise ClaudeCodeError(f"Claude Code failed: {text}", unavailable=unavailable)
        return text.strip(), float(result.get("total_cost_usd") or 0.0)


def seconds_until(retry_at, default):
    if retry_at:
        return max(retry_at - time.time(), 60)
    return default
