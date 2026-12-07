"""Every ORION (Jarvis) setting the Hub shows: where it lives, its type, limits and Czech/English texts.

The UI is drawn from this list (GET /api/schema), and every value the UI sends back is
checked here before anything is written (validate()). Keys follow config.pc.yaml of the
PR stack: core (subscriptions, primary_provider, local models, budget), iPhone remote,
apps, modes, iCloud and PC control. A key that is missing in the user's config is shown
with its default and only written once it is changed.

Field types: text, secret, int, float, bool, select, multiselect, list (of strings),
paths (list of folders), dict (name -> value), time (HH:MM), date (YYYY-MM-DD),
schedule (school timetable), nightly (night schedule), notify (notification routing per mode),
stages (auto or which backend does each stage).
"""
import datetime as dt
import re

AUTO = "auto"

# Files the Hub edits: main = server/configs/config.user.yaml, remote = remote/config.yaml
MAIN, REMOTE = "main", "remote"


def F(key, type, cs, en, help_cs="", help_en="", **kw):
    f = {"key": key, "type": type, "label": {"cs": cs, "en": en}, "help": {"cs": help_cs, "en": help_en}}
    f.update(kw)
    f.setdefault("file", MAIN)
    if "options" in f:
        f["options"] = [o if isinstance(o, dict) else {"value": o[0], "cs": o[1], "en": o[2] if len(o) > 2 else o[1]}
                        for o in f["options"]]
    return f


def G(id, cs, en, fields, help_cs="", help_en=""):
    return {"id": id, "title": {"cs": cs, "en": en}, "help": {"cs": help_cs, "en": help_en}, "fields": fields}


def S(id, icon, cs, en, groups, special=None):
    return {"id": id, "icon": icon, "title": {"cs": cs, "en": en}, "groups": groups, "special": special}


STAGES = [("parse_task", "Plánování úkolů", "Task planning"), ("choose_model", "Výběr modelu", "Model choice"),
          ("response_results", "Psaní odpovědi", "Writing the answer"), ("chitchat", "Běžná konverzace", "Chit-chat"),
          ("app_command", "Příkazy pro aplikace", "App commands"), ("pc_command", "Ovládání PC", "PC control")]
BACKENDS = [("claude", "Claude"), ("chatgpt", "ChatGPT"), ("local", "Lokální model", "Local model")]
DAYS = [("po", "Po", "Mon"), ("út", "Út", "Tue"), ("st", "St", "Wed"), ("čt", "Čt", "Thu"),
        ("pá", "Pá", "Fri"), ("so", "So", "Sat"), ("ne", "Ne", "Sun")]
NOTIFY_TARGETS = [("pc", "PC"), ("phone", "iPhone"), ("both", "PC + iPhone"),
                  ("later", "Souhrn později", "Summary later"), ("off", "Vypnuto", "Off")]
NOTIFY_CATEGORIES = ["urgent", "calendar", "reminder", "email", "jarvis", "system", "briefing", "default"]
CALL_POLICY = [("allow", "Smí volat", "May call"), ("urgent_only", "Jen naléhavé", "Urgent only"), ("never", "Nikdy (jen píše)", "Never (writes)")]
PHONE_RE = r"^(\+[1-9]\d{6,14})?$"
APP_TASKS = [
    ("music-control", "Hudba (Spotify / klávesy)", "Music (Spotify / media keys)"),
    ("calendar", "Kalendář", "Calendar"),
    ("email-to-calendar", "E-mail → kalendář", "E-mail → calendar"),
    ("email", "E-mail", "E-mail"),
    ("onedrive", "OneDrive"), ("todo", "Microsoft To Do"), ("excel", "Excel"), ("word", "Word"),
    ("powerpoint", "PowerPoint"), ("google-drive", "Google Disk", "Google Drive"),
    ("google-sheets", "Google Tabulky", "Google Sheets"), ("google-docs", "Google Dokumenty", "Google Docs"),
    ("google-slides", "Google Prezentace", "Google Slides"), ("open-app", "Otevírání aplikací", "Opening apps"),
    ("icloud-photos", "iCloud Fotky", "iCloud Photos"), ("icloud-drive", "iCloud Drive"),
    ("contacts", "Kontakty", "Contacts"), ("iphone-notifications", "Notifikace z iPhonu", "iPhone notifications"),
    ("iphone-send", "Zprávy přes iPhone", "Messages via iPhone"), ("phone-call", "Volání", "Phone calls"),
]

