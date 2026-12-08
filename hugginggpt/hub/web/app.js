// ORION Hub UI: drawn from the schema the Hub serves; no framework, no build step.
"use strict";

const TOKEN = document.querySelector('meta[name="hub-token"]').content;
const FIRST_RUN = document.querySelector('meta[name="hub-first-run"]').content === "true";

const T = {
  cs: {
    language: "Jazyk", save: "Uložit", discard: "Zahodit", unsaved: n => `Neuložené změny: ${n}`, saved: "Uloženo. Záloha je v configs/backups.",
    tagline: "tvůj osobní asistent", adminTitle: "Spouštění jako správce", adminLabel: "Spouštět Jarvis po přihlášení jako správce",
    adminHelp: "Úloha „ORION (spravce)“ v Plánovači úloh. Ovládání PC má pak plný přístup (služby, ovladače, registr; před změnou bod obnovení) a hlídání výkonu může zasáhnout. Windows se zeptá jednou (UAC). Vypnuto: Jarvis se spouští bez práv správce.",
    adminOnConfirm: "Spouštět Jarvis po přihlášení jako správce? Windows se jednou zeptá na povolení (UAC).",
    adminOffConfirm: "Přestat spouštět Jarvis jako správce? Ovládání PC pak nebude mít přístup ke službám, ovladačům a registru. Windows se jednou zeptá na povolení (UAC).",
    adminWorking: "Čekám na povolení ve Windows (UAC)…", adminFailed: "Nepovedlo se (povolení nebylo uděleno?).",
    adminWindowsOnly: "Jen ve Windows.", adminNoScript: "Chybí installer\\scripts\\admin-autostart-orion.ps1 (nainstaluj přes instalátor ORIONa).", restoreDefault: "Po hře: výchozí", restart: "Změny se projeví, až se Jarvis restartuje.", restartNow: "Restartovat Jarvis", fixErrors: "Oprav zvýrazněná pole.",
    auto: "Automaticky", resolvedAs: "teď vychází:", add: "Přidat", remove: "Odebrat", yes: "Ano", no: "Ne", cancel: "Zrušit", ok: "OK",
    running: "běží", stopped: "neběží", start: "Spustit", stop: "Zastavit", services: "Služby", system: "Počítač",
    cpu: "Procesor", ram: "Paměť RAM", gpu: "Grafika", disks: "Disky", budget: "Týdenní limit Clauda", mode: "Režim",
    modeNone: "běžný", spent: "využito", of: "z", reset: "obnoví se", tools: "Programy", found: "nalezen", missing: "chybí",
    signins: "Přihlášení", signedIn: "přihlášeno", notSignedIn: "nepřihlášeno", notConfigured: "nenastaveno", disabled: "vypnuto",
    login: "Přihlásit", relogin: "Přihlásit znovu", logout: "Odhlásit", checkApps: "Vyzkoušet připojení", checking: "Zkouším…",
    loginOpened: "Přihlášení se otevřelo v novém okně. Až skončíš, klikni na Obnovit.", refresh: "Obnovit",
    ollama: "Modely v Ollamě", ollamaOff: "Ollama neběží.", ollamaMissing: "Ollama není nainstalovaná (ollama.com).",
    pull: "Stáhnout", pulling: "Stahuji…", recommended: "Doporučeno pro tvé PC", use: "Použít", loaded: "v paměti",
    drives: "Disky pro modely", addAsModels: "Přidat složku modelů", ssd: "SSD", hdd: "HDD",
    pcLog: "Co Jarvis na PC udělal", undo: "Vrátit poslední změnu", undoConfirm: "Vrátit poslední změnu, kterou Jarvis na PC udělal?",
    undoList: "Lze vrátit", nothing: "Zatím nic.", time: "Čas", action: "Akce", what: "Co", result: "Výsledek",
    tailscale: "Tailscale", tsMissing: "není nainstalovaný (tailscale.com/download)", tsOff: "neběží", tsOn: "připojeno",
    password: "Heslo pro iPhone", setPassword: "Nastavit heslo", passwordSet: "Heslo je nastavené.", noPassword: "Heslo zatím není nastavené.",
    newPassword: "Nové heslo (aspoň 8 znaků)", passwordSaved: "Heslo uloženo. Všechna zařízení se musí přihlásit znovu.",
    apiKey: "Klíč pro PocketPal AI", newKey: "Vytvořit nový klíč", keyOnce: "Zkopíruj si ho teď, znovu ho neuvidíš:",
    keys: n => `Aktivních klíčů: ${n}`, devices: n => `Přihlášených zařízení: ${n}`, signOutAll: "Odhlásit všechna zařízení",
    signOutConfirm: "Odhlásit všechna zařízení a smazat všechny klíče?", restartConnector: "Po změně restartuj připojení z iPhonu.",
    connectorUrl: "Adresa konektoru pro aplikaci Claude", webUrl: "Webová aplikace", remoteMissing: "Složka remote/ (PR iPhone) zatím není nainstalovaná.",
    version: "Verze", checkUpdates: "Zkontrolovat aktualizace", update: "Aktualizovat", upToDate: "Máš nejnovější verzi.",
    behind: n => `K dispozici je ${n} nových změn.`, backups: "Zálohy nastavení", restore: "Obnovit", restoreConfirm: "Obnovit tuto zálohu? Současné nastavení se nejdřív zazálohuje.",
    openFolder: "Otevřít složku", autoCfg: "Nastavit podle tohoto PC", autoPreview: "Navrhované změny podle hardwaru",
    autoNone: "Vše už odpovídá tomuto PC.", apply: "Použít", hw: (r, g, v) => `RAM ${r} GB · ${g || "bez grafiky NVIDIA"} ${v ? "(" + v + " GB)" : ""}`,
    welcome: name => `Vítej v ${name} Hubu`, welcomeText: "Jarvis je nainstalovaný a nastavený podle tohoto PC. Tady můžeš cokoli změnit. Doporučené další kroky:",
    step1: "Zkontroluj předplatné (AI a předplatné).", step2: "Přihlas aplikace (Aplikace a účty).", step3: "Nastav přístup z iPhonu.",
    step4: "Nastav rozvrh a hry (Režimy).", gotIt: "Rozumím", paidOn: "Placené služby jsou zapnuté.",
    warnings: "Upozornění", error: "Chyba", jobDone: "Hotovo", none: "—", startJarvis: "Spustit Jarvis", quit: "Zavřít Hub",
    loadedFrom: "Soubor", chooseDays: "Dny", week: "Týden", from: "Od", to: "Do", daily: "Každý den", addRow: "Přidat řádek",
    name: "Název", value: "Hodnota", category: { urgent: "Naléhavé", calendar: "Kalendář", reminder: "Připomínky", email: "E-maily",
      jarvis: "Hotové úkoly", system: "Systém", briefing: "Ranní přehled", default: "Ostatní" },
    modes: { normal: "Běžný", game: "Hra", school: "Škola", work: "Práce", night: "Noc" }, inherit: "(jako Ostatní)",
    unsavedLeave: "Máš neuložené změny. Zahodit je?", copy: "Kopírovat", copied: "Zkopírováno.",
    facts: "Co si o tobě Jarvis pamatuje", noFacts: "Zatím nic. Jarvis se učí z rozhovorů (nebo řekni „zapamatuj si, že …“).",
    addFact: "Přidat", forget: "Zapomenout", saveFacts: "Uložit profil", factsSaved: "Profil uložen.",
    habits: "Zvyky (co obvykle chceš a kdy)", noHabits: "Zatím žádné.", clearHabits: "Smazat zvyky", clearHabitsConfirm: "Smazat všechny zaznamenané zvyky?",
    forgetAll: "Zapomenout vše", forgetAllConfirm: "Opravdu zapomenout všechno, co si o tobě Jarvis pamatuje?",
    learn: "Jak se učí lokální model", stage: "Krok", checks: "Kontrol", accuracy: "Schváleno", trusted: "spolehlivý", learning: "učí se",
    examples: (a, n) => `Uložené příklady od hlavní AI: ${a} (nových od posledního tréninku: ${n})`,
    lora: "Doladění lokálního modelu (LoRA)", loraNone: "Zatím neproběhlo.", loraDone: (m, d, n) => `Model ${m}, ${n} příkladů, ${d}`,
    loraReady: "Je dost nových příkladů, trénink se vyplatí.", loraNotReady: (n, m) => `Na trénink je potřeba ${m} nových příkladů, teď ${n}.`,
    loraStart: "Spustit trénink", loraConfirm: "Trénink běží 30–60 minut na grafice. Spusť ho, když PC nepotřebuješ (nehraj při tom). Spustit?",
    loraEarly: (n, m) => `Je jen ${n} z doporučených ${m} nových příkladů. Přesto spustit?`, loraStarted: "Trénink se spustil v novém okně.",
    loraMissing: "Skript finetune/train_lora.py zatím není nainstalovaný.",
    lessons: "Ponaučení z chyb", noLessons: "Zatím žádná. Jarvis si je zapisuje, když se spletl nebo ho opravíš.",
    memory: "Paměť rozhovorů", memorySearch: "Hledat v rozhovorech…", memoryCount: (m, t) => `${m} z ${t} rozhovorů`,
    more: "Načíst další", del: "Smazat", delAllMemory: "Smazat celou paměť", delAllMemoryConfirm: "Smazat všechny zapamatované rozhovory? Nejde to vrátit (zůstane jen poslední záloha).",
    filter: "Filtrovat…", you: "Ty", saveList: "Uložit",
    twilioCheck: "Ověřit údaje Twilio (zdarma)",
    commsTitle: "Nastavení a zkoušky", pairTelegram: "Spárovat Telegram", setupCall: "Nastavit stránku pro hovor",
    testMsg: "Poslat zkušební zprávu", statusComms: "Co je nastavené", briefingNow: "Ukázat ranní přehled", twilioTest: "Zkušební skutečný hovor",
    twilioConfirm: "Zavolá na tvůj iPhone přes Twilio. Hovor je placený (asi 0,15 USD za minutu). Zavolat?",
    twilioOff: "Nejdřív vyplň údaje Twilio a ulož.", opened: "Otevřelo se nové okno, pokračuj v něm.",
    commsMissing: "Zprávy a volání (PR 10) zatím nejsou nainstalované.",
    restartAsk: "Nastavení je uložené. Jarvis ho načte až po restartu. Restartovat Jarvis teď?", restarted: "Jarvis se restartuje.",
    loraTask: "Naplánovaný trénink", loraTaskNone: "nenaplánováno", loraTaskNext: d => `další spuštění: ${d}`, loraSyncFail: "Naplánování se nepovedlo:",
  },
  en: {
    language: "Language", save: "Save", discard: "Discard", unsaved: n => `Unsaved changes: ${n}`, saved: "Saved. A backup is in configs/backups.",
    tagline: "your personal assistant", adminTitle: "Start as administrator", adminLabel: "Start Jarvis as administrator at sign-in",
    adminHelp: "The Task Scheduler task “ORION (spravce)”. PC control then has full access (services, drivers, registry; a restore point before changes) and the performance monitor can act. Windows asks once (UAC). Off: Jarvis starts without administrator rights.",
    adminOnConfirm: "Start Jarvis as administrator at sign-in? Windows asks for permission once (UAC).",
    adminOffConfirm: "Stop starting Jarvis as administrator? PC control then cannot reach services, drivers and the registry. Windows asks for permission once (UAC).",
    adminWorking: "Waiting for permission in Windows (UAC)…", adminFailed: "It did not work (permission not granted?).",
    adminWindowsOnly: "Windows only.", adminNoScript: "installer\\scripts\\admin-autostart-orion.ps1 is missing (install with the ORION installer).", restoreDefault: "After the game: default", restart: "Changes apply after Jarvis restarts.", restartNow: "Restart Jarvis", fixErrors: "Fix the highlighted fields.",
    auto: "Automatic", resolvedAs: "currently:", add: "Add", remove: "Remove", yes: "Yes", no: "No", cancel: "Cancel", ok: "OK",
    running: "running", stopped: "stopped", start: "Start", stop: "Stop", services: "Services", system: "Computer",
    cpu: "CPU", ram: "RAM", gpu: "GPU", disks: "Drives", budget: "Claude weekly limit", mode: "Mode",
    modeNone: "normal", spent: "used", of: "of", reset: "resets", tools: "Programs", found: "found", missing: "missing",
    signins: "Sign-ins", signedIn: "signed in", notSignedIn: "not signed in", notConfigured: "not set up", disabled: "off",
    login: "Sign in", relogin: "Sign in again", logout: "Sign out", checkApps: "Test connections", checking: "Testing…",
    loginOpened: "The sign-in opened in a new window. Click Refresh when done.", refresh: "Refresh",
    ollama: "Models in Ollama", ollamaOff: "Ollama is not running.", ollamaMissing: "Ollama is not installed (ollama.com).",
    pull: "Download", pulling: "Downloading…", recommended: "Recommended for your PC", use: "Use", loaded: "in memory",
    drives: "Drives for models", addAsModels: "Add model folder", ssd: "SSD", hdd: "HDD",
    pcLog: "What Jarvis did on the PC", undo: "Undo the last change", undoConfirm: "Undo the last change Jarvis made on the PC?",
    undoList: "Can be undone", nothing: "Nothing yet.", time: "Time", action: "Action", what: "What", result: "Result",
    tailscale: "Tailscale", tsMissing: "is not installed (tailscale.com/download)", tsOff: "not running", tsOn: "connected",
    password: "iPhone password", setPassword: "Set password", passwordSet: "A password is set.", noPassword: "No password yet.",
    newPassword: "New password (at least 8 characters)", passwordSaved: "Password saved. Every device must sign in again.",
    apiKey: "Key for PocketPal AI", newKey: "Create a new key", keyOnce: "Copy it now, you will not see it again:",
    keys: n => `Active keys: ${n}`, devices: n => `Signed-in devices: ${n}`, signOutAll: "Sign out all devices",
    signOutConfirm: "Sign out every device and delete all keys?", restartConnector: "Restart the iPhone connector after a change.",
    connectorUrl: "Connector address for the Claude app", webUrl: "Web app", remoteMissing: "The remote/ folder (iPhone PR) is not installed yet.",
    version: "Version", checkUpdates: "Check for updates", update: "Update", upToDate: "You have the latest version.",
    behind: n => `${n} new changes are available.`, backups: "Settings backups", restore: "Restore", restoreConfirm: "Restore this backup? The current settings are backed up first.",
    openFolder: "Open folder", autoCfg: "Set up for this PC", autoPreview: "Suggested changes for this hardware",
    autoNone: "Everything already fits this PC.", apply: "Apply", hw: (r, g, v) => `RAM ${r} GB · ${g || "no NVIDIA GPU"} ${v ? "(" + v + " GB)" : ""}`,
    welcome: name => `Welcome to ${name} Hub`, welcomeText: "Jarvis is installed and set up for this PC. You can change anything here. Next steps:",
    step1: "Check your subscriptions (AI and subscriptions).", step2: "Sign in to your apps (Apps and accounts).", step3: "Set up iPhone access.",
    step4: "Set your timetable and games (Modes).", gotIt: "Got it", paidOn: "Paid services are on.",
    warnings: "Warnings", error: "Error", jobDone: "Done", none: "—", startJarvis: "Start Jarvis", quit: "Close Hub",
    loadedFrom: "File", chooseDays: "Days", week: "Week", from: "From", to: "To", daily: "Daily", addRow: "Add row",
    name: "Name", value: "Value", category: { urgent: "Urgent", calendar: "Calendar", reminder: "Reminders", email: "E-mails",
      jarvis: "Finished tasks", system: "System", briefing: "Morning briefing", default: "Everything else" },
    modes: { normal: "Normal", game: "Game", school: "School", work: "Work", night: "Night" }, inherit: "(like everything else)",
    unsavedLeave: "You have unsaved changes. Discard them?", copy: "Copy", copied: "Copied.",
    facts: "What Jarvis remembers about you", noFacts: "Nothing yet. Jarvis learns from conversations (or say “remember that …”).",
    addFact: "Add", forget: "Forget", saveFacts: "Save profile", factsSaved: "Profile saved.",
    habits: "Habits (what you usually want and when)", noHabits: "None yet.", clearHabits: "Clear habits", clearHabitsConfirm: "Clear all recorded habits?",
    forgetAll: "Forget everything", forgetAllConfirm: "Really forget everything Jarvis remembers about you?",
    learn: "How the local model learns", stage: "Stage", checks: "Checks", accuracy: "Approved", trusted: "reliable", learning: "learning",
    examples: (a, n) => `Saved examples from the leading AI: ${a} (new since the last training: ${n})`,
    lora: "Fine-tuning the local model (LoRA)", loraNone: "Not done yet.", loraDone: (m, d, n) => `Model ${m}, ${n} examples, ${d}`,
    loraReady: "There are enough new examples, training is worth it.", loraNotReady: (n, m) => `Training needs ${m} new examples, now ${n}.`,
    loraStart: "Start training", loraConfirm: "Training runs 30–60 minutes on the GPU. Start it when you do not need the PC (no gaming). Start?",
    loraEarly: (n, m) => `Only ${n} of the recommended ${m} new examples. Start anyway?`, loraStarted: "Training started in a new window.",
    loraMissing: "finetune/train_lora.py is not installed yet.",
    lessons: "Lessons from mistakes", noLessons: "None yet. Jarvis writes one when it gets something wrong or you correct it.",
    memory: "Conversation memory", memorySearch: "Search conversations…", memoryCount: (m, t) => `${m} of ${t} conversations`,
    more: "Load more", del: "Delete", delAllMemory: "Delete all memory", delAllMemoryConfirm: "Delete every remembered conversation? This cannot be undone (only the last backup stays).",
    filter: "Filter…", you: "You", saveList: "Save",
    twilioCheck: "Check Twilio details (free)",
    commsTitle: "Setup and tests", pairTelegram: "Pair Telegram", setupCall: "Set up the call page",
    testMsg: "Send a test message", statusComms: "What is set up", briefingNow: "Show the morning briefing", twilioTest: "Real test call",
    twilioConfirm: "This calls your iPhone through Twilio. The call is paid (about 0.15 USD a minute). Call?",
    twilioOff: "First fill in the Twilio details and save.", opened: "A new window opened, continue there.",
    commsMissing: "Messages and calls (PR 10) are not installed yet.",
    restartAsk: "Settings saved. Jarvis reads them when it starts. Restart Jarvis now?", restarted: "Jarvis is restarting.",
    loraTask: "Scheduled training", loraTaskNone: "not scheduled", loraTaskNext: d => `next run: ${d}`, loraSyncFail: "Scheduling failed:",
  },
};

