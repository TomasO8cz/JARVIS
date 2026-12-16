"""Safety rules for controlling the PC. Every step gets a risk from this code, never from an
LLM, and the risk decides whether the step runs, waits for Tomáš's confirmation, or is refused.

Risk levels:
  READ      looks only (list files, volume, screenshot)              -> runs
  LOW       changes something that JARVIS can undo                   -> runs without asking (asks only
            (move, rename, volume, clipboard, create folder)            if Claude did not check the plan)
  HIGH      irreversible or risky (delete, close an app, shutdown,   -> always asks first
            install, run a command, send/pay/buy in an app)
  FORBIDDEN could break Windows or JARVIS itself                     -> never runs
"""
import fnmatch
import os
import re
import sys
import unicodedata

from apps.common import tr

READ, LOW, HIGH, FORBIDDEN = 0, 1, 2, 3
RISK_NAMES = {READ: "read", LOW: "low", HIGH: "high", FORBIDDEN: "forbidden"}
LEVELS = ("read_only", "careful", "standard", "full")

ALLOW, CONFIRM, DENY = "allow", "confirm", "deny"


def fold(text):
    """Lower case without diacritics: 'Odeslat zprávu' -> 'odeslat zpravu'."""
    text = unicodedata.normalize("NFKD", str(text or "")).casefold()
    return "".join(c for c in text if not unicodedata.combining(c)).strip()


def norm(path):
    """Absolute, resolved, case-normalised path (case-insensitive on Windows)."""
    path = os.path.expandvars(os.path.expanduser(str(path or "").strip().strip('"')))
    return os.path.normcase(os.path.realpath(os.path.abspath(path)))


def is_within(path, root):
    path, root = norm(path), norm(root)
    if path == root:
        return True
    return path.startswith(root.rstrip(os.sep) + os.sep)


def default_protected():
    """Folders JARVIS must never change: Windows itself, installed programs."""
    if sys.platform != "win32":
        return ["/bin", "/boot", "/etc", "/lib", "/sbin", "/usr", "/var/lib", "/proc", "/sys"]
    windir = os.environ.get("SystemRoot", r"C:\Windows")
    drive = os.environ.get("SystemDrive", "C:")
    return [windir, os.environ.get("ProgramFiles", drive + r"\Program Files"),
            os.environ.get("ProgramFiles(x86)", drive + r"\Program Files (x86)"),
            os.environ.get("ProgramData", drive + r"\ProgramData"),
            drive + r"\$Recycle.Bin", drive + r"\System Volume Information", drive + r"\Recovery"]


DEFAULT_PRIVATE = [  # reading needs a confirmation (passwords, keys, sign-in tokens)
    "~/.ssh", "~/.gnupg", "~/AppData/Local/Google/Chrome/User Data", "~/AppData/Local/Microsoft/Edge/User Data",
    "~/AppData/Roaming/Mozilla/Firefox/Profiles", "~/AppData/Roaming/Microsoft/Credentials",
    "~/AppData/Local/Microsoft/Credentials", "~/AppData/Roaming/Microsoft/Protect",
]
PRIVATE_NAMES = ["*.kdbx", "*.pem", "*.key", "*.pfx", "*.p12", "id_rsa*", "id_ed25519*", ".env", "*credentials*",
                 "*password*", "*hesl*", "token*.json", "*secret*"]