SECTIONS = [
    S("dashboard", "◉", "Přehled", "Overview", [], special="dashboard"),

    S("general", "⚙", "Obecné", "General", [
        G("identity", "Asistent", "Assistant", [
            F("assistant_name", "text", "Jméno asistenta", "Assistant's name",
              "Jak se asistent jmenuje v odpovědích, v hlasu i v aplikaci.", "The name in answers, voice and the apps.",
              default="ORION", min_len=1, max_len=40),
            F("language", "select", "Jazyk", "Language", "V tomto jazyce mluví Jarvis i tento Hub.", "Language of Jarvis and of this Hub.",
              options=[("cs", "Čeština"), ("en", "English")], default="cs"),
        ]),
        G("network", "Síť", "Network", [
            F("http_listen.host", "text", "Adresa serveru", "Server address",
              "Nech 127.0.0.1: Jarvis je pak dostupný jen z tohoto PC (iPhone jde přes Tailscale).",
              "Keep 127.0.0.1 so only this PC reaches Jarvis (the iPhone goes through Tailscale).", default="127.0.0.1", host=True),
            F("http_listen.port", "int", "Port serveru", "Server port", default=8004, min=1024, max=65535),
            F("proxy", "text", "Proxy (nepovinné)", "Proxy (optional)", "např. http://10.0.0.1:3128", "e.g. http://10.0.0.1:3128",
              default="", pattern=r"^(https?://\S+)?$"),
        ]),
    ]),

    S("ai", "✦", "AI a předplatné", "AI and subscriptions", [
        G("subs", "Předplatné", "Subscriptions", [
            F("subscriptions.claude", "select", "Claude", "Claude",
              "Co platíš u Anthropicu. Podle toho se nastaví vše, co je na „Automaticky“.",
              "What you pay Anthropic for. Everything set to “Automatic” follows from it.",
              options=[("none", "Nic", "None"), ("free", "Free"), ("pro", "Pro"), ("max5", "Max 5×"), ("max20", "Max 20×"),
                       ("api", "API (platba za tokeny)", "API (pay per token)")], default="pro"),
            F("subscriptions.chatgpt", "select", "ChatGPT", "ChatGPT", "Co platíš u OpenAI.", "What you pay OpenAI for.",
              options=[("none", "Nic", "None"), ("free", "Free"), ("go", "Go"), ("plus", "Plus"), ("pro", "Pro"),
                       ("api", "API")], default="none"),
            F("primary_provider", "select", "Hlavní AI", "Leading AI",
              "Kdo plánuje, odpovídá a kontroluje lokální model.", "Who plans, answers and checks the local model.",
              options=[("claude", "Claude"), ("chatgpt", "ChatGPT"),
                       ("both", "Obě (Claude, pak ChatGPT)", "Both (Claude, then ChatGPT)"),
                       ("local", "Jen lokální (offline)", "Local only (offline)")], auto=True, default=AUTO),
        ]),
        G("claude", "Claude", "Claude", [
            F("anthropic.backend", "select", "Připojení", "Connection",
              "claude_code = předplatné přes Claude Code (claude -p); api = API klíč.",
              "claude_code = your subscription via Claude Code (claude -p); api = API key.",
              options=[("claude_code", "Claude Code (předplatné)", "Claude Code (subscription)"), ("api", "API klíč", "API key")],
              auto=True, default=AUTO),
            F("anthropic.claude_code.model", "select", "Model v Claude Code", "Model in Claude Code",
              "Sonnet a Haiku šetří týdenní limit.", "Sonnet and Haiku stretch the weekly limit.",
              options=[("", "Výchozí podle plánu", "Plan default"), ("opus", "Opus"), ("sonnet", "Sonnet"), ("haiku", "Haiku")],
              default="opus"),
            F("anthropic.claude_code.effort", "select", "Úsilí (Claude Code)", "Effort (Claude Code)",
              options=[("", "Výchozí", "Default"), ("low", "Nízké", "Low"), ("medium", "Střední", "Medium"), ("high", "Vysoké", "High")],
              default=""),
            F("anthropic.api_key", "secret", "API klíč Anthropic", "Anthropic API key",
              "Jen pro připojení „API“. Prázdné = proměnná ANTHROPIC_API_KEY.", "Only for the API connection. Empty = ANTHROPIC_API_KEY.",
              default="", pattern=r"^(sk-ant-\S+)?$"),
            F("anthropic.model", "text", "Model API", "API model", default="claude-opus-5-5", pattern=r"^claude-[a-z0-9.-]+$"),
            F("anthropic.effort", "select", "Úsilí (API)", "Effort (API)",
              options=[("low", "low"), ("medium", "medium"), ("high", "high"), ("xhigh", "xhigh"), ("max", "max")], default="medium"),
        ]),
        G("chatgpt", "ChatGPT", "ChatGPT", [
            F("chatgpt.model", "text", "Model (Codex)", "Model (Codex)", "Prázdné = výchozí pro tvůj plán.", "Empty = your plan's default.",
              default=""),
        ]),
        G("routing", "Rozdělování práce", "Routing", [
            F("routing.mode", "select", "Režim", "Mode", "auto = Claude plánuje, lokální model dělá rutinu.",
              "auto = Claude plans, the local model does the routine.",
              options=[("auto", "Automaticky", "Automatic"), ("claude", "Vše Claude", "All Claude"), ("local", "Vše lokálně", "All local")],
              default="auto"),
            F("routing.style", "select", "Styl práce", "Working style",
              "local_first: hlavní práci dělá lokální model, hlavní AI mu radí a po něm kontroluje a opravuje; "
              "lead_first: těžké kroky dělá rovnou hlavní AI.",
              "local_first: the local model does the main work, the leading AI advises before and reviews after; "
              "lead_first: the leading AI does the hard stages itself.",
              options=[("local_first", "Nejdřív lokální model (šetří limit)", "Local model first (saves the limit)"),
                       ("lead_first", "Nejdřív hlavní AI (kvalitnější)", "Leading AI first (higher quality)")], default="local_first"),
            F("routing.decider", "select", "Kdo rozhoduje (u obou AI)", "Who decides (with both AIs)",
              "Ten rozhoduje, radí lokálnímu modelu, kontroluje a opravuje; druhá AI jen navrhuje nápady.",
              "It decides, guides the local model, reviews and edits; the other AI only suggests ideas.",
              options=[("claude", "Claude"), ("chatgpt", "ChatGPT")], default="claude"),
            F("routing.lead_stages", "multiselect", "Co vždy dělá hlavní AI", "What the leading AI always does",
              "Kroky, které jednají na PC nebo v aplikacích.", "Stages that act on the PC or in apps.",
              options=STAGES[4:], default=["app_command", "pc_command"]),
            F("routing.advise_stages", "multiselect", "Kde hlavní AI předem radí", "Where the leading AI advises first",
              options=STAGES[:4], default=["parse_task", "response_results"]),
            F("routing.stages", "stages", "Kdo dělá který krok (lead_first)", "Who does each stage (lead_first)",
              "Automaticky = podle předplatného.", "Automatic = from the subscriptions.", options=[("claude", "Hlavní AI", "Leading AI"),
              ("local", "Lokální model", "Local model"), ("chatgpt", "ChatGPT")], stages=STAGES, auto=True, default=AUTO),
            F("routing.max_claude_input_tokens", "int", "Max. tokenů pro Clauda", "Max input tokens for Claude",
              "Větší požadavky jdou na lokální model. 0 = bez limitu.", "Larger requests go local. 0 = no limit.",
              default=4000, min=0, max=200000),
            F("routing.fallback_order", "multiselect", "Pořadí záloh", "Fallback order", options=BACKENDS,
              default=["claude", "chatgpt", "local"], ordered=True, min_items=1),
            F("routing.cooldown_seconds", "int", "Pauza po výpadku (s)", "Cooldown after an outage (s)", default=300, min=0, max=86400),
        ]),
        G("budget", "Týdenní limit", "Weekly limit", [
            F("routing.budget.enabled", "bool", "Hlídat týdenní limit Clauda", "Watch Claude's weekly limit", default=True),
            F("routing.budget.weekly_budget_usd", "float", "Týdenní rozpočet (USD, ekvivalent API)", "Weekly budget (USD, API-equivalent)",
              "Automaticky: Pro 25, Max 5× 125, Max 20× 500, API 10.", "Automatic: Pro 25, Max5 125, Max20 500, API 10.",
              auto=True, default=AUTO, min=0, max=100000),
            F("routing.budget.review_share", "float", "Podíl na kontrolu lokálního modelu", "Share for checking the local model",
              default=0.5, min=0, max=1, step=0.05),
            F("routing.budget.safety_margin", "float", "Rezerva", "Safety margin", default=0.1, min=0, max=0.9, step=0.05),
            F("routing.budget.week_start_weekday", "select", "Limit se obnovuje v den", "Limit resets on",
              options=[(i, d[1], d[2]) for i, d in enumerate(DAYS)], default=0),
            F("routing.budget.week_start_hour", "int", "… v hodinu", "… at hour", default=0, min=0, max=23),
        ]),
    ], special="ai"),

    S("models", "▣", "Lokální modely", "Local models", [
        G("llm", "Lokální LLM (Ollama)", "Local LLM (Ollama)", [
            F("local.model", "select", "Model", "Model", "Automaticky = vybrán podle grafiky a RAM.", "Automatic = picked for your GPU and RAM.",
              auto=True, default=AUTO, options=[], free=True, source="ollama"),
            F("local.vision_model", "select", "Model na obrázky", "Vision model", auto=True, default=AUTO,
              options=[("none", "Žádný", "None")], free=True, source="ollama"),
            F("local.endpoint", "text", "Adresa Ollamy", "Ollama address", default="http://localhost:11434", pattern=r"^https?://\S+$"),
            F("local.context_length", "int", "Délka kontextu", "Context length",
              "Musí odpovídat OLLAMA_CONTEXT_LENGTH.", "Must match OLLAMA_CONTEXT_LENGTH.", default=8192, min=2048, max=131072),
            F("local.free_vram_for_experts", "bool", "Uvolnit grafiku pro expertní modely", "Free the GPU for expert models", default=True),
        ]),
        G("experts", "Expertní modely", "Expert models", [
            F("local_deployment", "select", "Rozsah", "Deployment",
              options=[("minimal", "Minimální", "Minimal"), ("standard", "Standardní", "Standard"),
                       ("full", "Vše (načítá se na požádání)", "All (loaded on demand)")], default="full"),
            F("inference_mode", "select", "Kde běží", "Where they run",
              options=[("local", "Lokálně, chybějící online", "Local, missing ones online"), ("huggingface", "Online"),
                       ("hybrid", "Hybridně", "Hybrid")], default="local"),
            F("device", "select", "Zařízení", "Device", options=[("cuda:0", "Grafika (CUDA)", "GPU (CUDA)"), ("cpu", "Procesor", "CPU")],
              default="cuda:0", free=True),
            F("models_dirs", "paths", "Složky s modely", "Model folders",
              "Hledá se v pořadí: dej rychlý SSD první, HDD za něj.", "Searched in order: fast SSD first, then HDD.",
              default=["models"], min_items=1, drives=True),
            F("lazy_loading.enabled", "bool", "Načítat modely až při potřebě", "Load models on demand", default=True),
            F("lazy_loading.max_ram_gb", "float", "Max. RAM pro modely (GB)", "Max RAM for models (GB)", default=6, min=0.5, max=512,
              step=0.5, ram_limit=True),
            F("lazy_loading.idle_unload_minutes", "int", "Uvolnit nepoužívaný model po (min)", "Unload an idle model after (min)",
              "0 = až když je potřeba RAM.", "0 = only when RAM is needed.", default=10, min=0, max=1440),
            F("lazy_loading.min_free_ram_gb", "float", "Držet volnou RAM (GB)", "Keep free RAM (GB)", default=1.5, min=0, max=64, step=0.5),
            F("lazy_loading.preload", "list", "Načíst při startu", "Preload at start", default=[]),
            F("num_candidate_models", "int", "Počet kandidátních modelů", "Candidate models", default=3, min=1, max=10),
        ]),
    ], special="models"),

    S("online", "☁", "Online a placené služby", "Online and paid services", [
        G("online", "Online služby", "Online services", [
            F("online.enabled", "bool", "Co PC nezvládne, udělat online", "Run online what the PC cannot", default=True),
            F("online.allow_paid", "bool", "Povolit placené služby", "Allow paid services",
              "Hugging Face kredit atd. Bez zapnutí se nic neplatí.", "Hugging Face credit etc. Nothing is paid while this is off.",
              default=False, confirm_on={"cs": "Opravdu povolit placené služby? Mohou stát peníze.",
                                         "en": "Really allow paid services? They can cost money."}),
            F("huggingface.token", "secret", "Hugging Face token", "Hugging Face token", default="",
              placeholder_values=["REPLACE_WITH_YOUR_HUGGINGFACE_TOKEN_HERE"]),
            F("online.edge_tts.voice_cs", "text", "Český hlas", "Czech voice", default="cs-CZ-VlastaNeural"),
            F("online.edge_tts.voice_default", "text", "Hlas pro ostatní jazyky", "Voice for other languages",
              default="en-US-EmmaMultilingualNeural"),
        ]),
    ]),

    S("apps", "⌘", "Aplikace a účty", "Apps and accounts", [
        G("apps", "Aplikace", "Apps", [
            F("apps.enabled", "bool", "Propojení s aplikacemi", "App connections", default=True),
            F("apps.tasks", "multiselect", "Zapnuté funkce", "Enabled features", options=APP_TASKS,
              default=[t[0] for t in APP_TASKS[:14]]),
            F("apps.timezone", "text", "Časové pásmo", "Time zone", default="Europe/Prague", pattern=r"^[A-Za-z_]+(/[A-Za-z_+\-0-9]+)*$"),
            F("apps.direct_answers", "bool", "Krátké odpovědi u aplikací (šetří Clauda)", "Short app answers (saves Claude)", default=True),
            F("apps.calendar.providers", "multiselect", "Kalendáře (první = kam se přidává)", "Calendars (first = where new events go)",
              options=[("google", "Google"), ("microsoft", "Outlook"), ("icloud", "iCloud")], default=["google", "microsoft"], ordered=True),
            F("apps.mail.providers", "multiselect", "Pošta", "Mail", options=[("google", "Gmail"), ("microsoft", "Outlook")],
              default=["google", "microsoft"], ordered=True),
            F("apps.launcher.aliases", "dict", "Vlastní zkratky pro otevírání", "Own names for opening",
              "např. hra → C:\\Games\\Hra\\hra.exe", "e.g. game → C:\\Games\\Game\\game.exe", default={}),
        ]),
        G("google", "Google", "Google", [
            F("apps.google.enabled", "bool", "Google (Gmail, Kalendář, Disk…)", "Google (Gmail, Calendar, Drive…)", default=True),
            F("apps.google.client_file", "text", "Soubor OAuth klienta", "OAuth client file", default="data/apps/google_client.json"),
            F("apps.google.calendar_id", "text", "Kalendář", "Calendar", default="primary"),
        ]),
        G("microsoft", "Microsoft 365", "Microsoft 365", [
            F("apps.microsoft.client_id", "text", "Client ID aplikace (Azure)", "Application client ID (Azure)",
              "Prázdné = Microsoft vypnutý.", "Empty = Microsoft off.", default="",
              pattern=r"^([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})?$"),
            F("apps.microsoft.tenant", "select", "Typ účtu", "Account type",
              options=[("common", "Osobní i pracovní", "Personal and work"), ("consumers", "Jen osobní", "Personal only"),
                       ("organizations", "Jen pracovní/školní", "Work/school only")], default="common"),
        ]),
        G("spotify", "Spotify", "Spotify", [
            F("apps.spotify.client_id", "text", "Client ID Spotify", "Spotify client ID",
              "Prázdné = jen mediální klávesy.", "Empty = media keys only.", default="", pattern=r"^([0-9a-f]{32})?$"),
            F("apps.spotify.device_name", "text", "Zařízení", "Device", "Prázdné = aktivní zařízení.", "Empty = the active device.", default=""),
        ]),
        G("icloud", "iCloud", "iCloud", [
            F("apps.icloud.enabled", "bool", "iCloud (kalendář, kontakty, fotky, Drive)", "iCloud (calendar, contacts, photos, Drive)",
              default=False),
            F("apps.icloud.apple_id", "text", "Apple ID", "Apple ID", default="", pattern=r"^([^@\s]+@[^@\s]+\.[^@\s]+)?$"),
            F("apps.icloud.calendar", "text", "Kalendář pro nové události", "Calendar for new events", default=""),
            F("apps.icloud.photos_folder", "text", "Složka iCloud Fotek", "iCloud Photos folder", default=""),
            F("apps.icloud.drive_folder", "text", "Složka iCloud Drive", "iCloud Drive folder", default=""),
        ]),
        G("email_watch", "Rozvrhy z e-mailu do kalendáře", "Schedules from e-mail to calendar", [
            F("apps.email_to_calendar.watch.enabled", "bool", "Hlídat e-maily s tabulkami", "Watch e-mails with spreadsheets", default=False),
            F("apps.email_to_calendar.watch.allowed_senders", "list", "Povolení odesílatelé", "Allowed senders", default=[]),
            F("apps.email_to_calendar.watch.calendar", "select", "Do kalendáře", "Into calendar",
              options=[("google", "Google"), ("microsoft", "Outlook"), ("icloud", "iCloud")], default="google"),
        ]),
    ], special="apps"),

    S("modes", "◐", "Režimy a upozornění", "Modes and notifications", [
        G("modes", "Režimy", "Modes", [
            F("modes.enabled", "bool", "Režimy zapnuté", "Modes on", default=True),
            F("modes.default_mode", "select", "Výchozí režim", "Default mode",
              options=[("normal", "Běžný", "Normal"), ("game", "Hra", "Game"), ("school", "Škola", "School"),
                       ("work", "Práce", "Work"), ("night", "Noc", "Night")], default="normal"),
            F("modes.manual_max_hours", "int", "Ruční režim nejdéle (h)", "Manual mode at most (h)", default=12, min=1, max=72),
        ]),
        G("phone", "Upozornění na iPhone (ntfy)", "iPhone notifications (ntfy)", [
            F("modes.phone.server", "text", "Server ntfy", "ntfy server", default="https://ntfy.sh", pattern=r"^https?://\S+$"),
            F("modes.phone.topic", "secret", "Tajné téma", "Secret topic", "Prázdné = vytvoří se samo.", "Empty = made automatically.",
              default="", pattern=r"^[A-Za-z0-9_-]{0,64}$"),
        ]),
        G("notify", "Kam jdou upozornění", "Where notifications go", [
            F("modes.modes.*.notifications", "notify", "Směrování podle režimu", "Routing per mode", options=NOTIFY_TARGETS,
              categories=NOTIFY_CATEGORIES, virtual=True, default={
                  "normal": {"default": "pc"}, "game": {"default": "phone"},
                  "school": {"urgent": "phone", "calendar": "phone", "reminder": "phone", "default": "later"},
                  "work": {"urgent": "phone", "calendar": "phone", "reminder": "phone", "email": "phone", "default": "later"},
                  "night": {"urgent": "phone", "default": "later"}}),
        ]),
        G("game", "Herní režim", "Game mode", [
            F("modes.game.games", "list", "Hry (exe nebo cesta)", "Games (exe or path)", default=[], exe=True),
            F("modes.game.detect", "bool", "Zapnout při spuštění hry", "Turn on when a game starts", default=True),
            F("modes.game.unload_local_llm", "bool", "Uvolnit grafiku od lokálního modelu", "Unload the local model from the GPU", default=True),
            F("modes.game.local_llm_while_gaming", "select", "Lokální model při hraní", "Local model while gaming",
              options=[("last_resort", "Jen v nouzi", "Last resort"), ("never", "Nikdy", "Never"), ("normal", "Normálně", "Normal")],
              default="last_resort"),
            F("modes.game.expert_models_while_gaming", "select", "Expertní modely při hraní", "Expert models while gaming",
              options=[("online", "Online"), ("allow", "Povolit lokálně", "Allow locally")], default="online"),
            F("modes.game.pause_background", "bool", "Pozastavit práci na pozadí", "Pause background work", default=True),
            F("modes.game.power_plan", "select", "Plán napájení", "Power plan",
              options=[("high", "Vysoký výkon", "High performance"), ("ultimate", "Maximální výkon", "Ultimate"),
                       ("keep", "Neměnit", "Keep")], default="high", free=True),
            F("modes.game.game_priority", "select", "Priorita hry", "Game priority",
              options=[("normal", "Normální", "Normal"), ("above_normal", "Nadprůměrná", "Above normal"), ("high", "Vysoká", "High")],
              default="high"),
            F("modes.game.close_apps", "apps", "Zavřít při hraní", "Close while gaming",
              "Word, Excel a PowerPoint nejdřív uloží všechny dokumenty. Po hře: zeptat se („obnov“), otevřít samo, nebo nechat zavřené.",
              "Word, Excel and PowerPoint save every document first. After the game: ask (“obnov”), reopen by itself, or leave closed.",
              default=[{"name": "WINWORD.EXE", "restore": "ask"}, {"name": "EXCEL.EXE", "restore": "ask"},
                       {"name": "POWERPNT.EXE", "restore": "ask"}],
              options=[("ask", "Zeptat se", "Ask"), ("auto", "Otevřít samo", "Reopen by itself"), ("never", "Nechat zavřené", "Leave closed")]),
            F("modes.game.announce", "bool", "Oznámit na iPhone", "Announce on the iPhone", default=True),
        ]),
        G("school", "Škola (dvoutýdenní rozvrh)", "School (two-week timetable)", [
            F("modes.modes.school.cycle_start", "date", "Začátek 1. týdne", "Start of week 1",
              "Libovolný den v týdnu, který je „1. týden“.", "Any day of a week that is “week 1”.", default=""),
            F("modes.modes.school.schedule", "schedule", "Rozvrh", "Timetable", default=[], days=DAYS),
            F("modes.modes.school.except_dates", "list", "Volné dny (RRRR-MM-DD)", "Days off (YYYY-MM-DD)", default=[], item="date"),
        ]),
        G("work", "Práce (směny z kalendáře)", "Work (shifts from the calendar)", [
            F("modes.modes.work.calendar.keywords", "list", "Klíčová slova v názvu události", "Keywords in event titles",
              default=["Směna", "Práce", "Shift"]),
            F("modes.modes.work.calendar.start_early_minutes", "int", "Začít dřív (min, dojíždění)", "Start early (min, commute)",
              default=30, min=0, max=240),
            F("modes.modes.work.calendar.end_late_minutes", "int", "Skončit později (min)", "End late (min)", default=0, min=0, max=240),
        ]),
        G("night", "Noc", "Night", [
            F("modes.modes.night.schedule", "nightly", "Noční klid", "Night time", default=[{"days": "daily", "from": "23:00", "to": "07:00"}]),
        ]),
    ], special="modes"),

    S("pc", "▤", "Ovládání PC", "PC control", [
        G("pc", "Oprávnění", "Permissions", [
            F("pc_control.enabled", "bool", "Jarvis smí ovládat PC", "Jarvis may control the PC", default=True),
            F("pc_control.permission_level", "select", "Úroveň", "Level",
              "Zakázané kroky (systémové složky, formátování…) neproběhnou nikdy.",
              "Forbidden steps (system folders, formatting…) never run at any level.",
              options=[("read_only", "Jen se dívá", "Read only"), ("careful", "Ptá se před každou změnou", "Asks before every change"),
                       ("standard", "Standardní (ptá se u nevratných kroků)", "Standard (asks before irreversible steps)"),
                       ("full", "Plná", "Full")], default="standard",
              confirm_on={"value": "full", "cs": "Plná úroveň se neptá ani mimo povolené složky. Opravdu?",
                          "en": "Full level does not ask even outside the allowed folders. Sure?"}),
            F("pc_control.always_confirm", "list", "Vždy se zeptat u", "Always ask before", default=[]),
            F("pc_control.confirmation.timeout_minutes", "int", "Platnost potvrzovacího kódu (min)", "Confirmation code valid (min)",
              default=10, min=1, max=120),
        ]),
        G("files", "Soubory", "Files", [
            F("pc_control.files.allowed_folders", "paths", "Povolené složky", "Allowed folders", "Prázdné = tvoje uživatelská složka.",
              "Empty = your user folder.", default=[]),
            F("pc_control.files.ask_outside_allowed_folders", "bool", "Ptát se mimo povolené složky", "Ask outside the allowed folders",
              default=False),
            F("pc_control.files.protected_folders", "paths", "Chráněné složky (nikdy neměnit)", "Protected folders (never change)", default=[]),
            F("pc_control.files.private_folders", "paths", "Soukromé složky (číst jen po dotazu)", "Private folders (read only after asking)",
              default=[]),
            F("pc_control.files.trash_days", "int", "Vysypat koš po (dnech)", "Empty the trash after (days)", default=30, min=1, max=365),
            F("pc_control.files.trash_max_mb", "int", "Max. velikost do koše (MB)", "Max size into the trash (MB)",
              default=2048, min=0, max=100000),
        ]),
        G("cmd", "Příkazy a obrazovka", "Commands and screen", [
            F("pc_control.commands.enabled", "bool", "Příkazy PowerShell/cmd", "PowerShell/cmd commands", default=True),
            F("pc_control.commands.timeout_seconds", "int", "Časový limit příkazu (s)", "Command timeout (s)", default=120, min=5, max=3600),
            F("pc_control.screen.enabled", "bool", "Ovládat aplikace přes obrazovku", "Operate apps through the screen", default=True),
            F("pc_control.screen.max_steps", "int", "Max. kroků na úkol", "Max steps per task", default=15, min=1, max=100),
            F("pc_control.screen.max_image_width", "int", "Šířka snímku obrazovky (px)", "Screenshot width (px)", default=1280, min=640, max=3840),
        ]),
    ], special="pc"),

    S("comms", "✉", "Zprávy a volání", "Messages and calls", [
        G("comms", "Jarvis ti píše a volá", "Jarvis writes and calls you", [
            F("comms.enabled", "bool", "Zprávy a volání zapnuté", "Messages and calls on", default=True),
            F("comms.owner_name", "text", "Oslovení v ranním přehledu (5. pád)", "Name in the morning briefing", default="", max_len=40),
            F("comms.phone_channels", "multiselect", "Kam jdou upozornění „na iPhone“", "Where “phone” notifications go",
              options=[("telegram", "Telegram"), ("ntfy", "ntfy")], default=["telegram", "ntfy"], min_items=1),
            F("comms.telegram.enabled", "bool", "Telegram (zdarma, obousměrně)", "Telegram (free, two-way)",
              "Bota spáruješ v Telegramu tlačítkem níže.", "Pair the bot with the button below.", default=True),
            F("comms.telegram.reply_voice", "select", "Odpovídat hlasem", "Answer with voice",
              options=[("auto", "Na hlasovou zprávu hlasem", "Voice to a voice message"), ("always", "Vždy", "Always"), ("never", "Nikdy", "Never")],
              default="auto"),
            F("comms.stt.model", "select", "Rozpoznávání řeči", "Speech recognition",
              options=[("small", "small (rychlé)", "small (fast)"), ("medium", "medium"), ("large-v3", "large-v3 (přesné)", "large-v3 (exact)")],
              default="medium"),
            F("comms.tts.voice", "select", "Hlas", "Voice",
              options=[("", "Antonín (muž)", "Antonín (male)"), ("cs-CZ-VlastaNeural", "Vlasta (žena)", "Vlasta (female)")], default="", free=True),
        ]),
        G("callpage", "Hovor v Safari (zdarma)", "Call in Safari (free)", [
            F("comms.calls.page.enabled", "bool", "Stránka pro hlasový hovor", "Voice call page", default=True),
            F("comms.calls.public_url", "text", "Adresa přes Tailscale", "Address through Tailscale", default="",
              pattern=r"^(https://[A-Za-z0-9.-]+(:\d+)?)?$"),
            F("comms.calls.voice_message", "bool", "Poslat i jako hlasovou zprávu", "Also send as a voice message", default=True),
            F("comms.calls.policy.normal", "select", "Volat v běžném režimu", "Calls in normal mode", options=CALL_POLICY, default="allow"),
            F("comms.calls.policy.game", "select", "… při hraní", "… while gaming", options=CALL_POLICY, default="urgent_only"),
            F("comms.calls.policy.school", "select", "… ve škole", "… at school", options=CALL_POLICY, default="urgent_only"),
            F("comms.calls.policy.work", "select", "… v práci", "… at work", options=CALL_POLICY, default="urgent_only"),
            F("comms.calls.policy.night", "select", "… v noci", "… at night", options=CALL_POLICY, default="urgent_only"),
        ]),
        G("twilio", "Skutečné volání na telefon (Twilio, placené)", "Real phone calls (Twilio, paid)", [
            F("comms.calls.phone.enabled", "bool", "Skutečné volání zapnuté", "Real calls on",
              "Cena u Twilia: číslo asi 1,15 USD měsíčně + asi 0,15 USD za minutu na český mobil, tedy obvykle kolem 3 USD měsíčně. Platíš svým účtem Twilio.",
              "Twilio pricing: a number about 1.15 USD a month + about 0.15 USD a minute to a Czech mobile, usually about 3 USD a month. Billed to your own Twilio account.",
              default=False, confirm_on={"cs": "Skutečné volání je placené (obvykle kolem 3 USD měsíčně na tvém účtu Twilio). Zapnout?",
                                         "en": "Real calls are paid (usually about 3 USD a month on your Twilio account). Turn on?"}),
            F("comms.calls.phone.only_urgent", "bool", "Volat jen u naléhavých věcí", "Call only for urgent things",
              "Ostatní jde přes bezplatnou stránku pro hovor.", "The rest uses the free call page.", default=True),
            F("comms.calls.phone.max_calls_per_day", "int", "Max. hovorů za den", "Max calls per day", default=3, min=0, max=50),
            F("comms.calls.phone.account_sid", "text", "Account SID", "Account SID", "Z console.twilio.com.", "From console.twilio.com.",
              default="", pattern=r"^(AC[0-9a-fA-F]{32})?$"),
            F("comms.calls.phone.auth_token", "secret", "Auth Token", "Auth Token",
              "Prázdné = proměnná prostředí TWILIO_AUTH_TOKEN.", "Empty = the TWILIO_AUTH_TOKEN environment variable.",
              default="", pattern=r"^([0-9a-fA-F]{32})?$"),
            F("comms.calls.phone.from_number", "text", "Číslo Twilio (odkud)", "Twilio number (from)", "např. +12025550123", "e.g. +12025550123",
              default="", pattern=PHONE_RE),
            F("comms.calls.phone.to_number", "text", "Tvůj iPhone (kam)", "Your iPhone (to)", "např. +420777123456", "e.g. +420777123456",
              default="", pattern=PHONE_RE),
            F("comms.calls.phone.ring_seconds", "int", "Nechat zvonit (s)", "Ring for (s)", default=30, min=5, max=120),
            F("comms.calls.phone.max_seconds", "int", "Max. délka hovoru (s)", "Max call length (s)", default=120, min=10, max=1800),
            F("comms.calls.phone.voice", "text", "Hlas hovoru", "Call voice", default="Google.cs-CZ-Standard-A"),
            F("comms.calls.phone.language", "text", "Jazyk hovoru", "Call language", default="cs-CZ", pattern=r"^[a-z]{2}-[A-Z]{2}$"),
        ]),
        G("briefing", "Jarvis se ozve sám", "Jarvis speaks first", [
            F("comms.proactive.briefing.enabled", "bool", "Ranní přehled", "Morning briefing",
              "Počasí, dnešní kalendář, nepřečtené e-maily, režim.", "Weather, today's calendar, unread e-mails, mode.", default=True),
            F("comms.proactive.briefing.time", "time", "Čas ve všední den", "Weekday time", default="07:00"),
            F("comms.proactive.briefing.weekend_time", "text", "Čas o víkendu (nebo off)", "Weekend time (or off)", default="09:00",
              pattern=r"^(off|([01]?\d|2[0-3]):[0-5]\d)$"),
            F("comms.proactive.briefing.as_call", "bool", "Přehled jako hovor", "Briefing as a call", default=False),
            F("comms.proactive.briefing.location.lat", "float", "Poloha pro počasí: šířka", "Weather location: latitude", default=50.08, min=-90, max=90),
            F("comms.proactive.briefing.location.lon", "float", "… délka", "… longitude", default=14.42, min=-180, max=180),
            F("comms.proactive.calendar.enabled", "bool", "Připomínat události", "Remind of events", default=True),
            F("comms.proactive.calendar.minutes_before", "int", "Kolik minut předem", "Minutes before", default=15, min=0, max=1440),
            F("comms.proactive.calendar.call_keywords", "list", "Události, kvůli kterým volat", "Events that call", default=[]),
            F("comms.proactive.email.enabled", "bool", "Hlásit důležité e-maily", "Report important e-mails", default=True),
            F("comms.proactive.email.vip", "list", "Důležití odesílatelé", "Important senders", default=[]),
            F("comms.proactive.email.urgent_senders", "list", "Naléhaví odesílatelé", "Urgent senders", default=[]),
            F("comms.proactive.email.call_urgent", "bool", "Naléhavý e-mail = hovor", "Urgent e-mail = call", default=False),
            F("comms.proactive.pc.enabled", "bool", "Varovat při problému s PC (disk, RAM, teplota)", "Warn about PC problems (disk, RAM, heat)",
              default=True),
        ]),
    ], special="comms"),

    S("iphone", "☎", "iPhone a vzdálený přístup", "iPhone and remote access", [
        G("remote", "Připojení z iPhonu", "Connection from the iPhone", [
            F("public_url", "text", "Veřejná adresa (Tailscale Funnel)", "Public address (Tailscale Funnel)",
              "např. https://muj-pc.tailnet.ts.net", "e.g. https://my-pc.tailnet.ts.net", file=REMOTE, default="",
              pattern=r"^(https://[A-Za-z0-9.-]+(:\d+)?)?$", placeholder_values=["https://REPLACE-ME.ts.net"]),
            F("listen.port", "int", "Port konektoru", "Connector port", file=REMOTE, default=8010, min=1024, max=65535),
            F("web.enabled", "bool", "Webová aplikace v Safari", "Web app in Safari", file=REMOTE, default=True),
            F("openai_api.enabled", "bool", "API pro PocketPal AI", "API for PocketPal AI", file=REMOTE, default=True),
            F("ollama.model", "text", "Lokální model pro rychlé dotazy", "Local model for quick questions", file=REMOTE, default="llama3.1:8b"),
            F("security.max_failed_logins", "int", "Pokusů o heslo před zámkem", "Password tries before lockout", file=REMOTE,
              default=5, min=1, max=50),
            F("security.lockout_minutes", "int", "Zámek na (min)", "Lockout (min)", file=REMOTE, default=15, min=1, max=1440),
            F("security.refresh_token_days", "int", "Přihlášení vydrží (dní)", "Sign-in lasts (days)", file=REMOTE, default=30, min=1, max=365),
        ]),
        G("iphone", "Zprávy a notifikace z iPhonu", "iPhone messages and notifications", [
            F("apps.iphone.watch", "bool", "Kopírovat notifikace z iPhonu (Propojení s telefonem)", "Copy iPhone notifications (Phone Link)",
              default=True),
            F("apps.iphone.send_via", "select", "Odesílat zprávy přes", "Send messages via",
              options=[("shortcut", "Zkratky na iPhonu", "iPhone Shortcuts"), ("phone-link", "Propojení s telefonem", "Phone Link")],
              default="shortcut"),
            F("apps.iphone.default_country_prefix", "text", "Předvolba", "Country prefix", default="+420", pattern=r"^\+\d{1,4}$"),
            F("apps.iphone.contacts", "dict", "Kontakty navíc", "Extra contacts", "jméno → číslo", "name → number", default={}),
        ]),
    ], special="iphone"),

    S("profile", "☺", "Paměť a učení", "Memory and learning", [
        G("memory", "Paměť", "Memory", [
            F("profile.enabled", "bool", "Osobní profil (preference a zvyky)", "Personal profile (preferences and habits)",
              "Dělá to lokální model, nespotřebuje předplatné. Vše zůstává jen na tomto PC.",
              "The local model does it, no subscription usage. Everything stays on this PC.", default=True),
            F("profile.memory", "bool", "Dlouhodobá paměť rozhovorů", "Long-term conversation memory",
              "Ukládá rozhovory a vybavuje si ty související.", "Keeps conversations and recalls related ones.", default=True),
            F("profile.lessons", "bool", "Ponaučení z chyb", "Lessons from mistakes",
              "Když se Jarvis splete nebo ho opravíš, zapíše si, co příště udělat jinak.",
              "When Jarvis gets something wrong or you correct it, it notes what to do differently.", default=True),
            F("profile.max_facts", "int", "Max. zapamatovaných věcí", "Max remembered facts", default=300, min=5, max=2000),
            F("profile.facts_in_prompt", "int", "Kolik věcí použít v jedné odpovědi", "Facts used per answer",
              "Ty nejvíc související.", "The most relevant ones.", default=30, min=1, max=200),
            F("profile.max_lessons", "int", "Max. ponaučení", "Max lessons", default=40, min=0, max=500),
            F("profile.recall_conversations", "int", "Kolik dřívějších rozhovorů si vybavit", "Earlier conversations to recall",
              default=3, min=0, max=20),
            F("profile.min_habit_count", "int", "Zvyk až po (počet opakování)", "A habit after (repeats)", default=3, min=1, max=50),
        ]),
        G("learning", "Učení lokálního modelu", "Local model learning", [
            F("routing.learning.enabled", "bool", "Učit lokální model z oprav hlavní AI", "Teach the local model from the leading AI's fixes",
              "Hlavní AI kontroluje odpovědi lokálního modelu a opravy se ukládají jako příklady.",
              "The leading AI checks the local model's answers; fixes are saved as examples.", default=True),
            F("routing.learning.recall_examples", "int", "Příklady z oprav v každé odpovědi", "Examples from fixes per answer",
              "Lokální model dostane tolik podobných opravených příkladů. 0 = vypnuto.",
              "The local model gets this many similar fixed examples. 0 = off.", default=2, min=0, max=10),
            F("routing.learning.target_accuracy", "float", "Cílová přesnost", "Target accuracy", default=0.95, min=0.5, max=1, step=0.01),
            F("routing.learning.review_rate", "float", "Kontrola během učení (podíl)", "Checks while learning (share)",
              default=1.0, min=0, max=1, step=0.05),
            F("routing.learning.spot_check_rate", "float", "Kontrola po naučení (podíl)", "Spot checks once reliable (share)",
              "0,3 = kontroluje 30 % odpovědí; 1,0 = kontroluje vše.", "0.3 = checks 30 % of answers; 1.0 = checks everything.",
              default=0.3, min=0, max=1, step=0.05),
            F("routing.learning.mark_unverified", "bool", "Označit nezkontrolované odpovědi", "Mark unchecked answers", default=True),
        ]),
        G("lora", "Doladění lokálního modelu (LoRA)", "Fine-tuning the local model (LoRA)", [
            F("routing.learning.lora.schedule", "select", "Trénovat automaticky", "Train automatically",
              "Úloha v Plánovači úloh Windows. Trénuje jen, když je dost nových příkladů (30–60 min na grafice).",
              "A Windows scheduled task. It trains only when there are enough new examples (30–60 min on the GPU).",
              options=[("off", "Ne, jen ručně", "No, only by hand"), ("daily", "Každý den", "Every day"), ("weekly", "Jednou týdně", "Once a week")],
              default="weekly"),
            F("routing.learning.lora.weekday", "select", "Den (týdně)", "Day (weekly)", options=[(i, d[1], d[2]) for i, d in enumerate(DAYS)], default=6),
            F("routing.learning.lora.time", "time", "Čas", "Time", "Kdy PC obvykle nepoužíváš.", "When you usually do not use the PC.", default="03:00"),
            F("routing.learning.lora.min_new", "int", "Nových příkladů na trénink", "New examples per training", default=300, min=20, max=100000),
        ]),
    ], special="profile"),

    S("updates", "↻", "Aktualizace a zálohy", "Updates and backups", [], special="updates"),
]