const S = { state: null, lang: "cs", section: "dashboard", draft: { main: {}, remote: {} }, errors: {}, timers: [] };
// Texts say "Jarvis" for the assistant; it is shown under the name chosen in settings (default ORION).
const DEFAULT_NAME = "ORION";
const assistantName = () => {
  const d = S.draft.main.assistant_name;
  return String((typeof d === "string" && d.trim()) || S.state?.assistant_name || DEFAULT_NAME).trim();
};
const named = v => typeof v === "string" ? v.replace(/\bJarvis\b/g, () => assistantName()) : v;
const t = (k, ...a) => { const v = (T[S.lang] || T.cs)[k]; return named(typeof v === "function" ? v(...a) : (v ?? k)); };
const L = obj => named((obj && typeof obj === "object") ? (obj[S.lang] ?? obj.cs ?? "") : (obj ?? ""));

// --- tiny DOM helper -------------------------------------------------------------------
function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else if (k === "value") el.value = v;
    else if (k === "checked") el.checked = !!v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) {
    if (kid === null || kid === undefined || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

function fill(el, ...kids) {
  el.replaceChildren(...kids.flat().filter(k => k !== null && k !== undefined && k !== false));
  return el;
}

// --- API ---------------------------------------------------------------------------------
async function api(path, body) {
  const opts = { headers: { "X-Hub-Token": TOKEN } };
  if (body !== undefined) { opts.method = "POST"; opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
  const r = await fetch(path, opts);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || r.statusText);
  return data;
}

function toast(msg, bad) {
  const el = document.getElementById("toast");
  el.textContent = msg; el.className = bad ? "bad" : ""; el.hidden = false;
  clearTimeout(toast.timer); toast.timer = setTimeout(() => { el.hidden = true; }, bad ? 7000 : 3500);
}

function dialog(body, buttons) {
  return new Promise(resolve => {
    const d = document.getElementById("dialog");
    const b = document.getElementById("dialog-body"); fill(b, ...[].concat(body).map(x => x instanceof Node ? x : h("p", {}, x)));
    const m = document.getElementById("dialog-buttons");
    fill(m, ...buttons.map(([label, value, cls]) => h("button", { value, class: cls || "" }, label)));
    d.onclose = () => resolve(d.returnValue);
    d.showModal();
  });
}
const confirmBox = async msg => (await dialog(msg, [[t("cancel"), "no", "ghost"], [t("yes"), "yes", "primary"]])) === "yes";

// --- values ------------------------------------------------------------------------------
const fid = f => `${f.file}:${f.key}`;
function current(f) {
  const d = S.draft[f.file];
  return Object.prototype.hasOwnProperty.call(d, f.key) ? d[f.key] : S.state.values[f.file][f.key];
}
function setDraft(f, v) {
  const orig = S.state.values[f.file][f.key];
  if (JSON.stringify(orig) === JSON.stringify(v)) delete S.draft[f.file][f.key];
  else S.draft[f.file][f.key] = v;
  delete S.errors[fid(f)];
  updateSavebar();
  if (f.key === "assistant_name") brand();  // the new name shows at once
  nav();
  const wrap = document.querySelector(`[data-field="${CSS.escape(fid(f))}"]`);
  if (wrap) { wrap.classList.toggle("dirty", f.key in S.draft[f.file]); wrap.classList.remove("invalid"); const e = wrap.querySelector(".err"); if (e) e.remove(); }
}
const dirtyCount = () => Object.keys(S.draft.main).length + Object.keys(S.draft.remote).length;
function updateSavebar() {
  const n = dirtyCount();
  document.getElementById("savebar").hidden = n === 0;
  document.getElementById("savebar-text").textContent = t("unsaved", n);
}

// --- field widgets -----------------------------------------------------------------------
function optLabel(o) { return S.lang === "en" ? (o.en ?? o.cs) : o.cs; }

function selectWidget(f, val, onChange, extraOptions) {
  const opts = [...(f.options || [])];
  for (const e of extraOptions || []) if (!opts.some(o => String(o.value) === String(e.value))) opts.push(e);
  if (val !== "" && val !== null && val !== undefined && val !== "auto" && !opts.some(o => String(o.value) === String(val)))
    opts.push({ value: val, cs: String(val), en: String(val) });
  const sel = h("select", { onchange: e => {
    const raw = e.target.value;
    const o = opts.find(x => String(x.value) === raw);
    onChange(raw === "auto" ? "auto" : (o ? o.value : raw));
  } });
  if (f.auto) sel.append(h("option", { value: "auto" }, t("auto")));
  for (const o of opts) sel.append(h("option", { value: String(o.value) }, optLabel(o)));
  sel.value = val === null || val === undefined ? "" : String(val);
  if (f.auto && (val === "auto" || val === null)) sel.value = "auto";
  return sel;
}

function listWidget(f, val, onChange, placeholder) {
  const items = Array.isArray(val) ? [...val] : [];
  const box = h("div", { class: "list-ed" });
  const draw = () => {
    fill(box, 
      ...items.map((it, i) => h("div", { class: "item" },
        h("input", { type: f.item === "date" ? "date" : "text", value: it, placeholder,
          oninput: e => { items[i] = e.target.value; onChange(items.filter(x => x !== "")); } }),
        h("button", { type: "button", class: "small ghost", title: t("remove"), onclick: () => { items.splice(i, 1); onChange([...items]); draw(); } }, "✕"))),
      h("button", { type: "button", class: "small", onclick: () => { items.push(""); draw(); box.querySelector(".item:last-of-type input")?.focus(); } }, "+ " + t("add")));
  };
  draw();
  return box;
}

// Apps closed for a game: "OneDrive.exe" or {name, restore: ask|auto|never, ...}; other keys are kept.
function appsWidget(f, val, onChange) {
  const rows = (Array.isArray(val) ? val : []).map(x => (x && typeof x === "object") ? { ...x } : { name: String(x ?? "") });
  const box = h("div", { class: "list-ed" });
  const emit = () => onChange(rows.filter(r => (r.name || "").trim()).map(r => {
    const o = { ...r, name: r.name.trim() };
    if (!o.restore) delete o.restore;
    return Object.keys(o).length === 1 ? o.name : o;
  }));
  const draw = () => {
    fill(box,
      ...rows.map((r, i) => h("div", { class: "item" },
        h("input", { type: "text", value: r.name || "", placeholder: "WINWORD.EXE", oninput: e => { r.name = e.target.value; emit(); } }),
        h("select", { onchange: e => { r.restore = e.target.value; emit(); } },
          h("option", { value: "" }, t("restoreDefault")),
          ...f.options.map(o => { const el = h("option", { value: o.value }, optLabel(o)); if (o.value === r.restore) el.selected = true; return el; })),
        h("button", { type: "button", class: "small ghost", title: t("remove"), onclick: () => { rows.splice(i, 1); emit(); draw(); } }, "✕"))),
      h("button", { type: "button", class: "small", onclick: () => { rows.push({ name: "", restore: "ask" }); draw(); box.querySelector(".item:last-of-type input")?.focus(); } }, "+ " + t("add")));
  };
  draw();
  return box;
}

function dictWidget(f, val, onChange) {
  const rows = Object.entries(val || {});
  const box = h("div", { class: "list-ed" });
  const emit = () => onChange(Object.fromEntries(rows.filter(r => r[0].trim())));
  const draw = () => {
    fill(box, 
      ...rows.map((r, i) => h("div", { class: "item" },
        h("input", { type: "text", value: r[0], placeholder: t("name"), oninput: e => { r[0] = e.target.value; emit(); } }),
        h("input", { type: "text", value: r[1], placeholder: t("value"), oninput: e => { r[1] = e.target.value; emit(); } }),
        h("button", { type: "button", class: "small ghost", onclick: () => { rows.splice(i, 1); emit(); draw(); } }, "✕"))),
      h("button", { type: "button", class: "small", onclick: () => { rows.push(["", ""]); draw(); } }, "+ " + t("add")));
  };
  draw();
  return box;
}

function multiWidget(f, val, onChange) {
  let sel = Array.isArray(val) ? [...val] : [];
  const box = h("div", { class: "chips" });
  const draw = () => fill(box, ...f.options.map(o => {
    const i = sel.indexOf(o.value);
    return h("span", { class: "chip" + (i >= 0 ? " on" : ""), onclick: () => {
      sel = i >= 0 ? sel.filter(x => x !== o.value) : [...sel, o.value]; onChange(sel); draw();
    } }, f.ordered && i >= 0 ? h("span", { class: "ord" }, i + 1 + ".") : null, optLabel(o));
  }));
  draw();
  return box;
}

function scheduleWidget(f, val, onChange) {
  const rows = (Array.isArray(val) ? val : []).map(r => ({ week: r.week || 1, days: [...(r.days || [])], from: r.from || "08:00", to: r.to || "14:00" }));
  const days = S.state.schema.days;
  const box = h("div");
  const emit = () => onChange(rows.map(r => ({ ...r, days: [...r.days] })));
  const draw = () => {
    const table = h("table", { class: "tt" }, h("tr", {}, h("th", {}, t("week")), h("th", {}, t("chooseDays")), h("th", {}, t("from")), h("th", {}, t("to")), h("th")));
    rows.forEach((r, i) => table.append(h("tr", {},
      h("td", {}, h("select", { onchange: e => { r.week = +e.target.value; emit(); } }, h("option", { value: "1" }, "1."), h("option", { value: "2" }, "2."))),
      h("td", {}, h("div", { class: "days" }, ...days.map(d => h("span", { class: "chip" + (r.days.includes(d[0]) ? " on" : ""), onclick: ev => {
        r.days = r.days.includes(d[0]) ? r.days.filter(x => x !== d[0]) : [...r.days, d[0]]; ev.target.classList.toggle("on"); emit();
      } }, S.lang === "en" ? d[2] : d[1])))),
      h("td", {}, h("input", { type: "time", value: r.from, onchange: e => { r.from = e.target.value; emit(); } })),
      h("td", {}, h("input", { type: "time", value: r.to, onchange: e => { r.to = e.target.value; emit(); } })),
      h("td", {}, h("button", { type: "button", class: "small ghost", onclick: () => { rows.splice(i, 1); emit(); draw(); } }, "✕")))));
    table.querySelectorAll("tr").forEach((tr, i) => { if (i > 0) tr.querySelector("select").value = String(rows[i - 1].week); });
    fill(box, table, h("button", { type: "button", class: "small", onclick: () => {
      rows.push({ week: 1, days: ["po"], from: "08:00", to: "14:00" }); emit(); draw(); } }, "+ " + t("addRow")));
  };
  draw();
  return box;
}

function nightlyWidget(f, val, onChange) {
  const rows = (Array.isArray(val) ? val : []).map(r => ({ days: r.days || "daily", from: r.from || "23:00", to: r.to || "07:00" }));
  const days = S.state.schema.days;
  const box = h("div");
  const emit = () => onChange(rows.map(r => ({ ...r })));
  const draw = () => fill(box, ...rows.map((r, i) => h("div", { class: "row", style: "margin-bottom:6px" },
    h("span", { class: "chip" + (r.days === "daily" ? " on" : ""), onclick: () => { r.days = r.days === "daily" ? ["po", "út", "st", "čt", "ne"] : "daily"; emit(); draw(); } }, t("daily")),
    r.days === "daily" ? null : h("div", { class: "chips" }, ...days.map(d => h("span", { class: "chip" + (r.days.includes(d[0]) ? " on" : ""), onclick: () => {
      r.days = r.days.includes(d[0]) ? r.days.filter(x => x !== d[0]) : [...r.days, d[0]]; emit(); draw(); } }, S.lang === "en" ? d[2] : d[1]))),
    h("input", { type: "time", value: r.from, onchange: e => { r.from = e.target.value; emit(); } }), "–",
    h("input", { type: "time", value: r.to, onchange: e => { r.to = e.target.value; emit(); } }),
    h("button", { type: "button", class: "small ghost", onclick: () => { rows.splice(i, 1); emit(); draw(); } }, "✕"))),
    h("button", { type: "button", class: "small", onclick: () => { rows.push({ days: "daily", from: "23:00", to: "07:00" }); emit(); draw(); } }, "+ " + t("addRow")));
  draw();
  return box;
}

function notifyWidget(f, val, onChange) {
  const routes = JSON.parse(JSON.stringify(val || {}));
  const modes = ["normal", "game", "school", "work", "night"];
  const table = h("table", { class: "notify" }, h("tr", {}, h("th"), ...modes.map(m => h("th", {}, t("modes")[m]))));
  for (const cat of f.categories) {
    table.append(h("tr", {}, h("td", {}, t("category")[cat]), ...modes.map(m => {
      const sel = h("select", { onchange: e => {
        routes[m] = routes[m] || {};
        if (e.target.value) routes[m][cat] = e.target.value; else delete routes[m][cat];
        onChange(JSON.parse(JSON.stringify(routes)));
      } });
      if (cat !== "default") sel.append(h("option", { value: "" }, t("inherit")));
      for (const o of f.options) sel.append(h("option", { value: o.value }, optLabel(o)));
      sel.value = (routes[m] || {})[cat] || (cat === "default" ? "pc" : "");
      return h("td", {}, sel);
    })));
  }
  return table;
}

function stagesWidget(f, val, onChange) {
  const isAuto = val === "auto" || val === null || typeof val !== "object";
  const map = isAuto ? {} : { ...val };
  const resolved = (S.state.resolved || {})[f.key];
  const box = h("div");
  const draw = () => {
    const auto = map.__auto !== undefined ? map.__auto : isAuto;
    const chk = h("input", { type: "checkbox", checked: auto, onchange: e => {
      map.__auto = e.target.checked;
      if (e.target.checked) onChange("auto");
      else { for (const s of f.stages) map[s[0]] = map[s[0]] || ((resolved || {})[s[0]] || "claude"); onChange(clean()); }
      draw(); } });
    const rows = auto ? [] : f.stages.map(s => {
      const sel = h("select", { onchange: e => { map[s[0]] = e.target.value; onChange(clean()); } },
        ...f.options.map(o => h("option", { value: o.value }, optLabel(o))));
      sel.value = map[s[0]] || "claude";
      return h("div", { class: "row", style: "margin-top:4px" }, h("span", { style: "min-width:170px" }, S.lang === "en" ? s[2] : s[1]), sel);
    });
    fill(box, h("label", { class: "row" }, chk, t("auto")), ...rows);
  };
  const clean = () => Object.fromEntries(Object.entries(map).filter(([k]) => k !== "__auto"));
  draw();
  return box;
}

function widget(f, val, onChange) {
  switch (f.type) {
    case "bool": return h("label", { class: "switch" }, h("input", { type: "checkbox", checked: !!val, onchange: async e => {
      const want = e.target.checked;
      const c = f.confirm_on;
      if (c && want && !c.value && !(await confirmBox(L(c)))) { e.target.checked = false; return; }
      onChange(want);
    } }), h("span"));
    case "select": {
      const extra = f.source === "ollama" ? (S.ollamaModels || []).map(m => ({ value: m, cs: m, en: m })) : [];
      const sel = selectWidget(f, val, async v => {
        const c = f.confirm_on;
        if (c && c.value === v && !(await confirmBox(L(c)))) { sel.value = String(current(f)); return; }
        onChange(v);
      }, extra);
      if (!f.free) return sel;
      const other = h("input", { type: "text", placeholder: S.lang === "en" ? "other…" : "vlastní…", style: "max-width:200px", onchange: e => { if (e.target.value.trim()) onChange(e.target.value.trim()); } });
      return h("div", { class: "row" }, sel, other);
    }
    case "multiselect": return multiWidget(f, val, onChange);
    case "int": case "float": {
      if (f.auto) {
        const isAuto = val === "auto" || val === null;
        const num = h("input", { type: "number", value: isAuto ? "" : val, step: f.step || (f.type === "int" ? 1 : "any"), min: f.min, max: f.max,
          disabled: isAuto, oninput: e => onChange(e.target.value === "" ? "auto" : e.target.value) });
        const box = h("input", { type: "checkbox", checked: isAuto, onchange: e => { num.disabled = e.target.checked; onChange(e.target.checked ? "auto" : (num.value || f.min || 0)); } });
        return h("div", { class: "row" }, h("label", { class: "row" }, box, t("auto")), num);
      }
      return h("input", { type: "number", value: val ?? "", step: f.step || (f.type === "int" ? 1 : "any"), min: f.min, max: f.max,
        oninput: e => onChange(e.target.value) });
    }
    case "secret": {
      const inp = h("input", { type: "password", value: (f.placeholder_values || []).includes(val) ? "" : (val ?? ""), autocomplete: "off",
        oninput: e => onChange(e.target.value) });
      return h("div", { class: "row" }, inp, h("button", { type: "button", class: "small ghost", onclick: () => { inp.type = inp.type === "password" ? "text" : "password"; } }, "👁"));
    }
    case "date": return h("input", { type: "date", value: val || "", onchange: e => onChange(e.target.value) });
    case "time": return h("input", { type: "time", value: val || "", onchange: e => onChange(e.target.value) });
    case "list": case "paths": return listWidget(f, val, onChange, f.type === "paths" ? "D:\\jarvis-models" : (f.exe ? "hra.exe" : ""));
    case "dict": return dictWidget(f, val, onChange);
    case "apps": return appsWidget(f, val, onChange);
    case "schedule": return scheduleWidget(f, val, onChange);
    case "nightly": return nightlyWidget(f, val, onChange);
    case "notify": return notifyWidget(f, val, onChange);
    case "stages": return stagesWidget(f, val, onChange);
    default:
      return h("input", { type: "text", value: (f.placeholder_values || []).includes(val) ? "" : (val ?? ""), oninput: e => onChange(e.target.value) });
  }
}

function resolvedText(f, v) {
  if (v && typeof v === "object") return Object.entries(v).map(([k, x]) => `${k}: ${x}`).join(", ");
  const o = (f.options || []).find(x => String(x.value) === String(v));
  return o ? optLabel(o) : String(v);
}

function fieldRow(f) {
  const val = current(f);
  const resolved = S.state.resolved || {};
  const id = fid(f);
  const wide = ["notify", "schedule"].includes(f.type) ? " wide" : "";
  const wrap = h("div", { class: "field" + wide + (f.key in S.draft[f.file] ? " dirty" : "") + (S.errors[id] ? " invalid" : ""), "data-field": id },
    h("label", {}, L(f.label)),
    h("div", {}, widget(f, val, v => setDraft(f, v)),
      f.auto && (val === "auto" || val === null) && resolved[f.key] !== undefined && resolved[f.key] !== null
        ? h("div", { class: "resolved" }, t("resolvedAs") + " ", h("b", {}, resolvedText(f, resolved[f.key])))
        : null,
      L(f.help) ? h("div", { class: "help" }, L(f.help)) : null,
      S.errors[id] ? h("div", { class: "err" }, L(S.errors[id])) : null));
  return wrap;
}

function groupCard(g) {
  const fields = g.fields.filter(f => f.file !== "remote" || S.state.remote_available);
  if (!fields.length) return null;
  return h("div", { class: "card" }, h("h2", {}, L(g.title)), L(g.help) ? h("p", { class: "help" }, L(g.help)) : null, ...fields.map(fieldRow));
}

// --- sections --------------------------------------------------------------------------------
function nav() {
  const n = document.getElementById("nav");
  fill(n, ...S.state.schema.sections.map(s => {
    const dirty = s.groups.some(g => g.fields.some(f => f.key in S.draft[f.file]));
    return h("a", { class: s.id === S.section ? "active" : "", onclick: () => go(s.id) },
      h("span", { class: "ic" }, s.icon), h("span", { class: "tx" }, L(s.title)), dirty ? h("span", { class: "dot" }) : null);
  }));
}

function go(id) {
  if (id !== S.section) S.enter = true;  // the page slides in only when the section changes
  S.section = id;
  render();
  document.getElementById("main").scrollTop = 0;
}

function render() {
  S.timers.forEach(clearInterval); S.timers = [];
  nav();
  document.documentElement.lang = S.lang;
  document.querySelectorAll("[data-t]").forEach(el => { el.textContent = t(el.dataset.t); });
  document.getElementById("save").textContent = t("save");
  document.getElementById("discard").textContent = t("discard");
  brand();
  updateSavebar();
  const s = S.state.schema.sections.find(x => x.id === S.section);
  const c = document.getElementById("content");
  const head = [h("h1", {}, L(s.title))];
  if (S.state.warnings?.length && ["dashboard", "ai", "apps", "online"].includes(s.id))
    head.push(h("ul", { class: "warns" }, ...S.state.warnings.map(w => h("li", {}, L(w)))));
  const sp = s.special && SPECIAL[s.special] ? SPECIAL[s.special]() : [];
  const top = Array.isArray(sp) ? sp : (sp.top || []);
  const bottom = Array.isArray(sp) ? [] : (sp.bottom || []);
  fill(c, ...head, ...top, ...s.groups.map(groupCard).filter(Boolean), ...bottom);
  if (S.enter) {
    S.enter = false;
    [...c.children].forEach((el, i) => el.style.setProperty("--i", Math.min(i, 12)));
    c.classList.remove("enter"); void c.offsetWidth; c.classList.add("enter");
  }
}

function brand() {
  const name = assistantName();
  document.getElementById("brand-name").textContent = name;
  document.title = `${name} Hub`;
  // The ORION tagline only fits the ORION name; another name gets a neutral one.
  document.getElementById("brand-tag").textContent = /^orion$/i.test(name.replace(/\./g, "")) ? "the intelligence behind everything" : t("tagline");
  const intro = document.getElementById("intro-name");
  if (intro) intro.textContent = name;
  const sub = document.querySelector(".intro-sub");
  if (sub) sub.hidden = !/^orion$/i.test(name.replace(/\./g, ""));
}

// Special panels: return {top: [...], bottom: [...]} or an array (top).
const SPECIAL = {};

function badge(ok, yes, no, warn) { return h("span", { class: "badge " + (ok ? "ok" : (warn ? "warn" : "bad")) }, ok ? yes : no); }
function meter(pct, plain) { const p = Math.max(0, Math.min(100, pct || 0)); return h("div", { class: "meter" + (plain ? "" : p > 90 ? " full" : p > 75 ? " hot" : "") }, h("div", { style: `width:${p}%` })); }
const SLOT_CS = { weekday: "všední den", weekend: "víkend", morning: "ráno", afternoon: "odpoledne", evening: "večer", night: "noc" };
const slotName = s => S.lang === "en" ? s : s.split(" ").map(w => SLOT_CS[w] || w).join(" ");
function stageName(id) { const f = findField("routing.lead_stages") || {}; const all = [...(findField("routing.advise_stages")?.options || []), ...(f.options || [])];
  const o = all.find(x => x.value === id); return o ? optLabel(o) : id; }
// Round HUD gauge (SVG ring). The same node is kept per id, so a new value glides to its place.
const GAUGES = {};
function gauge(id, pct, value, label) {
  const NS = "http://www.w3.org/2000/svg", C = 2 * Math.PI * 42;
  let g = GAUGES[id];
  if (!g) {
    const svg = document.createElementNS(NS, "svg"); svg.setAttribute("viewBox", "0 0 100 100");
    const mk = (cls, r) => { const c = document.createElementNS(NS, "circle"); c.setAttribute("cx", 50); c.setAttribute("cy", 50); c.setAttribute("r", r); c.setAttribute("class", cls); svg.append(c); return c; };
    mk("g-ticks", 48); mk("g-track", 42); const bar = mk("g-bar", 42); mk("g-inner", 34);
    bar.style.strokeDasharray = `${C} ${C}`; bar.style.strokeDashoffset = C;
    const val = h("div", { class: "g-val" }), lab = h("div", { class: "g-lab" });
    g = GAUGES[id] = { el: h("div", { class: "gauge" }, svg, h("div", { class: "g-txt" }, val, lab)), bar, val, lab };
  }
  const p = Math.max(0, Math.min(100, Number(pct) || 0));
  requestAnimationFrame(() => { g.bar.style.strokeDashoffset = C * (1 - p / 100); });
  g.el.classList.toggle("hot", p > 75 && p <= 90); g.el.classList.toggle("full", p > 90);
  g.val.textContent = value; g.lab.textContent = label;
  return g.el;
}

function every(ms, fn) { fn(); S.timers.push(setInterval(fn, ms)); }

SPECIAL.dashboard = () => {
  const out = [];
  if (FIRST_RUN && !localStorage.getItem("hub-welcome-done")) {
    const card = h("div", { class: "card" }, h("h2", {}, t("welcome", assistantName())), h("p", {}, t("welcomeText")),
      h("ol", {}, h("li", {}, t("step1")), h("li", {}, t("step2")), h("li", {}, t("step3")), h("li", {}, t("step4"))),
      h("button", { class: "primary", onclick: () => { localStorage.setItem("hub-welcome-done", "1"); card.remove(); } }, t("gotIt")));
    out.push(card);
  }
  const svc = h("div", { class: "card" }, h("h2", {}, t("services")), h("div", { class: "muted" }, "…"));
  const sys = h("div", { class: "card" }, h("h2", {}, t("system")), h("div", { class: "muted" }, "…"));
  const bud = h("div", { class: "card" }, h("h2", {}, t("budget")), h("div", { class: "muted" }, "…"));
  const sig = h("div", { class: "card" }, h("h2", {}, t("signins")), h("div", { class: "muted" }, "…"));
  out.push(h("div", { class: "grid" }, svc, sys, bud, sig));
  every(4000, async () => {
    let st; try { st = await api("/api/status"); } catch (e) { return; }
    fill(svc, h("h2", {}, t("services")), ...st.services.map(s => h("div", { class: "svc" },
      h("span", { class: "name" }, L(s.name), s.detail ? h("div", { class: "muted" }, s.detail) : null),
      badge(s.running, t("running"), t("stopped"), true),
      s.running && s.id !== "ollama" ? h("button", { class: "small", onclick: () => service(s.id, "stop") }, t("stop"))
        : (!s.running && s.startable ? h("button", { class: "small", onclick: () => service(s.id, "start") }, t("start")) : null))));
    const y = st.system;
    const kids = [h("h2", {}, t("system"))], rings = [];
    if (y.cpu !== undefined) rings.push(gauge("cpu", y.cpu, `${Math.round(y.cpu)}%`, t("cpu")),
      gauge("ram", y.ram_percent, `${y.ram_used_gb}`, `${t("ram")} / ${y.ram_total_gb} GB`));
    (y.gpus || []).forEach((g, i) => rings.push(gauge("gpu" + i, g.vram_total_gb ? 100 * g.vram_used_gb / g.vram_total_gb : 0,
      `${g.vram_used_gb}`, `VRAM / ${g.vram_total_gb} GB`)));
    if (rings.length) kids.push(h("div", { class: "gauges" }, ...rings));
    for (const g of y.gpus || []) kids.push(h("div", { class: "readout" }, `${t("gpu")}: ${g.name} · ${g.util ?? "?"} %${g.temp ? ` · ${g.temp} °C` : ""}`));
    for (const d of y.drives || []) kids.push(h("div", { class: "readout drive" }, h("span", {}, d.mount),
      meter(d.total_gb ? 100 * (d.total_gb - d.free_gb) / d.total_gb : 0), h("span", { class: "muted" }, `${d.free_gb} / ${d.total_gb} GB`)));
    fill(sys, ...kids);
    const core = st.services.find(s => s.id === "jarvis");
    const hs = document.getElementById("hud-status");
    if (hs && core) { hs.textContent = `${assistantName()} · ${core.running ? "ONLINE" : "OFFLINE"}`; hs.parentNode.classList.toggle("off", !core.running); }
    const b = st.budget || {};
    fill(bud, h("h2", {}, t("budget")),
      b.enabled === false ? h("span", { class: "badge off" }, t("disabled")) :
        h("div", {}, h("div", { class: "gauges" }, gauge("budget", b.percent, `${b.percent ?? 0}%`, "Claude")),
          b.weekly ? h("div", { class: "muted" }, `$${b.spent ?? 0} ${t("of")} $${b.weekly} · ${t("spent")}`) : h("div", { class: "muted" }, t("none")),
          b.week_reset ? h("div", { class: "muted" }, `${t("reset")}: ${new Date(b.week_reset).toLocaleString(S.lang)}`) : null),
      h("div", { style: "margin-top:12px" }, `${t("mode")}: `, h("b", {}, st.mode ? (t("modes")[st.mode.mode] || st.mode.mode) : t("modeNone"))));
  });
  loadSignins(sig, true);
  return out;
};

async function service(id, action) {
  try { await api("/api/service", { id, action }); toast(action === "start" ? "▶ " + id : "■ " + id); }
  catch (e) { toast(e.message, true); }
}

async function loadSignins(card, compact) {
  let r; try { r = await api("/api/signins"); } catch (e) { return; }
  const rows = r.items.map(s => {
    let b;
    if (!s.enabled && !["claude", "chatgpt"].includes(s.id)) b = h("span", { class: "badge off" }, t("disabled"));
    else if (!s.configured) b = h("span", { class: "badge warn" }, t("notConfigured"));
    else b = badge(s.signed_in, t("signedIn"), t("notSignedIn"));
    const btns = compact ? [] : [
      s.configured && (s.enabled || ["claude", "chatgpt"].includes(s.id)) ? h("button", { class: "small", onclick: async () => {
        try { await api("/api/login", { service: s.id }); toast(t("loginOpened")); } catch (e) { toast(e.message, true); } } }, s.signed_in ? t("relogin") : t("login")) : null,
      s.signed_in && !["claude", "chatgpt"].includes(s.id) ? h("button", { class: "small ghost danger", onclick: async () => {
        if (!(await confirmBox(`${t("logout")} ${s.name}?`))) return;
        try { await api("/api/logout", { service: s.id }); loadSignins(card, compact); } catch (e) { toast(e.message, true); } } }, t("logout")) : null];
    return h("div", { class: "svc" }, h("span", { class: "name" }, s.name,
      !compact && !s.configured && L(s.need) ? h("div", { class: "muted" }, L(s.need)) : null,
      !compact && s.since ? h("div", { class: "muted" }, s.since.replace("T", " ")) : null), b, ...btns);
  });
  const out = h("pre", { class: "out", hidden: true });
  fill(card, ...[h("h2", {}, t("signins")), ...rows, compact ? null : h("div", { class: "row", style: "margin-top:12px" },
    h("button", { onclick: () => loadSignins(card, compact) }, t("refresh")),
    h("button", { onclick: async () => { out.hidden = false; out.textContent = t("checking"); try { await api("/api/check-apps", {}); pollJob("check-apps", out); } catch (e) { out.textContent = e.message; } } }, t("checkApps"))), out].filter(Boolean));
}

function pollJob(name, out, done) {
  const id = setInterval(async () => {
    try {
      const j = await api("/api/job?name=" + encodeURIComponent(name));
      if (!j.running) { clearInterval(id); out.textContent = j.output || t("jobDone"); done && done(j); }
    } catch (e) { clearInterval(id); out.textContent = e.message; }
  }, 1500);
  S.timers.push(id);
}

SPECIAL.ai = () => {
  const card = h("div", { class: "card" }, h("h2", {}, t("signins")));
  loadSignins(card, false).then(() => {
    // only Claude Code and ChatGPT here
    card.querySelectorAll(".svc").forEach(el => { const n = el.querySelector(".name").firstChild.textContent; if (!/Claude|ChatGPT/.test(n)) el.remove(); });
  });
  return { top: [], bottom: [card] };
};

SPECIAL.apps = () => {
  const card = h("div", { class: "card" }, h("h2", {}, t("signins")));
  loadSignins(card, false);
  return { top: [card] };
};

SPECIAL.models = () => {
  const card = h("div", { class: "card" }, h("h2", {}, t("ollama")), h("div", { class: "muted" }, "…"));
  const drives = h("div", { class: "card" }, h("h2", {}, t("drives")), h("div", { class: "muted" }, "…"));
  (async () => {
    let o; try { o = await api("/api/ollama"); } catch (e) { return; }
    const rec = o.vram_gb >= 20 ? "qwen3:32b" : o.vram_gb >= 12 ? "qwen3:14b" : o.vram_gb >= 7 ? "qwen3:8b" : o.vram_gb >= 5 ? "qwen3:4b" : (o.ram_gb >= 16 ? "qwen3:4b" : "qwen3:1.7b");
    const out = h("pre", { class: "out", hidden: true });
    const kids = [h("h2", {}, t("ollama"))];
    if (!o.installed) kids.push(h("p", { class: "muted" }, t("ollamaMissing")));
    else if (!o.running) kids.push(h("p", {}, t("ollamaOff"), " ", h("button", { class: "small", onclick: () => service("ollama", "start") }, t("start"))));
    kids.push(h("table", {}, ...o.models.map(m => h("tr", {}, h("td", {}, m.name), h("td", { class: "muted" }, `${m.size_gb} GB`),
      h("td", {}, o.loaded.includes(m.name) ? h("span", { class: "badge ok" }, t("loaded")) : null),
      h("td", {}, h("button", { class: "small", onclick: () => { const f = findField("local.model"); setDraft(f, m.name); render(); } }, t("use")))))));
    kids.push(h("p", {}, `${t("recommended")}: `, h("b", {}, rec), " ",
      o.models.some(m => m.name === rec) || !o.installed ? null : h("button", { class: "small", disabled: !o.running, onclick: async () => {
        out.hidden = false; out.textContent = t("pulling");
        try { await api("/api/pull", { name: rec }); pollJob("pull", out, () => SPECIAL_REFRESH()); } catch (e) { out.textContent = e.message; } } }, t("pull") + " " + rec)), out);
    S.ollamaModels = o.models.map(m => m.name);
    fill(card, ...kids);
  })();
  (async () => {
    let d; try { d = await api("/api/drives"); } catch (e) { return; }
    fill(drives, h("h2", {}, t("drives")), h("table", {}, ...d.drives.map(x => h("tr", {},
      h("td", {}, x.mount), h("td", {}, x.kind ? h("span", { class: "badge " + (x.kind === "SSD" ? "ok" : "warn") }, x.kind) : null),
      h("td", { class: "muted" }, `${x.free_gb} / ${x.total_gb} GB`),
      h("td", {}, h("button", { class: "small", onclick: () => {
        const f = findField("models_dirs"); const cur = [...(current(f) || [])];
        const p = (x.mount.endsWith("\\") || x.mount.endsWith("/") ? x.mount : x.mount + "/") + "jarvis-models";
        if (!cur.includes(p)) { if (x.kind === "SSD") cur.unshift(p); else cur.push(p); }
        setDraft(f, cur); render(); } }, t("addAsModels")))))));
  })();
  return { top: [card], bottom: [drives] };
};
const SPECIAL_REFRESH = () => render();
function findField(key, file = "main") { for (const s of S.state.schema.sections) for (const g of s.groups) for (const f of g.fields) if (f.key === key && f.file === file) return f; }

SPECIAL.pc = () => {
  const card = h("div", { class: "card" }, h("h2", {}, t("pcLog")));
  const draw = async () => {
    let r; try { r = await api("/api/pc/log?count=60"); } catch (e) { return; }
    fill(card, h("h2", {}, t("pcLog")),
      h("div", { class: "row", style: "margin-bottom:12px" },
        h("button", { class: "primary", disabled: !r.undo.length, onclick: async () => {
          if (!(await confirmBox(t("undoConfirm")))) return;
          try { const x = await api("/api/pc/undo", {}); toast(x.message); draw(); } catch (e) { toast(e.message, true); } } }, "↶ " + t("undo")),
        h("span", { class: "muted" }, `${t("undoList")}: ${r.undo.length}`),
        h("button", { class: "ghost", onclick: () => api("/api/open", { which: "pc_data" }).catch(e => toast(e.message, true)) }, t("openFolder"))),
      r.entries.length ? h("table", {}, h("tr", {}, h("th", {}, t("time")), h("th", {}, t("action")), h("th", {}, t("what")), h("th", {}, t("result"))),
        ...r.entries.map(e => h("tr", {}, h("td", { class: "muted" }, (e.time || "").replace("T", " ")), h("td", {}, e.action || ""),
          h("td", {}, e.summary || e.request || ""), h("td", {}, h("span", { class: "badge " + (/done|ok|undone/.test(e.status || "") ? "ok" : /refus|fail|error/.test(e.status || "") ? "bad" : "off") }, e.status || "")))))
        : h("p", { class: "muted" }, t("nothing")));
  };
  draw();
  return { top: [adminCard()], bottom: [card] };
};

// Start as administrator at sign-in: the installer's Task Scheduler task "ORION (spravce)".
function adminCard() {
  const card = h("div", { class: "card" }, h("h2", {}, t("adminTitle")));
  const out = h("pre", { class: "out", hidden: true });
  const draw = async () => {
    let r; try { r = await api("/api/admin-autostart"); } catch (e) { return; }
    const sw = h("input", { type: "checkbox", checked: r.enabled, disabled: !r.supported || !r.script || r.running,
      onchange: async e => {
        const want = e.target.checked;
        if (!(await confirmBox(want ? t("adminOnConfirm") : t("adminOffConfirm")))) { e.target.checked = !want; return; }
        out.hidden = false; out.textContent = t("adminWorking");
        try { await api("/api/admin-autostart", { enabled: want }); pollJob("admin-autostart", out, j => { if (j.code === 0) out.hidden = true; else out.textContent = (j.output || "") + "\n" + t("adminFailed"); draw(); }); }
        catch (err) { out.textContent = err.message; e.target.checked = !want; }
      } });
    fill(card, h("h2", {}, t("adminTitle")),
      h("div", { class: "field" }, h("label", {}, t("adminLabel")),
        h("div", {}, h("label", { class: "switch" }, sw, h("span")),
          h("div", { class: "help" }, !r.supported ? t("adminWindowsOnly") : !r.script ? t("adminNoScript") : t("adminHelp")))),
      out);
  };
  draw();
  return card;
}

SPECIAL.iphone = () => {
  const card = h("div", { class: "card" }, h("h2", {}, "iPhone"));
  const draw = async () => {
    let r; try { r = await api("/api/remote"); } catch (e) { return; }
    if (!r.available) { fill(card, h("h2", {}, "iPhone"), h("p", { class: "muted" }, t("remoteMissing"))); return; }
    const ts = r.tailscale;
    const pw = h("input", { type: "password", placeholder: t("newPassword"), autocomplete: "new-password" });
    const keyBox = h("div");
    const url = (r.public_url && !/REPLACE-ME/.test(r.public_url)) ? r.public_url.replace(/\/$/, "") : null;
    fill(card, h("h2", {}, "iPhone"),
      h("div", { class: "svc" }, h("span", { class: "name" }, t("tailscale"), ts.name ? h("div", { class: "muted" }, ts.name) : null),
        !ts.installed ? h("span", { class: "badge bad" }, t("tsMissing")) : badge(ts.running, t("tsOn"), t("tsOff"), true)),
      url ? h("div", { class: "svc" }, h("span", { class: "name" }, t("connectorUrl")), h("span", { class: "key" }, url + "/mcp")) : null,
      url ? h("div", { class: "svc" }, h("span", { class: "name" }, t("webUrl")), h("span", { class: "key" }, url + "/app/")) : null,
      h("div", { class: "svc" }, h("span", { class: "name" }, t("password"), h("div", { class: "muted" }, r.state.has_password ? t("passwordSet") : t("noPassword"))),
        pw, h("button", { onclick: async () => {
          if ((pw.value || "").length < 8) { toast(t("newPassword"), true); return; }
          try { await api("/api/remote/password", { password: pw.value }); pw.value = ""; toast(t("passwordSaved")); draw(); } catch (e) { toast(e.message, true); } } }, t("setPassword"))),
      h("div", { class: "svc" }, h("span", { class: "name" }, t("apiKey"), h("div", { class: "muted" }, t("keys", r.state.api_keys))),
        h("button", { onclick: async () => {
          try {
            const k = await api("/api/remote/apikey", { name: "PocketPal" });
            fill(keyBox, h("p", {}, t("keyOnce")), h("div", { class: "key" }, k.key),
              h("button", { class: "small", onclick: () => navigator.clipboard.writeText(k.key).then(() => toast(t("copied"))) }, t("copy")));
          } catch (e) { toast(e.message, true); } } }, t("newKey"))),
      keyBox,
      h("div", { class: "svc" }, h("span", { class: "name" }, t("devices", r.state.devices)),
        h("button", { onclick: () => run("twilio-check") }, t("twilioCheck")),
      h("button", { class: "danger", onclick: async () => {
          if (!(await confirmBox(t("signOutConfirm")))) return;
          try { await api("/api/remote/signout", {}); draw(); } catch (e) { toast(e.message, true); } } }, t("signOutAll"))),
      h("p", { class: "muted" }, t("restartConnector"), " ", h("button", { class: "small", onclick: () => service("remote", "start") }, t("start"))));
  };
  draw();
  return { top: [card] };
};

// An editable list of profile texts (facts or lessons) with a filter.
function textListCard(card, title, entries, empty, kind, reload, extra) {
  const items = entries.map(f => f.text);
  let filter = "";
  const list = h("div", { class: "list-ed" });
  const draw = () => fill(list, ...items.map((txt, i) => (filter && !txt.toLowerCase().includes(filter)) ? null : h("div", { class: "item" },
    h("input", { type: "text", value: txt, maxlength: 300, oninput: e => { items[i] = e.target.value; } }),
    h("button", { type: "button", class: "small ghost danger", onclick: () => { items.splice(i, 1); draw(); } }, t("forget")))),
    h("button", { type: "button", class: "small", onclick: () => { filter = ""; search.value = ""; items.push(""); draw(); list.querySelector(".item:last-of-type input")?.focus(); } }, "+ " + t("addFact")));
  const search = h("input", { type: "text", placeholder: t("filter"), style: "max-width:260px", oninput: e => { filter = e.target.value.trim().toLowerCase(); draw(); } });
  draw();
  const save = async body => { try { await api("/api/profile", body); toast(t("factsSaved")); reload(); } catch (e) { toast(e.message, true); } };
  fill(card, h("h2", {}, `${title} (${entries.length})`), ...(extra || []),
    entries.length > 8 ? h("div", { style: "margin-bottom:8px" }, search) : null,
    entries.length ? null : h("p", { class: "muted" }, empty), list,
    h("div", { class: "row", style: "margin-top:10px" },
      h("button", { class: "primary", onclick: () => save({ [kind]: items.filter(x => x.trim()) }) }, t("saveList")),
      entries.length ? h("button", { class: "ghost danger", onclick: async () => { if (await confirmBox(t("forgetAllConfirm"))) save({ [kind]: [] }); } }, t("forgetAll")) : null));
}

function memoryCard(card) {
  let q = "", offset = 0, items = [];
  const search = h("input", { type: "text", placeholder: t("memorySearch"), style: "max-width:360px" });
  const body = h("div");
  const load = async (append) => {
    let r; try { r = await api(`/api/memory?q=${encodeURIComponent(q)}&offset=${offset}&limit=30`); } catch (e) { toast(e.message, true); return; }
    items = append ? items.concat(r.items) : r.items;
    fill(body, h("p", { class: "muted" }, t("memoryCount", r.matches, r.total)),
      items.length ? h("table", {}, ...items.map(m => h("tr", {},
        h("td", { class: "muted", style: "white-space:nowrap" }, m.time || ""),
        h("td", {}, h("div", {}, h("b", {}, t("you") + ": "), m.question), h("div", { class: "muted" }, String(m.answer).slice(0, 400))),
        h("td", {}, h("button", { class: "small ghost danger", onclick: async () => {
          try { await api("/api/memory/delete", { items: [{ i: m.i, time: m.time }] }); offset = 0; load(false); } catch (e) { toast(e.message, true); } } }, t("del"))))))
        : h("p", { class: "muted" }, t("nothing")),
      items.length < r.matches ? h("button", { class: "small", onclick: () => { offset = items.length; load(true); } }, t("more")) : null,
      r.total ? h("div", { style: "margin-top:10px" }, h("button", { class: "ghost danger", onclick: async () => {
        if (!(await confirmBox(t("delAllMemoryConfirm")))) return;
        try { await api("/api/memory/delete", { all: true }); offset = 0; load(false); } catch (e) { toast(e.message, true); } } }, t("delAllMemory"))) : null);
  };
  let timer;
  search.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => { q = search.value; offset = 0; load(false); }, 300); });
  fill(card, h("h2", {}, t("memory")), h("div", { style: "margin-bottom:8px" }, search), body);
  load(false);
}

