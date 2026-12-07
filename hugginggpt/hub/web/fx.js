// ORION Hub visual effects: a living star sky with the Orion constellation, shooting stars and the
// opening animation. Purely decorative: no data, no network. With "reduce motion" turned on in Windows
// the sky is drawn once and nothing moves.
(function () {
  "use strict";
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)");

  // --- opening animation ----------------------------------------------------------------------
  const intro = document.getElementById("intro");
  if (intro) {
    const close = () => {
      if (intro.classList.contains("out")) return;
      intro.classList.add("out");
      setTimeout(() => intro.remove(), 700);
    };
    if (reduce.matches) intro.remove();
    else {
      intro.addEventListener("click", close);
      setTimeout(close, 2300);
    }
  }

  // --- star sky -------------------------------------------------------------------------------
  const canvas = document.getElementById("sky");
  if (!canvas || !canvas.getContext) return;
  const ctx = canvas.getContext("2d");

  // Orion: positions inside its box (0..1), brightness, colour (Betelgeuse is red, Rigel blue-white).
  const ORION = [
    { x: 0.47, y: 0.06, r: 1.3, c: "190,210,255" },  // Meissa
    { x: 0.27, y: 0.20, r: 2.4, c: "255,170,120" },  // Betelgeuse
    { x: 0.63, y: 0.25, r: 1.8, c: "190,215,255" },  // Bellatrix
    { x: 0.40, y: 0.53, r: 1.7, c: "200,220,255" },  // Alnitak
    { x: 0.47, y: 0.51, r: 1.8, c: "200,220,255" },  // Alnilam
    { x: 0.54, y: 0.48, r: 1.6, c: "200,220,255" },  // Mintaka
    { x: 0.37, y: 0.84, r: 1.6, c: "200,220,255" },  // Saiph
    { x: 0.70, y: 0.80, r: 2.5, c: "170,200,255" },  // Rigel
  ];
  const LINES = [[0, 1], [0, 2], [1, 3], [2, 5], [3, 4], [4, 5], [3, 6], [5, 7]];

  let W = 0, H = 0, dpr = 1, stars = [], shooting = null, nextShot = 0, start = 0, box = null, last = 0;

  function resize() {
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    W = window.innerWidth; H = window.innerHeight;
    canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const n = Math.round(Math.min(220, (W * H) / 9000));
    stars = Array.from({ length: n }, () => ({
      x: Math.random() * W, y: Math.random() * H, r: Math.random() * 1.1 + 0.2,
      a: Math.random() * 0.5 + 0.15, tw: Math.random() * 2 + 0.6, ph: Math.random() * 6.3,
      v: Math.random() * 0.012 + 0.003,
    }));
    const s = Math.min(W * 0.34, H * 0.62, 420);
    box = { x: W - s - Math.max(24, W * 0.04), y: H * 0.08, s };
    if (reduce.matches) draw(performance.now());
  }

  function draw(now) {
    const t = (now - start) / 1000;
    const still = reduce.matches;
    ctx.clearRect(0, 0, W, H);

    // nebula glow behind the constellation
    const gx = box.x + box.s * 0.5, gy = box.y + box.s * 0.5;
    const g = ctx.createRadialGradient(gx, gy, 0, gx, gy, box.s * 0.9);
    g.addColorStop(0, "rgba(90,70,200,0.10)"); g.addColorStop(0.5, "rgba(40,120,220,0.05)"); g.addColorStop(1, "rgba(0,0,0,0)");
    ctx.fillStyle = g; ctx.fillRect(0, 0, W, H);

    // background stars: slow drift and twinkling
    for (const s of stars) {
      if (!still) { s.x -= s.v; if (s.x < -2) s.x = W + 2; }
      const a = still ? s.a : s.a * (0.65 + 0.35 * Math.sin(t * s.tw + s.ph));
      ctx.fillStyle = `rgba(210,225,255,${a.toFixed(3)})`;
      ctx.beginPath(); ctx.arc(s.x, s.y, s.r, 0, 6.283); ctx.fill();
    }

    // constellation lines draw themselves in, then breathe
    const P = ORION.map(o => ({ ...o, px: box.x + o.x * box.s, py: box.y + o.y * box.s }));
    const grow = still ? 1 : Math.min(1, Math.max(0, (t - 0.8) / 2.2));
    const breathe = still ? 0.22 : 0.16 + 0.07 * Math.sin(t * 0.8);
    ctx.lineWidth = 1;
    LINES.forEach(([a, b], i) => {
      const k = Math.min(1, Math.max(0, grow * LINES.length - i));
      if (k <= 0) return;
      const A = P[a], B = P[b];
      ctx.strokeStyle = `rgba(120,190,255,${breathe.toFixed(3)})`;
      ctx.beginPath(); ctx.moveTo(A.px, A.py); ctx.lineTo(A.px + (B.px - A.px) * k, A.py + (B.py - A.py) * k); ctx.stroke();
    });
    P.forEach((p, i) => {
      const a = still ? 0.9 : Math.min(1, Math.max(0, (t - 0.3 - i * 0.12) / 0.6)) * (0.8 + 0.2 * Math.sin(t * 1.3 + i));
      if (a <= 0) return;
      const halo = ctx.createRadialGradient(p.px, p.py, 0, p.px, p.py, p.r * 7);
      halo.addColorStop(0, `rgba(${p.c},${(0.45 * a).toFixed(3)})`); halo.addColorStop(1, `rgba(${p.c},0)`);
      ctx.fillStyle = halo; ctx.beginPath(); ctx.arc(p.px, p.py, p.r * 7, 0, 6.283); ctx.fill();
      ctx.fillStyle = `rgba(${p.c},${a.toFixed(3)})`; ctx.beginPath(); ctx.arc(p.px, p.py, p.r, 0, 6.283); ctx.fill();
    });

    // a shooting star now and then
    if (!still) {
      if (!shooting && now > nextShot) {
        shooting = { x: Math.random() * W * 0.7 + W * 0.2, y: Math.random() * H * 0.35, vx: -(5 + Math.random() * 4), vy: 2 + Math.random() * 2, life: 1 };
        nextShot = now + 7000 + Math.random() * 9000;
      }
      if (shooting) {
        const s = shooting, tail = 14;
        const grad = ctx.createLinearGradient(s.x, s.y, s.x - s.vx * tail, s.y - s.vy * tail);
        grad.addColorStop(0, `rgba(220,235,255,${(0.85 * s.life).toFixed(3)})`); grad.addColorStop(1, "rgba(220,235,255,0)");
        ctx.strokeStyle = grad; ctx.lineWidth = 1.4;
        ctx.beginPath(); ctx.moveTo(s.x, s.y); ctx.lineTo(s.x - s.vx * tail, s.y - s.vy * tail); ctx.stroke();
        s.x += s.vx; s.y += s.vy; s.life -= 0.012;
        if (s.life <= 0 || s.x < -50 || s.y > H + 50) shooting = null;
      }
    }
  }

  let running = false;
  function kick() { if (!running && !reduce.matches && !document.hidden) { running = true; requestAnimationFrame(loop); } }
  function loop(now) {
    running = false;
    // about 30 frames a second is plenty for a slow sky and keeps the GPU free for games
    if (now - last > 33) { last = now; draw(now); }
    kick();
  }

  start = performance.now(); nextShot = start + 4000;
  resize();
  window.addEventListener("resize", resize);
  document.addEventListener("visibilitychange", kick);
  reduce.addEventListener?.("change", () => { if (reduce.matches) draw(performance.now()); else kick(); });
  if (reduce.matches) draw(start); else kick();
})();