def fields():
    for s in SECTIONS:
        for g in s["groups"]:
            for f in g["fields"]:
                yield f


FIELDS = {(f["file"], f["key"]): f for f in fields()}


def find(key, file=MAIN):
    return FIELDS.get((file, key))


# --- validation ----------------------------------------------------------------------------
class Invalid(ValueError):
    def __init__(self, key, cs, en):
        super().__init__(en)
        self.key, self.msg = key, {"cs": cs, "en": en}


TIME_RE = re.compile(r"^([01]?\d|2[0-3]):[0-5]\d$")


def _date(key, v):
    try:
        return dt.date.fromisoformat(str(v)).isoformat()
    except ValueError:
        raise Invalid(key, f"„{v}“ není datum RRRR-MM-DD.", f"“{v}” is not a YYYY-MM-DD date.")


def _time(key, v):
    if not isinstance(v, str) or not TIME_RE.match(v.strip()):
        raise Invalid(key, f"„{v}“ není čas HH:MM.", f"“{v}” is not an HH:MM time.")
    h, m = v.strip().split(":")
    return f"{int(h):02d}:{m}"


def _num(f, v, kind):
    key = f["key"]
    if f.get("auto") and (v is None or str(v).strip().lower() == AUTO):
        return AUTO
    if isinstance(v, bool) or v is None:
        raise Invalid(key, "Zadej číslo.", "Enter a number.")
    try:
        n = float(str(v).strip().replace(",", "."))
    except ValueError:
        raise Invalid(key, "Zadej číslo.", "Enter a number.")
    if n != n or n in (float("inf"), float("-inf")):
        raise Invalid(key, "Zadej číslo.", "Enter a number.")
    if kind is int:
        if not n.is_integer():
            raise Invalid(key, "Zadej celé číslo.", "Enter a whole number.")
        n = int(n)
    elif n.is_integer() and not isinstance(f.get("default"), float):
        n = int(n)
    if "min" in f and n < f["min"]:
        raise Invalid(key, f"Nejmenší povolená hodnota je {f['min']}.", f"The smallest allowed value is {f['min']}.")
    if "max" in f and n > f["max"]:
        raise Invalid(key, f"Největší povolená hodnota je {f['max']}.", f"The largest allowed value is {f['max']}.")
    return n