SPECIAL.profile = () => {
  const facts = h("div", { class: "card" }, h("h2", {}, t("facts")));
  const lessons = h("div", { class: "card" }, h("h2", {}, t("lessons")));
  const habits = h("div", { class: "card" }, h("h2", {}, t("habits")));
  const memory = h("div", { class: "card" }, h("h2", {}, t("memory")));
  const learn = h("div", { class: "card" }, h("h2", {}, t("learn")));
  const lora = h("div", { class: "card" }, h("h2", {}, t("lora")));
  const load = async () => {
    let r; try { r = await api("/api/profile"); } catch (e) { toast(e.message, true); return; }
    const p = r.profile, l = r.learning;
    textListCard(facts, t("facts"), p.facts, t("noFacts"), "facts", load);
    textListCard(lessons, t("lessons"), p.lessons, t("noLessons"), "lessons", load);
    const saveHabits = async () => { try { await api("/api/profile", { clear_habits: true }); toast(t("factsSaved")); load(); } catch (e) { toast(e.message, true); } };
    fill(habits, h("h2", {}, t("habits")),
      p.habits.length ? h("table", {}, ...p.habits.map(x => h("tr", {}, h("td", {}, slotName(x.slot)), h("td", {}, x.topic), h("td", { class: "muted" }, `${x.count}×`),
        h("td", {}, x.habit ? h("span", { class: "badge ok" }, "✓") : null))))
        : h("p", { class: "muted" }, t("noHabits")),
      p.habits.length ? h("button", { class: "ghost danger", style: "margin-top:10px", onclick: async () => { if (await confirmBox(t("clearHabitsConfirm"))) saveHabits(); } }, t("clearHabits")) : null);
    fill(learn, h("h2", {}, t("learn")),
      l.stages.length ? h("table", {}, h("tr", {}, h("th", {}, t("stage")), h("th", {}, t("checks")), h("th", {}, t("accuracy")), h("th")),
        ...l.stages.map(s => h("tr", {}, h("td", {}, stageName(s.stage)), h("td", {}, s.reviewed), h("td", {}, `${Math.round(s.accuracy * 100)} %`, meter(s.accuracy * 100, true)),
          h("td", {}, s.trusted ? h("span", { class: "badge ok" }, t("trusted")) : h("span", { class: "badge warn" }, t("learning"))))))
        : h("p", { class: "muted" }, t("nothing")),
      h("p", {}, t("examples", l.examples, l.new_examples)));
    const pct = Math.min(100, 100 * l.new_examples / l.lora_min_new);
    fill(lora, h("h2", {}, t("lora")),
      h("p", {}, l.lora ? t("loraDone", l.lora.model, (l.lora.trained_at || "").replace("T", " "), l.lora.examples) : t("loraNone")),
      h("div", {}, l.lora_ready ? t("loraReady") : t("loraNotReady", l.new_examples, l.lora_min_new)), meter(pct, true),
      l.lora_available ? h("button", { class: l.lora_ready ? "primary" : "", style: "margin-top:10px", onclick: async () => {
        if (!l.lora_ready && !(await confirmBox(t("loraEarly", l.new_examples, l.lora_min_new)))) return;
        if (!(await confirmBox(t("loraConfirm")))) return;
        try { await api("/api/lora", {}); toast(t("loraStarted")); } catch (e) { toast(e.message, true); } } }, t("loraStart"))
        : h("p", { class: "muted" }, t("loraMissing")));
  };
  load();
  memoryCard(memory);
  (async () => {
    try {
      const st = await api("/api/lora");
      if (!st.supported) return;
      lora.append(h("p", { class: "muted" }, `${t("loraTask")}: `, st.exists ? t("loraTaskNext", st.next_run || "?") : t("loraTaskNone")));
    } catch (e) { /* not on Windows */ }
  })();
  return { top: [facts, lessons, memory, habits], bottom: [learn, lora] };
};