# --- Shell commands -------------------------------------------------------------------
# Never run, even after a confirmation: they can wipe disks, break booting, disable
# protection, add users or download and run code in one go.
FORBIDDEN_COMMANDS = [
    r"\bformat(-volume)?\b\s+([a-z]:|-driveletter)", r"\bdiskpart\b",
    r"\bvssadmin\b.*\bdelete\b", r"\bwbadmin\b.*\bdelete\b", r"\bcipher\b.*\s/w", r"\bsdelete\b",
    r"\b(clear|initialize)-disk\b", r"\bremove-partition\b", r"\bformat-volume\b", r"\bmimikatz\b",
    r"-e(nc|ncodedcommand)?\s+[a-z0-9+/=]{16,}",
    r"(iwr|irm|invoke-webrequest|invoke-restmethod|curl|wget|downloadstring|downloadfile)\b.*\|\s*(iex|invoke-expression)\b",
    r"\b(iex|invoke-expression)\b.*\b(iwr|irm|invoke-webrequest|invoke-restmethod|downloadstring|net\.webclient)\b",
    r"\brm\s+-rf\s+/(\s|$)", r"\b(del|erase|rd|rmdir)\b[^|&;]*\s[a-z]:\\\*?\s*($|/)",
    r"\bremove-item\b[^|;]*\s['\"]?[a-z]:\\?\*?['\"]?\s*(-|$)",
    r"\bwevtutil\b\s+cl\b", r"\bclear-eventlog\b",  # would wipe the trail of what happened
]
# Deep system changes: forbidden with normal access; with `system_access: full` they are allowed
# after a confirmation (and a restore point is made first).
ADMIN_COMMANDS = [
    r"\bbcdedit\b", r"\bbootrec\b", r"\breg(\.exe)?\s+delete\s+(hklm|hkey_local_machine)",
    r"\bremove-item\b.*\b(hklm|hkey_local_machine):", r"\bset-mppreference\b.*-disable", r"\badd-mppreference\b.*-exclusion",
    r"\bnet\s+user\b", r"\bnet\s+localgroup\b", r"\b(new|remove|set)-localuser\b", r"\badd-localgroupmember\b",
    r"\btakeown\b", r"\bicacls\b", r"\bset-executionpolicy\b\s+(unrestricted|bypass)", r"\bstop-computer\b|\brestart-computer\b",
    r"\bsetx?\b\s+path\b", r"\bschtasks\b.*\s/create\b.*\s/ru\s+system", r"\bsc(\.exe)?\s+(delete|config)\b",
    r"\bpnputil\b.*/(delete|add|install)", r"\bdism\b.*/(online|image).*/(disable|enable|remove|add)",
]
_FORBIDDEN_RE = [re.compile(p, re.IGNORECASE) for p in FORBIDDEN_COMMANDS]
_ADMIN_RE = [re.compile(p, re.IGNORECASE) for p in ADMIN_COMMANDS]

# Commands that only look at things run without a confirmation (unless they touch a private path).
READ_COMMANDS = {
    "dir", "ls", "gci", "type", "cat", "echo", "write-output", "ipconfig", "ping", "tracert", "pathping", "nslookup",
    "whoami", "hostname", "systeminfo", "tasklist", "nvidia-smi", "where", "where.exe", "ver", "driverquery",
    "netstat", "getmac", "arp", "route print", "select-object", "select", "where-object", "?", "sort-object", "sort",
    "format-table", "ft", "format-list", "fl", "measure-object", "measure", "out-string", "test-path",
    "test-connection", "test-netconnection", "resolve-dnsname", "findstr", "find", "select-string", "sls", "wmic",
    "group-object", "convertto-json", "winget list", "winget search", "winget show", "pwd", "date", "time /t",
}
READ_PREFIXES = ("get-",)
SEPARATORS = re.compile(r"\|\||&&|[|;&\n]")
UNSAFE_SYNTAX = re.compile(r">|`|\$\(|@\(|\{|\binvoke-|\bstart-process\b|\b-command\b|\.\s*['\"]?[a-z]:|::")