def _str_list(f, v):
    key = f["key"]
    if isinstance(v, str):
        v = [p.strip() for p in re.split(r"[\n,;]", v)]
    if not isinstance(v, list):
        raise Invalid(key, "Očekává se seznam.", "A list is expected.")
    out = []
    for item in v:
        if item is None:
            continue
        s = str(item).strip()
        if not s:
            continue
        if f.get("item") == "date":
            s = _date(key, s)
        if s not in out:
            out.append(s)
    if len(out) < f.get("min_items", 0):
        raise Invalid(key, "Seznam nesmí být prázdný.", "The list must not be empty.")
    return out


def validate(f, value):
    """Return the value to store, or raise Invalid."""
    key, t = f["key"], f["type"]
    if t in ("text", "secret"):
        if value is None:
            value = ""
        if not isinstance(value, (str, int, float)) or isinstance(value, bool):
            raise Invalid(key, "Očekává se text.", "Text is expected.")
        s = str(value).strip()
        if "\n" in s:
            raise Invalid(key, "Text musí být na jednom řádku.", "Text must be on one line.")
        if len(s) < f.get("min_len", 0):
            raise Invalid(key, "Toto pole nesmí být prázdné.", "This field must not be empty.")
        if len(s) > f.get("max_len", 2000):
            raise Invalid(key, "Text je příliš dlouhý.", "The text is too long.")
        if f.get("pattern") and not re.match(f["pattern"], s):
            raise Invalid(key, "Hodnota nemá správný tvar.", "The value does not have the right form.")
        if f.get("host"):
            if s not in ("127.0.0.1", "localhost", "0.0.0.0", "::1") and not re.match(r"^[0-9.]+$|^[A-Za-z0-9.-]+$", s):
                raise Invalid(key, "Neplatná adresa.", "Invalid address.")
        return s
    if t == "bool":
        if isinstance(value, bool):
            return value
        if str(value).lower() in ("true", "1", "yes", "ano"):
            return True
        if str(value).lower() in ("false", "0", "no", "ne", ""):
            return False
        raise Invalid(key, "Očekává se ano/ne.", "Yes/no is expected.")
    if t == "int":
        return _num(f, value, int)
    if t == "float":
        return _num(f, value, float)
    if t == "select":
        if f.get("auto") and (value is None or str(value).lower() == AUTO):
            return AUTO
        allowed = [o["value"] for o in f.get("options", [])]
        if value in allowed:
            return value
        # numbers sent as strings from <select>
        for a in allowed:
            if str(a) == str(value):
                return a
        if f.get("free") and isinstance(value, str) and value.strip() and "\n" not in value and len(value) < 200:
            return value.strip()
        raise Invalid(key, "Vyber jednu z nabízených možností.", "Pick one of the options.")
    if t == "multiselect":
        if not isinstance(value, list):
            raise Invalid(key, "Očekává se seznam.", "A list is expected.")
        allowed = [o["value"] for o in f["options"]]
        out = []
        for v in value:
            if v not in allowed:
                raise Invalid(key, f"Neznámá možnost „{v}“.", f"Unknown option “{v}”.")
            if v not in out:
                out.append(v)
        if len(out) < f.get("min_items", 0):
            raise Invalid(key, "Vyber aspoň jednu možnost.", "Pick at least one option.")
        return out
    if t in ("list", "paths"):
        out = _str_list(f, value)
        if f.get("exe"):
            for s in out:
                if not re.search(r"\.exe$", s, re.I):
                    raise Invalid(key, f"„{s}“ není .exe soubor.", f"“{s}” is not an .exe file.")
        return out
    if t == "apps":
        return validate_apps(f, value)
    if t == "dict":
        if not isinstance(value, dict):
            raise Invalid(key, "Očekávají se dvojice název → hodnota.", "Name → value pairs are expected.")
        out = {}
        for k, v in value.items():
            k, v = str(k).strip(), "" if v is None else str(v).strip()
            if not k:
                continue
            if not v:
                raise Invalid(key, f"U „{k}“ chybí hodnota.", f"“{k}” has no value.")
            out[k] = v
        return out
    if t == "date":
        return _date(key, value) if value not in (None, "") else ""
    if t == "time":
        return _time(key, value) if value not in (None, "") else f.get("default", "")
    if t == "schedule":
        return validate_schedule(f, value)
    if t == "nightly":
        return validate_nightly(f, value)
    if t == "notify":
        return validate_notify(f, value)
    if t == "stages":
        if value is None or str(value).lower() == AUTO:
            return AUTO
        if not isinstance(value, dict):
            raise Invalid(key, "Neplatné rozdělení kroků.", "Invalid stage split.")
        allowed, names = [o["value"] for o in f["options"]], [s[0] for s in f["stages"]]
        out = {}
        for stage, who in value.items():
            if stage not in names or who not in allowed:
                raise Invalid(key, f"Neplatný krok {stage}: {who}.", f"Invalid stage {stage}: {who}.")
            out[stage] = who
        return out
    raise Invalid(key, "Neznámý typ pole.", "Unknown field type.")