SPECIAL.comms = () => {
  const out = h("pre", { class: "out", hidden: true });
  const run = async (cmd) => {
    try {
      const r = await api("/api/comms", { cmd });
      if (r.running === false) { out.hidden = false; out.textContent = r.output; }
      else if (r.running) { out.hidden = false; out.textContent = "…"; pollJob("comms", out); }
      else toast(t("opened"));
    } catch (e) { toast(/comms_setup/.test(e.message) ? t("commsMissing") : e.message, true); }
  };
  const card = h("div", { class: "card" }, h("h2", {}, t("commsTitle")),
    h("div", { class: "row" },
      h("button", { onclick: () => run("telegram") }, t("pairTelegram")),
      h("button", { onclick: () => run("call") }, t("setupCall")),
      h("button", { onclick: () => run("test") }, t("testMsg")),
      h("button", { class: "ghost", onclick: () => run("briefing") }, t("briefingNow")),
      h("button", { class: "ghost", onclick: () => run("status") }, t("statusComms")),
      h("button", { class: "danger", onclick: async () => {
        const v = S.state.values.main;
        if (!v["comms.calls.phone.account_sid"] || !v["comms.calls.phone.to_number"]) { toast(t("twilioOff"), true); return; }
        if (await confirmBox(t("twilioConfirm"))) run("twilio-test");
      } }, "☎ " + t("twilioTest"))), out);
  return { top: [], bottom: [card] };
};