def classify_command(command, private_patterns=(), full_access=False):
    """Risk of a shell (PowerShell/cmd) command."""
    text = str(command or "").strip()
    if not text:
        return FORBIDDEN, tr("prázdný příkaz", "empty command")
    low = text.lower()
    for pattern in _FORBIDDEN_RE:
        if pattern.search(low):
            return FORBIDDEN, tr("zakázaný příkaz (mohl by poškodit Windows, disky nebo zabezpečení)", "a forbidden command (could damage Windows, disks or security)")
    for pattern in _ADMIN_RE:
        if pattern.search(low):
            if not full_access:
                return FORBIDDEN, tr("hluboká změna systému – povolí ji jen plný přístup (system_access: full)",
                                     "a deep system change – allowed only with full access (system_access: full)")
            return HIGH, tr("hluboká změna systému (předtím udělám bod obnovení)", "a deep system change (a restore point is made first)")
    folded = fold(text).replace("\\", "/")
    for p in private_patterns:
        marker = fold(p).replace("\\", "/").replace("~/", "").strip("*/")
        if marker and marker in folded:
            return HIGH, tr("sahá na soukromé soubory (hesla, klíče)", "touches private files (passwords, keys)")
    if UNSAFE_SYNTAX.search(low):
        return HIGH, tr("příkaz zapisuje nebo spouští další kód", "the command writes or runs other code")
    for segment in SEPARATORS.split(low):
        words = segment.strip().split()
        if not words:
            continue
        first, two = words[0], " ".join(words[:2])
        if first == "netsh" and "show" in words[1:4]:
            continue
        if first == "wmic" and ("call" in words or "delete" in words or "set" in words or "create" in words):
            return HIGH, tr("příkaz může měnit systém", "the command can change the system")
        if first in READ_COMMANDS or two in READ_COMMANDS or (first.startswith(READ_PREFIXES) and first not in ("get-credential",)):
            continue
        return HIGH, tr(f"příkaz „{first}“ může něco změnit", f"'{first}' can change something")
    return READ, ""


# --- Buttons and text in apps --------------------------------------------------------------
SENSITIVE_WORDS = [
    "odeslat", "poslat", "posli", "send", "smazat", "odstranit", "vymazat", "delete", "remove", "vysypat", "empty trash",
    "zaplatit", "zaplat", "platba", "platit", "pay", "payment", "koupit", "kup", "buy", "purchase", "objednat",
    "objednavka", "order", "checkout", "pokladna", "do kosiku", "add to cart", "nainstalovat", "instalovat",
    "install", "odinstalovat", "uninstall", "prevest", "prevod", "transfer", "potvrdit", "confirm", "submit",
    "format", "obnovit tovarni", "factory reset", "publikovat", "zverejnit", "publish", "sdilet", "share",
    "prijmout", "accept", "souhlasim", "i agree", "podepsat", "sign", "predplatit", "subscribe", "darovat", "donate",
    "vypnout", "shut down", "restartovat", "restart", "odhlasit", "sign out", "log out", "zablokovat", "block",
    "nahrat", "upload", "cvv",
]
_SENSITIVE_RE = re.compile(r"(?<![a-z0-9])(" + "|".join(re.escape(w) for w in SENSITIVE_WORDS) + r")(?![a-z0-9])")
MESSAGING_APPS = ["outlook", "gmail", "mail", "posta", "whatsapp", "messenger", "teams", "discord", "telegram",
                  "signal", "slack", "skype", "instagram", "facebook", "x.com", "twitter", "linkedin", "bank",
                  "banka", "paypal", "revolut", "george", "airbank", "fio", "csob", "kb ", "moneta", "steam", "store", "obchod"]


def sensitive_words(*texts):
    found = []
    for t in texts:
        found += _SENSITIVE_RE.findall(fold(t))
    return sorted(set(found))


# --- Processes ------------------------------------------------------------------------------
PROTECTED_PROCESSES = {
    "system", "system idle process", "registry", "smss.exe", "csrss.exe", "wininit.exe", "winlogon.exe", "services.exe",
    "lsass.exe", "lsaiso.exe", "svchost.exe", "fontdrvhost.exe", "dwm.exe", "msmpeng.exe", "securityhealthservice.exe",
    "memory compression", "secure system", "spoolsv.exe", "audiodg.exe", "conhost.exe", "sihost.exe", "ctfmon.exe",
    "nvcontainer.exe", "nvdisplay.container.exe", "systemd", "init", "launchd", "kernel_task",
}