def validate_apps(f, value):
    """Apps closed for a game: "OneDrive.exe" or {name: WINWORD.EXE, restore: ask|auto|never, save: bool}.
    Other keys of a dict (a newer core may add some) are kept as they are."""
    key = f["key"]
    if value in (None, ""):
        return []
    if not isinstance(value, list):
        raise Invalid(key, "Očekává se seznam.", "A list is expected.")
    allowed = [o["value"] for o in f.get("options", [])]
    out, seen = [], set()
    for item in value:
        rule = dict(item) if isinstance(item, dict) else {"name": item}
        name = rule.get("name")
        name = str(name).strip() if isinstance(name, (str, int, float)) and not isinstance(name, bool) else ""
        if not name:
            if isinstance(item, dict) and any(str(v or "").strip() for k, v in item.items() if k != "restore"):
                raise Invalid(key, "U aplikace chybí název .exe.", "An app has no .exe name.")
            continue  # an empty row from the UI
        if not re.search(r"\.exe$", name, re.I) or "\n" in name or len(name) > 260:
            raise Invalid(key, f"„{name}“ není .exe soubor.", f"“{name}” is not an .exe file.")
        if name.lower() in seen:
            continue
        seen.add(name.lower())
        rule["name"] = name
        restore = rule.get("restore")
        if restore in (None, ""):
            rule.pop("restore", None)
        elif restore not in allowed:
            raise Invalid(key, f"Neznámá volba obnovení „{restore}“.", f"Unknown restore option “{restore}”.")
        if "save" in rule and not isinstance(rule["save"], bool):
            raise Invalid(key, "save musí být ano/ne.", "save must be yes/no.")
        out.append(name if list(rule) == ["name"] else rule)  # a bare name stays a plain string
    return out