SPECIAL.updates = () => {
  const ver = h("div", { class: "card" }, h("h2", {}, t("version")));
  const out = h("pre", { class: "out", hidden: true });
  (async () => {
    let v; try { v = await api("/api/version"); } catch (e) { return; }
    fill(ver, h("h2", {}, t("version")),
      h("p", {}, v.version ? `${v.version} (${v.branch || ""}) · ${(v.date || "").slice(0, 10)}` : t("none")),
      h("div", { class: "row" },
        h("button", { onclick: async () => {
          out.hidden = false; out.textContent = "…";
          try { const r = await api("/api/update/check", {}); out.textContent = r.ok ? (r.behind ? t("behind", r.behind) + "\n" + r.changes.join("\n") : t("upToDate")) : r.error; }
          catch (e) { out.textContent = e.message; } } }, t("checkUpdates")),
        h("button", { class: "primary", onclick: async () => {
          out.hidden = false; out.textContent = "…";
          try { const r = await api("/api/update", {}); if (r.started) out.textContent = "▶"; else pollJob("update", out); } catch (e) { out.textContent = e.message; } } }, t("update"))),
      out);
  })();
  const auto = h("div", { class: "card" }, h("h2", {}, t("autoCfg")));
  (async () => {
    let p; try { p = await api("/api/autoconfig"); } catch (e) { return; }
    const hw = p.hardware;
    fill(auto, h("h2", {}, t("autoCfg")), h("p", { class: "muted" }, t("hw", Math.round(hw.ram_gb), hw.gpu, hw.vram_gb)),
      p.changes.length ? h("table", {}, ...p.changes.map(c => h("tr", {}, h("td", {}, c.key), h("td", { class: "muted" }, JSON.stringify(c.old)), h("td", {}, "→ " + JSON.stringify(c.new)))))
        : h("p", {}, t("autoNone")),
      p.changes.length ? h("button", { class: "primary", style: "margin-top:10px", onclick: async () => {
        try { await api("/api/autoconfig", {}); toast(t("saved")); await reload(); } catch (e) { toast(e.message, true); } } }, t("apply")) : null);
  })();
  const bk = h("div", { class: "card" }, h("h2", {}, t("backups")));
  (async () => {
    let b; try { b = await api("/api/backups"); } catch (e) { return; }
    const rows = [...b.main.map(x => ({ ...x, file: "main" })), ...b.remote.map(x => ({ ...x, file: "remote" }))].sort((a, c) => c.time.localeCompare(a.time)).slice(0, 25);
    fill(bk, h("h2", {}, t("backups")),
      h("div", { class: "row", style: "margin-bottom:10px" }, h("button", { class: "ghost", onclick: () => api("/api/open", { which: "backups" }).catch(e => toast(e.message, true)) }, t("openFolder")),
        h("span", { class: "muted" }, S.state.paths.config)),
      rows.length ? h("table", {}, ...rows.map(x => h("tr", {}, h("td", { class: "muted" }, x.time.replace("T", " ")), h("td", {}, x.name),
        h("td", {}, h("button", { class: "small", onclick: async () => {
          if (!(await confirmBox(t("restoreConfirm")))) return;
          try { await api("/api/backups/restore", { file: x.file, name: x.name }); toast(t("saved")); await reload(); } catch (e) { toast(e.message, true); } } }, t("restore"))))))
        : h("p", { class: "muted" }, t("nothing")));
  })();
  return [ver, auto, bk];
};

