// Hands-free call with Jarvis: Jarvis speaks, then the page listens, sends what you said
// when you pause, plays the answer and listens again. Keys come in the URL fragment.
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var frag = new URLSearchParams(location.hash.slice(1));
  var key = frag.get("k") || localStorage.getItem("jarvisCallKey") || "";
  if (frag.get("k")) localStorage.setItem("jarvisCallKey", frag.get("k"));
  var session = frag.get("s") || "";
  if (session) history.replaceState(null, "", location.pathname + (frag.get("k") ? "#k=" + frag.get("k") : ""));

  var SILENT = "data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEARKwAAIhYAQACABAAZGF0YQAAAAA=";
  var player = new Audio();
  player.setAttribute("playsinline", "");
  var stream = null, ctx = null, analyser = null, recorder = null, chunks = [], timer = null;
  var active = false, state = "idle";

  function setState(s, text) {
    state = s;
    $("ring").className = "ring " + s;
    $("status").textContent = text || "";
  }
  function say(cls, text) {
    if (!text) return;
    var p = document.createElement("p");
    p.className = cls;
    p.textContent = text;  // text only: nothing in an answer can run
    $("log").appendChild(p);
    $("log").scrollTop = $("log").scrollHeight;
  }
  function api(path, body) {
    var headers = {};
    if (key) headers["X-Jarvis-Key"] = key;
    if (session) headers["X-Jarvis-Session"] = session;
    return fetch("/call/api/" + path, { method: "POST", headers: headers, body: body || null, credentials: "omit" })
      .then(function (r) {
        if (r.status === 401) throw new Error("Odkaz vypršel. Otevři záložku hovoru znovu.");
        if (!r.ok) throw new Error("Chyba " + r.status);
        return r.json();
      });
  }

  function play(url, then) {
    if (!url) { then(); return; }
    setState("speaking", "Mluví…");
    player.onended = function () { then(); };
    player.onerror = function () { then(); };
    player.src = url;
    var p = player.play();
    if (p && p.catch) p.catch(function () { then(); });
  }

  function mime() {
    var types = ["audio/mp4", "audio/webm;codecs=opus", "audio/webm"];
    for (var i = 0; i < types.length; i++) {
      if (window.MediaRecorder && MediaRecorder.isTypeSupported && MediaRecorder.isTypeSupported(types[i])) return types[i];
    }
    return "";
  }

  function level() {
    var data = new Float32Array(analyser.fftSize);
    analyser.getFloatTimeDomainData(data);
    var sum = 0;
    for (var i = 0; i < data.length; i++) sum += data[i] * data[i];
    return Math.sqrt(sum / data.length);
  }

  function listen() {
    if (!active) { setState("idle", ""); return; }
    setState("listening", "Poslouchám…");
    chunks = [];
    var type = mime();
    recorder = type ? new MediaRecorder(stream, { mimeType: type }) : new MediaRecorder(stream);
    recorder.ondataavailable = function (e) { if (e.data && e.data.size) chunks.push(e.data); };
    var started = Date.now(), spoke = false, quietSince = 0, floor = 0.01, samples = 0;
    recorder.onstop = function () {
      clearInterval(timer);
      if (!active) return;
      if (!spoke) { listen(); return; }
      var blob = new Blob(chunks, { type: recorder.mimeType || type || "audio/mp4" });
      send(blob, (recorder.mimeType || type).indexOf("webm") >= 0 ? "rec.webm" : "rec.m4a");
    };
    recorder.start(250);
    timer = setInterval(function () {
      var v = level(), now = Date.now();
      if (now - started < 400) { floor = (floor * samples + v) / (samples + 1); samples++; return; }
      var threshold = Math.max(0.015, floor * 3);
      if (v > threshold) { spoke = true; quietSince = 0; }
      else if (spoke && !quietSince) quietSince = now;
      if ((spoke && quietSince && now - quietSince > 1100) || now - started > 30000 || (!spoke && now - started > 20000)) {
        if (recorder.state !== "inactive") recorder.stop();
      }
    }, 60);
  }

  function send(blob, filename) {
    setState("thinking", "Přemýšlí…");
    var form = new FormData();
    form.append("audio", blob, filename);
    turn(form);
  }

  function turn(form) {
    api("turn", form).then(function (r) {
      if (!r.heard) { listen(); return; }
      say("me", r.heard);
      say("ai", r.reply);
      play(r.audio, listen);
    }).catch(function (e) { setState("idle", e.message); stop(); });
  }

  function start() {
    if (active) return;
    active = true;
    player.src = SILENT;  // unlock audio inside the tap (iOS)
    player.play().catch(function () {});
    $("hint").hidden = true;
    $("hangup").hidden = false;
    setState("thinking", "Spojuji…");
    navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } }).then(function (s) {
      stream = s;
      ctx = new (window.AudioContext || window.webkitAudioContext)();
      analyser = ctx.createAnalyser();
      analyser.fftSize = 1024;
      ctx.createMediaStreamSource(stream).connect(analyser);
      return api("hello");
    }).then(function (r) {
      session = r.session;
      $("name").textContent = r.name || "Jarvis";
      say("ai", r.text);
      play(r.audio, listen);
    }).catch(function (e) {
      setState("idle", e.message || "Mikrofon není povolený.");
      stop();
    });
  }

  function stop() {
    active = false;
    clearInterval(timer);
    if (recorder && recorder.state !== "inactive") recorder.stop();
    if (stream) stream.getTracks().forEach(function (t) { t.stop(); });
    if (ctx) ctx.close();
    stream = ctx = null;
    player.pause();
    $("hangup").hidden = true;
    $("hint").hidden = false;
    $("hint").textContent = "Klepni pro nový hovor";
  }

  $("ring").addEventListener("click", function () {
    if (!active) start();
    else if (state === "speaking") { player.pause(); listen(); }  // tap to interrupt
  });
  $("hangup").addEventListener("click", function () {
    api("hangup").catch(function () {});
    session = "";
    stop();
    setState("idle", "Zavěšeno");
  });
  $("typed").addEventListener("submit", function (e) {
    e.preventDefault();
    var text = $("text").value.trim();
    if (!text) return;
    $("text").value = "";
    var go = function () {
      if (recorder && recorder.state !== "inactive") { recorder.onstop = null; recorder.stop(); clearInterval(timer); }
      setState("thinking", "Přemýšlí…");
      var form = new FormData();
      form.append("text", text);
      turn(form);
    };
    if (!session) api("hello").then(function (r) { session = r.session; go(); }).catch(function (err) { setState("idle", err.message); });
    else go();
  });

  if (session) { setState("incoming", "Volá ti…"); $("hint").textContent = "Klepni pro přijetí"; }
  else if (!key) setState("idle", "Chybí klíč. Otevři odkaz z nastavení (comms_setup.py call).");
})();
