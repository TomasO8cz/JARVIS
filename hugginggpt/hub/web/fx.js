// ORION Hub visual effects: a holographic HUD. Rotating rings around the Orion constellation, a slow
// radar sweep, drifting particles, the ORION emblem and the start-up sequence. Purely decorative: no
// data, no network. With "reduce motion" on in Windows everything is drawn once and nothing moves.
(function () {
  "use strict";
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)");
  const still = () => reduce.matches;

  // --- the ORION emblem (sidebar and start-up): rings with ticks around the constellation ------------
  const ORION = [
    [0.47, 0.06, 1.3], [0.27, 0.20, 2.3], [0.63, 0.25, 1.8], [0.40, 0.53, 1.6], [0.47, 0.51, 1.7],
    [0.54, 0.48, 1.6], [0.37, 0.84, 1.6], [0.70, 0.80, 2.4],
  ];
  const LINES = [[0, 1], [0, 2], [1, 3], [2, 5], [3, 4], [4, 5], [3, 6], [5, 7]];

  function emblemSvg() {
    const c = 50, s = 34, o = c - s / 2;  // constellation box inside the rings
    const P = ORION.map(([x, y, r]) => [o + x * s, o + y * s, r * 0.55]);
    const lines = LINES.map(([a, b]) => `<line x1="${P[a][0].toFixed(1)}" y1="${P[a][1].toFixed(1)}" x2="${P[b][0].toFixed(1)}" y2="${P[b][1].toFixed(1)}"/>`).join("");
    const stars = P.map(([x, y, r], i) => `<circle class="e-star${i === 1 ? " warm" : ""}" cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${r.toFixed(2)}"/>`).join("");
    return `<svg viewBox="0 0 100 100" aria-hidden="true">
      <circle class="e-ring e-ticks" cx="50" cy="50" r="47"/>
      <circle class="e-ring e-outer" cx="50" cy="50" r="43"/>
      <circle class="e-ring e-seg" cx="50" cy="50" r="38.5"/>
      <circle class="e-ring e-arc" cx="50" cy="50" r="33.5"/>
      <circle class="e-ring e-dots" cx="50" cy="50" r="29"/>
      <circle class="e-core" cx="50" cy="50" r="26"/>
      <g class="e-lines">${lines}</g>${stars}
    </svg>`;
  }
  document.querySelectorAll("[data-emblem]").forEach(el => { el.innerHTML = emblemSvg(); });

  // --- start-up sequence ---------------------------------------------------------------------------
  const intro = document.getElementById("intro");
  if (intro) {
    const close = () => {
      if (intro.classList.contains("out")) return;
      intro.classList.add("out");
      setTimeout(() => intro.remove(), 800);
    };
    if (still()) intro.remove();
    else {
      intro.addEventListener("click", close);
      setTimeout(close, 2900);
    }
  }

  // --- clock in the HUD header -----------------------------------------------------------------------
  const clock = document.getElementById("hud-clock");
  if (clock) {
    const tick = () => {
      const d = new Date(), lang = document.documentElement.lang || "cs";
      clock.textContent = d.toLocaleTimeString(lang, { hour: "2-digit", minute: "2-digit", second: "2-digit" })
        + "  ·  " + d.toLocaleDateString(lang, { weekday: "short", day: "numeric", month: "numeric" });
    };
    tick(); setInterval(tick, 1000);
  }

  // --- HUD sky ---------------------------------------------------------------------------------------
  const canvas = document.getElementById("sky");
  if (!canvas || !canvas.getContext) return;
  const ctx = canvas.getContext("2d");
  const CY = "90,220,255";
  let W = 0, H = 0, dpr = 1, dust = [], box = null, start = 0, last = 0, running = false;

  function resize() {
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    W = window.innerWidth; H = window.innerHeight;
    canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const n = Math.round(Math.min(140, (W * H) / 12000));
    dust = Array.from({ length: n }, () => ({
      x: Math.random() * W, y: Math.random() * H, r: Math.random() * 1.2 + 0.2,
      a: Math.random() * 0.35 + 0.08, v: Math.random() * 0.12 + 0.03, ph: Math.random() * 6.3,
    }));
    const R = Math.min(W * 0.2, H * 0.36, 260);
    box = { x: W - R - Math.max(40, W * 0.05), y: H - R - Math.max(40, H * 0.08), R };
    if (still()) draw(performance.now());
  }

  function ring(x, y, r, a0, a1, width, alpha) {
    ctx.lineWidth = width; ctx.strokeStyle = `rgba(${CY},${alpha})`;
    ctx.beginPath(); ctx.arc(x, y, r, a0, a1); ctx.stroke();
  }

  function draw(now) {
    const t = still() ? 99 : (now - start) / 1000;
    ctx.clearRect(0, 0, W, H);

    // drifting particles, rising slowly like dust in a projector beam
    for (const p of dust) {
      if (!still()) { p.y -= p.v; if (p.y < -2) { p.y = H + 2; p.x = Math.random() * W; } }
      const a = p.a * (still() ? 1 : 0.6 + 0.4 * Math.sin(t * 1.4 + p.ph));
      ctx.fillStyle = `rgba(${CY},${a.toFixed(3)})`;
      ctx.beginPath(); ctx.arc(p.x, p.y, p.r, 0, 6.283); ctx.fill();
    }

    // the reticle: rings turning at different speeds, ticks, a radar sweep, the constellation inside
    const { x, y, R } = box;
    const boot = Math.min(1, t / 1.6);
    const spin = still() ? 0 : t;
    const glow = ctx.createRadialGradient(x, y, 0, x, y, R * 1.3);
    glow.addColorStop(0, `rgba(${CY},0.07)`); glow.addColorStop(1, `rgba(${CY},0)`);
    ctx.fillStyle = glow; ctx.beginPath(); ctx.arc(x, y, R * 1.3, 0, 6.283); ctx.fill();

    ring(x, y, R, 0, 6.283 * boot, 1, 0.22);
    ring(x, y, R * 0.93, spin * 0.15, spin * 0.15 + 4.2 * boot, 2.5, 0.28);
    ring(x, y, R * 0.93, spin * 0.15 + 4.6, spin * 0.15 + 4.6 + 1.2 * boot, 2.5, 0.14);
    ring(x, y, R * 0.78, -spin * 0.25, -spin * 0.25 + 1.1 * boot, 1.5, 0.35);
    ring(x, y, R * 0.78, -spin * 0.25 + 3.14, -spin * 0.25 + 3.14 + 1.1 * boot, 1.5, 0.35);
    ring(x, y, R * 0.62, 0, 6.283 * boot, 0.8, 0.12);
    // ticks around the outer ring, every 6°, longer every 30°
    ctx.strokeStyle = `rgba(${CY},0.25)`; ctx.lineWidth = 1;
    const rot = spin * 0.05;
    for (let i = 0; i < 60 * boot; i++) {
      const a = rot + i * 0.10472, l = i % 5 === 0 ? 10 : 4;
      ctx.beginPath(); ctx.moveTo(x + Math.cos(a) * (R + 4), y + Math.sin(a) * (R + 4));
      ctx.lineTo(x + Math.cos(a) * (R + 4 + l), y + Math.sin(a) * (R + 4 + l)); ctx.stroke();
    }
    // radar sweep
    if (!still() && ctx.createConicGradient) {
      const grad = ctx.createConicGradient(t * 0.7, x, y);
      grad.addColorStop(0, `rgba(${CY},0.13)`); grad.addColorStop(0.12, `rgba(${CY},0)`); grad.addColorStop(1, `rgba(${CY},0)`);
      ctx.fillStyle = grad; ctx.beginPath(); ctx.arc(x, y, R * 0.92, 0, 6.283); ctx.fill();
    }
    // constellation
    const s = R * 1.0, ox = x - s / 2, oy = y - s / 2;
    const P = ORION.map(([px, py, r]) => [ox + px * s, oy + py * s, r]);
    ctx.lineWidth = 1; ctx.strokeStyle = `rgba(${CY},${(0.35 * boot).toFixed(3)})`;
    LINES.forEach(([a, b], i) => {
      const k = Math.min(1, Math.max(0, (t - 0.6) * 4 - i * 0.5));
      if (k <= 0) return;
      ctx.beginPath(); ctx.moveTo(P[a][0], P[a][1]); ctx.lineTo(P[a][0] + (P[b][0] - P[a][0]) * k, P[a][1] + (P[b][1] - P[a][1]) * k); ctx.stroke();
    });
    P.forEach(([px, py, r], i) => {
      const a = Math.min(1, Math.max(0, (t - 0.3 - i * 0.1) * 2)) * (still() ? 1 : 0.75 + 0.25 * Math.sin(t * 2 + i));
      if (a <= 0) return;
      const c = i === 1 ? "255,180,120" : "200,245,255";
      const halo = ctx.createRadialGradient(px, py, 0, px, py, r * 6);
      halo.addColorStop(0, `rgba(${c},${(0.5 * a).toFixed(3)})`); halo.addColorStop(1, `rgba(${c},0)`);
      ctx.fillStyle = halo; ctx.beginPath(); ctx.arc(px, py, r * 6, 0, 6.283); ctx.fill();
      ctx.fillStyle = `rgba(${c},${a.toFixed(3)})`; ctx.beginPath(); ctx.arc(px, py, r, 0, 6.283); ctx.fill();
    });
    // small readouts next to the reticle
    ctx.font = "10px 'Cascadia Mono', Consolas, monospace"; ctx.fillStyle = `rgba(${CY},${(0.45 * boot).toFixed(3)})`;
    ctx.fillText("ORION // RA 05h35m  DEC −05°", x - R, y - R - 20);
    ctx.fillText(`SCAN ${String(Math.floor((spin * 37) % 1000)).padStart(3, "0")}`, x + R - 50, y + R + 28);
  }

  function kick() { if (!running && !still() && !document.hidden) { running = true; requestAnimationFrame(loop); } }
  function loop(now) {
    running = false;
    // about 30 frames a second is plenty and keeps the GPU free for games
    if (now - last > 33) { last = now; draw(now); }
    kick();
  }

  start = performance.now();
  resize();
  window.addEventListener("resize", resize);
  document.addEventListener("visibilitychange", kick);
  reduce.addEventListener?.("change", () => { if (still()) draw(performance.now()); else kick(); });
  if (still()) draw(start); else kick();
})();