def _minutes(t):
    h, m = t.split(":")
    return int(h) * 60 + int(m)


def validate_schedule(f, value):
    key = f["key"]
    if not isinstance(value, list):
        raise Invalid(key, "Rozvrh musí být seznam řádků.", "The timetable must be a list of rows.")
    day_ids = [d[0] for d in DAYS]
    out = []
    for i, row in enumerate(value, 1):
        if not isinstance(row, dict):
            raise Invalid(key, f"Řádek {i} je neplatný.", f"Row {i} is invalid.")
        week = row.get("week")
        if week not in ("odd", "even", "lichý", "sudý"):
            try:
                week = int(week)
            except (TypeError, ValueError):
                week = 0
        if week not in (1, 2, "odd", "even", "lichý", "sudý"):
            raise Invalid(key, f"Řádek {i}: týden musí být 1 nebo 2.", f"Row {i}: week must be 1 or 2.")
        days = row.get("days") or []
        if isinstance(days, str):
            days = [days]
        days = [d for d in day_ids if d in days]
        if not days:
            raise Invalid(key, f"Řádek {i}: vyber aspoň jeden den.", f"Row {i}: pick at least one day.")
        a, b = _time(key, row.get("from")), _time(key, row.get("to"))
        if _minutes(b) <= _minutes(a):
            raise Invalid(key, f"Řádek {i}: konec musí být po začátku.", f"Row {i}: the end must be after the start.")
        out.append({"week": week, "days": days, "from": a, "to": b})
    # overlapping rows on the same day and week would be confusing
    for i, r in enumerate(out):
        for s in out[i + 1:]:
            if r["week"] == s["week"] and set(r["days"]) & set(s["days"]) and \
                    _minutes(r["from"]) < _minutes(s["to"]) and _minutes(s["from"]) < _minutes(r["to"]):
                raise Invalid(key, "Dva řádky rozvrhu se překrývají.", "Two timetable rows overlap.")
    return out


