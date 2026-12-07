"""Console questions and output. With --yes every question takes its default (unattended install)."""
import getpass
import logging
import os
import sys

from .i18n import t


class UI:
    def __init__(self, assume_yes=False, log=None):
        self.assume_yes = assume_yes
        self.log = log or logging.getLogger("jarvis_setup")

    def title(self, text):
        line = "=" * max(30, len(text) + 4)
        self.log.info(f"\n{line}\n  {text}\n{line}")

    def step(self, number, total, text):
        self.log.info(f"\n[{number}/{total}] {text}")

    def info(self, text):
        self.log.info(text)

    def ok(self, text):
        self.log.info(f"  OK  {text}")

    def warn(self, text):
        self.log.warning(f"  !   {text}")

    def _input(self, prompt):
        try:
            return input(prompt)
        except EOFError:
            return ""

    def ask(self, question, options, default):
        """options: list of (value, label). Returns a value. Enter = default."""
        if self.assume_yes:
            return default
        self.log.info(f"\n{question}")
        for i, (value, label) in enumerate(options, 1):
            mark = t("  (výchozí)", "  (default)") if value == default else ""
            self.log.info(f"  {i}) {label}{mark}")
        while True:
            answer = self._input(t("Volba [Enter = výchozí]: ", "Choice [Enter = default]: ")).strip()
            if not answer:
                return default
            if answer.isdigit() and 1 <= int(answer) <= len(options):
                return options[int(answer) - 1][0]
            for value, _ in options:
                if answer.lower() == str(value).lower():
                    return value
            self.log.info(t("Zadej číslo z nabídky.", "Type a number from the list."))

    def yes_no(self, question, default=True):
        if self.assume_yes:
            return default
        hint = t(" [A/n] ", " [Y/n] ") if default else t(" [a/N] ", " [y/N] ")
        while True:
            answer = self._input(question + hint).strip().lower()
            if not answer:
                return default
            if answer in ("a", "ano", "y", "yes"):
                return True
            if answer in ("n", "ne", "no"):
                return False

    def text(self, question, default=""):
        if self.assume_yes:
            return default
        answer = self._input(f"{question} [{default}]: ").strip()
        return answer or default

    def secret(self, question):
        if self.assume_yes:
            return ""
        try:
            return getpass.getpass(question + ": ").strip()
        except (EOFError, KeyboardInterrupt):
            return ""

    def pause(self, text=None):
        if not self.assume_yes:
            self._input((text or t("Pokračuj klávesou Enter...", "Press Enter to continue...")) + " ")


def setup_logging(log_file, verbose=False):
    logger = logging.getLogger("jarvis_setup")
    logger.setLevel(logging.DEBUG)
    logger.handlers.clear()
    console = logging.StreamHandler(sys.stdout)
    console.setLevel(logging.DEBUG if verbose else logging.INFO)
    console.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(console)
    if log_file:
        os.makedirs(os.path.dirname(log_file), exist_ok=True)
        f = logging.FileHandler(log_file, encoding="utf-8")
        f.setLevel(logging.DEBUG)
        f.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logger.addHandler(f)
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    return logger