class Policy:
    def __init__(self, settings, jarvis_dir):
        settings = settings or {}
        self.level = settings.get("permission_level", "standard")
        if self.level not in LEVELS:
            raise ValueError(f"pc_control.permission_level must be one of {LEVELS}")
        files = settings.get("files") or {}
        home = os.path.expanduser("~")
        self.allowed = [norm(p) for p in (files.get("allowed_folders") or [home])]
        self.protected = [norm(p) for p in default_protected() + list(files.get("protected_folders") or [])]
        # JARVIS' own folder (configs, log of actions, sign-in tokens): never changed by itself.
        self.jarvis_dir = norm(jarvis_dir)
        self.private = [norm(p) for p in DEFAULT_PRIVATE + list(files.get("private_folders") or [])]
        self.private.append(norm(os.path.join(jarvis_dir, "data")))
        self.private_names = PRIVATE_NAMES + list(files.get("private_names") or [])
        # The same lists as text, to spot them inside shell commands.
        self.private_markers = DEFAULT_PRIVATE + list(files.get("private_folders") or []) + self.private_names + ["data/apps", "data\\apps"]
        # Tomáš's rule: what can be undone, JARVIS decides on its own; it asks only before steps
        # that cannot be undone. So these two extra questions are off unless switched on.
        self.ask_outside = bool(files.get("ask_outside_allowed_folders", False))
        self.bulk_limit = int(files.get("bulk_confirm_count", 0))  # 0 = never ask because of the count
        self.always_confirm = set(settings.get("always_confirm") or [])
        # full = complete access to the system (Windows folders, HKLM registry, services, drivers): deep
        # changes still ask first and get a restore point; standard = those stay forbidden.
        self.full_access = str(settings.get("system_access", "standard")).lower() == "full"
        self.never_confirm = set(settings.get("never_confirm") or [])  # LOW actions only; HIGH always asks

    # Paths ------------------------------------------------------------------
    def is_protected(self, path):
        p = norm(path)
        if is_within(p, self.jarvis_dir):
            return True
        if os.path.dirname(p) == p:  # a drive root such as C:\
            return True
        return any(is_within(p, root) for root in self.protected)

    def is_system(self, path):
        """In a Windows or program folder (not JARVIS' own, which is never changed by itself)."""
        p = norm(path)
        return not is_within(p, self.jarvis_dir) and (os.path.dirname(p) == p or any(is_within(p, r) for r in self.protected))

    def is_private(self, path):
        p = norm(path)
        if any(is_within(p, root) for root in self.private):
            return True
        name = os.path.basename(p)
        return any(fnmatch.fnmatch(name, pat.lower() if sys.platform == "win32" else pat) or fnmatch.fnmatch(name.lower(), pat.lower())
                   for pat in self.private_names)

    def is_allowed(self, path):
        return any(is_within(path, root) for root in self.allowed)

    def read_risk(self, path):
        return (HIGH, tr("soukromý soubor (hesla, klíče, přihlášení)", "private file (passwords, keys, sign-in data)")) if self.is_private(path) else (READ, "")

    def change_risk(self, path):
        if self.full_access and self.is_system(path) and os.path.dirname(norm(path)) != norm(path):
            return HIGH, tr(f"{path} je systémová složka (předtím udělám bod obnovení)", f"{path} is a system folder (a restore point is made first)")
        if self.is_protected(path):
            return FORBIDDEN, tr(f"{path} je složka Windows, programů nebo moje vlastní", f"{path} is a Windows, program or assistant folder")
        if self.is_private(path):
            return HIGH, tr("soukromý soubor (hesla, klíče, přihlášení)", "private file (passwords, keys, sign-in data)")
        if self.ask_outside and not self.is_allowed(path) and self.level != "full":
            return HIGH, tr("mimo tvoje složky", "outside your folders")
        return LOW, ""

    # Decision ---------------------------------------------------------------
    def decide(self, action, risk, verified):
        """allow / confirm / deny for one step. `verified` = Claude wrote or checked the plan."""
        if risk >= FORBIDDEN:
            return DENY
        if risk == READ:
            return ALLOW
        if self.level == "read_only":
            return DENY
        if risk >= HIGH or action in self.always_confirm:
            return CONFIRM
        if not verified:  # the local model or ChatGPT proposed it and Claude could not check it
            return CONFIRM
        if self.level == "careful" and action not in self.never_confirm:
            return CONFIRM
        return ALLOW