def validate_nightly(f, value):
    key = f["key"]
    if not isinstance(value, list):
        raise Invalid(key, "Očekává se seznam.", "A list is expected.")
    day_ids = [d[0] for d in DAYS]
    out = []
    for row in value:
        days = row.get("days", "daily")
        if days != "daily":
            days = [d for d in day_ids if d in (days or [])]
            if not days:
                raise Invalid(key, "Vyber dny nebo „každý den“.", "Pick days or “daily”.")
        out.append({"days": days, "from": _time(key, row.get("from")), "to": _time(key, row.get("to"))})
    return out


def validate_notify(f, value):
    """{mode: {category: target}} for the modes' `notifications` maps."""
    key = f["key"]
    if not isinstance(value, dict):
        raise Invalid(key, "Neplatné směrování.", "Invalid routing.")
    targets = [o["value"] for o in f["options"]]
    out = {}
    for mode, routes in value.items():
        if mode not in ("normal", "game", "school", "work", "night"):
            raise Invalid(key, f"Neznámý režim {mode}.", f"Unknown mode {mode}.")
        if not isinstance(routes, dict):
            raise Invalid(key, "Neplatné směrování.", "Invalid routing.")
        clean = {}
        for cat, target in routes.items():
            if cat not in f["categories"]:
                raise Invalid(key, f"Neznámá kategorie {cat}.", f"Unknown category {cat}.")
            if target in (None, ""):
                continue
            if target not in targets:
                raise Invalid(key, f"Neznámý cíl {target}.", f"Unknown target {target}.")
            clean[cat] = target
        clean.setdefault("default", "pc")
        out[mode] = clean
    return out