// --- save --------------------------------------------------------------------------------
async function save() {
  const btn = document.getElementById("save"); btn.disabled = true;
  try {
    const r = await api("/api/save", S.draft);
    if (!r.ok) {
      S.errors = r.errors; toast(t("fixErrors"), true);
      const first = Object.keys(r.errors)[0];
      const sec = S.state.schema.sections.find(s => s.groups.some(g => g.fields.some(f => fid(f) === first)));
      if (sec && sec.id !== S.section) S.section = sec.id;
      render();
      document.querySelector(`[data-field="${CSS.escape(first)}"]`)?.scrollIntoView({ block: "center" });
      return;
    }
    const langChanged = "language" in S.draft.main;
    S.draft = { main: {}, remote: {} }; S.errors = {};
    await reload(langChanged);
    if (r.lora && !r.lora.ok && r.lora.state !== "unsupported") toast(`${t("loraSyncFail")} ${r.lora.error || ""}`, true);
    else toast(t("saved"));
    if (r.jarvis_running && r.restart && await confirmBox(t("restartAsk"))) {
      try { await api("/api/restart", {}); toast(t("restarted")); } catch (e) { toast(e.message, true); }
    }
  } catch (e) { toast(e.message, true); }
  finally { btn.disabled = false; }
}

async function reload(langFromConfig = true) {
  S.state = await api("/api/state");
  if (langFromConfig) S.lang = S.state.lang === "en" ? "en" : "cs";
  document.getElementById("lang-switch").value = S.lang;
  render();
}

async function init() {
  document.getElementById("save").onclick = save;
  document.getElementById("discard").onclick = () => { S.draft = { main: {}, remote: {} }; S.errors = {}; render(); };
  document.getElementById("lang-switch").onchange = e => {
    S.lang = e.target.value;
    const f = findField("language");
    setDraft(f, S.lang);  // switching the Hub's language also offers to switch Jarvis'
    render();
  };
  window.addEventListener("beforeunload", e => { if (dirtyCount()) { e.preventDefault(); e.returnValue = ""; } });
  try {
    await reload(true);
    try { S.ollamaModels = (await api("/api/ollama")).models.map(m => m.name); } catch (e) { S.ollamaModels = []; }
  } catch (e) {
    fill(document.getElementById("content"), h("div", { class: "card" }, h("h2", {}, t("error")), h("pre", { class: "out" }, e.message)));
  }
  setInterval(() => api("/api/ping").catch(() => {}), 5000);
}

init();