def cross_check(values, ram_gb=None):
    """Warnings across fields (not errors), each {"cs": ..., "en": ...}; values = {key: value} of the main config."""
    w = []

    def warn(cs, en):
        w.append({"cs": cs, "en": en})

    if values.get("http_listen.host") not in (None, "127.0.0.1", "localhost", "::1"):
        warn("Server, na kterém Jarvis běží, poslouchá i mimo tento PC. Bezpečnější je 127.0.0.1 (iPhone jde přes Tailscale).",
             "The Jarvis server listens beyond this PC. 127.0.0.1 is safer (the iPhone goes through Tailscale).")
    ram = values.get("lazy_loading.max_ram_gb")
    if ram_gb and isinstance(ram, (int, float)) and ram > ram_gb * 0.6:
        warn(f"Na modely je vyhrazeno {ram} GB z {ram_gb:.0f} GB RAM. Windows a hry pak můžou zpomalit.",
             f"{ram} GB of {ram_gb:.0f} GB RAM is reserved for models. Windows and games may slow down.")
    if values.get("subscriptions.claude") in ("none", "free") and values.get("primary_provider") in ("claude", "both"):
        warn("Hlavní AI je Claude, ale bez předplatného Pro/Max nebo API nepoběží.",
             "Claude leads, but without Pro/Max or API it cannot run.")
    if values.get("subscriptions.chatgpt") == "none" and values.get("primary_provider") == "chatgpt":
        warn("Hlavní AI je ChatGPT, ale žádné předplatné ChatGPT není vybrané.",
             "ChatGPT leads, but no ChatGPT plan is selected.")
    if values.get("anthropic.backend") == "api" and not values.get("anthropic.api_key"):
        warn("Připojení přes API bez klíče použije proměnnou ANTHROPIC_API_KEY.",
             "The API connection without a key uses ANTHROPIC_API_KEY.")
    if values.get("online.allow_paid"):
        warn("Placené služby jsou povolené.", "Paid services are allowed.")
    tasks = values.get("apps.tasks") or []
    if any(t in tasks for t in ("onedrive", "todo")) and not values.get("apps.microsoft.client_id"):
        warn("OneDrive a To Do potřebují Client ID Microsoftu.", "OneDrive and To Do need the Microsoft client ID.")
    if "icloud" in (values.get("apps.calendar.providers") or []) and not values.get("apps.icloud.enabled"):
        warn("Kalendář iCloud je vybraný, ale iCloud je vypnutý.", "The iCloud calendar is selected but iCloud is off.")
    if values.get("apps.email_to_calendar.watch.enabled") and not values.get("apps.email_to_calendar.watch.allowed_senders"):
        warn("Hlídání e-mailů nic neudělá bez povolených odesílatelů.", "E-mail watching does nothing without allowed senders.")
    if values.get("comms.calls.phone.enabled"):
        missing = [k for k in ("account_sid", "from_number", "to_number") if not values.get(f"comms.calls.phone.{k}")]
        if missing:
            warn("Skutečné volání je zapnuté, ale chybí údaje Twilio: " + ", ".join(missing) + ".",
                 "Real calls are on, but Twilio details are missing: " + ", ".join(missing) + ".")
        else:
            warn("Skutečné volání přes Twilio je zapnuté (placené).", "Real calls through Twilio are on (paid).")
    if values.get("pc_control.permission_level") == "full":
        warn("Ovládání PC je na plné úrovni.", "PC control is at the full level.")
    return w


def public_schema():
    """Schema for the UI (JSON-safe)."""
    return {"sections": SECTIONS, "days": DAYS, "notify_categories": NOTIFY_CATEGORIES}
