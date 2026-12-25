"use strict";
// Creador de planos de IALABHOME: le das una foto o imagen del plano y ella se encarga.
//  1) limpia la foto (endereza, recorta, quita textos y manchas) y repasa las paredes en azul;
//  2) busca las habitaciones (huecos cerrados por paredes) y te pide solo su nombre;
//  3) coloca dentro de cada una sus aparatos (por su área o por su nombre) y lo puedes cambiar;
//  4) al encender una luz, su habitación se ilumina en el plano.
// Todo se hace en este navegador; al acabar sube los dibujos (/api/plano/imagen) y deja una
// tarjeta «picture-elements» normal, que se edita como cualquier otra (arrastrar etiquetas, etc.).
// Usa piezas de app.js (el, esc, est, E, dominio, aviso, postJ) y de editor.js (selectorAparato).

const PL_MAX = 1400;                       // lado mayor del dibujo, en píxeles
const PL_COLORES = ["#38bdf8", "#34d399", "#fbbf24", "#f472b6", "#a78bfa", "#fb923c", "#60a5fa", "#4ade80", "#f87171", "#2dd4bf"];
const PL_UTILES = ["light", "switch", "fan", "cover", "climate", "lock", "media_player", "binary_sensor", "sensor", "vacuum", "camera"];

const plPlano = t => (t || "").toString().normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().trim();

// ---------- piezas de imagen (arrays planos de W×H)
function plGris(ctx, W, H) {
  const d = ctx.getImageData(0, 0, W, H).data, g = new Uint8ClampedArray(W * H);
  for (let i = 0, j = 0; i < g.length; i++, j += 4) {
    const a = d[j + 3] / 255;   // lo transparente cuenta como papel blanco
    g[i] = (0.299 * d[j] + 0.587 * d[j + 1] + 0.114 * d[j + 2]) * a + 255 * (1 - a);
  }
  return g;
}
// pared = más oscuro que su alrededor (sirve con sombras de una foto y con planos de colores)
function plUmbral(g, W, H, k) {
  const W1 = W + 1, I = new Float64Array(W1 * (H + 1));
  for (let y = 0; y < H; y++) {
    let fila = 0;
    for (let x = 0; x < W; x++) { fila += g[y * W + x]; I[(y + 1) * W1 + x + 1] = I[y * W1 + x + 1] + fila; }
  }
  const R = Math.max(8, Math.round(Math.min(W, H) / 28)), m = new Uint8Array(W * H);
  for (let y = 0; y < H; y++) {
    const y0 = Math.max(0, y - R), y1 = Math.min(H, y + R + 1);
    for (let x = 0; x < W; x++) {
      const x0 = Math.max(0, x - R), x1 = Math.min(W, x + R + 1);
      const s = I[y1 * W1 + x1] - I[y0 * W1 + x1] - I[y1 * W1 + x0] + I[y0 * W1 + x0];
      const media = s / ((x1 - x0) * (y1 - y0)), v = g[y * W + x];
      m[y * W + x] = v < media * (1 - k) && v < 215 ? 1 : 0;
    }
  }
  return m;
}
// trozos conectados de lo marcado (8 vecinos si v8); devuelve etiqueta por píxel y datos de cada trozo
function plTrozos(m, W, H, v8) {
  const lab = new Int32Array(W * H), info = [null], pila = new Int32Array(W * H);
  for (let i0 = 0; i0 < m.length; i0++) {
    if (!m[i0] || lab[i0]) continue;
    const n = info.length, t = {n, tam: 0, x0: W, y0: H, x1: 0, y1: 0, sx: 0, sy: 0, borde: false};
    info.push(t);
    let p = 0; pila[p++] = i0; lab[i0] = n;
    while (p) {
      const i = pila[--p], x = i % W, y = (i - x) / W;
      t.tam++; t.sx += x; t.sy += y;
      if (x < t.x0) t.x0 = x; if (x > t.x1) t.x1 = x; if (y < t.y0) t.y0 = y; if (y > t.y1) t.y1 = y;
      if (x === 0 || y === 0 || x === W - 1 || y === H - 1) t.borde = true;
      for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
        if ((!dx && !dy) || (!v8 && dx && dy)) continue;
        const xx = x + dx, yy = y + dy;
        if (xx < 0 || yy < 0 || xx >= W || yy >= H) continue;
        const j = yy * W + xx;
        if (m[j] && !lab[j]) { lab[j] = n; pila[p++] = j; }
      }
    }
  }
  return {lab, info};
}
// distancia (en tercios de píxel) a lo marcado, en dos pasadas
function plDistancia(f, W, H) {
  const d = new Uint16Array(W * H);
  for (let i = 0; i < d.length; i++) d[i] = f[i] ? 0 : 65000;
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
    const i = y * W + x; let v = d[i]; if (!v) continue;
    if (x > 0) v = Math.min(v, d[i - 1] + 3);
    if (y > 0) { v = Math.min(v, d[i - W] + 3); if (x > 0) v = Math.min(v, d[i - W - 1] + 4); if (x < W - 1) v = Math.min(v, d[i - W + 1] + 4); }
    d[i] = v;
  }
  for (let y = H - 1; y >= 0; y--) for (let x = W - 1; x >= 0; x--) {
    const i = y * W + x; let v = d[i]; if (!v) continue;
    if (x < W - 1) v = Math.min(v, d[i + 1] + 3);
    if (y < H - 1) { v = Math.min(v, d[i + W] + 3); if (x < W - 1) v = Math.min(v, d[i + W + 1] + 4); if (x > 0) v = Math.min(v, d[i + W - 1] + 4); }
    d[i] = v;
  }
  return d;
}
// ángulo que pone las paredes rectas (las paredes de un plano van casi siempre en horizontal y vertical)
function plAngulo(m, W, H) {
  const pts = [];
  const paso = Math.max(1, Math.floor(Math.sqrt(m.reduce((a, b) => a + b, 0) / 20000)));
  for (let y = 0; y < H; y += paso) for (let x = 0; x < W; x += paso) if (m[y * W + x]) pts.push(x - W / 2, y - H / 2);
  if (pts.length < 200) return 0;
  let mejor = 0, puntos = -1;
  for (let g = -12; g <= 12.001; g += 0.5) {
    const a = g * Math.PI / 180, c = Math.cos(a), s = Math.sin(a), hx = new Map(), hy = new Map();
    for (let k = 0; k < pts.length; k += 2) {
      const x = pts[k], y = pts[k + 1];
      const bx = Math.round((x * c - y * s) / 2), by = Math.round((x * s + y * c) / 2);
      hx.set(bx, (hx.get(bx) || 0) + 1); hy.set(by, (hy.get(by) || 0) + 1);
    }
    let sc = 0; for (const v of hx.values()) sc += v * v; for (const v of hy.values()) sc += v * v;
    if (sc > puntos * 1.0005) { puntos = sc; mejor = a; }
  }
  return mejor;
}

// ---------- el trabajo entero: de la foto a paredes y habitaciones
function plProcesar(P) {
  const img = P.img, giro = P.giro % 4, ang = P.angulo;
  const iw = giro % 2 ? img.naturalHeight : img.naturalWidth, ih = giro % 2 ? img.naturalWidth : img.naturalHeight;
  const esc0 = Math.min(1, PL_MAX / Math.max(iw, ih));
  let W = Math.max(1, Math.round(iw * esc0)), H = Math.max(1, Math.round(ih * esc0));
  // al enderezar crece un poco el lienzo para no cortar esquinas
  const cw = Math.round(W * Math.abs(Math.cos(ang)) + H * Math.abs(Math.sin(ang))), chh = Math.round(W * Math.abs(Math.sin(ang)) + H * Math.abs(Math.cos(ang)));
  const cv = document.createElement("canvas"); cv.width = cw; cv.height = chh;
  const ctx = cv.getContext("2d", {willReadFrequently: true});
  ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, cw, chh);
  ctx.translate(cw / 2, chh / 2); ctx.rotate(ang + giro * Math.PI / 2);
  const dw = Math.round(img.naturalWidth * esc0), dh = Math.round(img.naturalHeight * esc0);
  ctx.drawImage(img, -dw / 2, -dh / 2, dw, dh);
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  W = cw; H = chh;
  let pared = plUmbral(plGris(ctx, W, H), W, H, P.sensible);
  // fuera manchas y letras: trozos pequeños y cortos
  const lado = Math.max(W, H);
  {
    const {lab, info} = plTrozos(pared, W, H, true);
    const mayor = Math.max(1, ...info.map(t => t ? t.tam : 0));
    const vale = info.map(t => t && t.tam >= mayor * 0.03 && (t.tam >= W * H * 0.0004 || Math.max(t.x1 - t.x0, t.y1 - t.y0) >= lado * 0.06));
    for (let i = 0; i < pared.length; i++) if (pared[i] && !vale[lab[i]]) pared[i] = 0;
  }
  if (P.angulo === null) return {angulo: plAngulo(pared, W, H)};
  // recortar a lo dibujado, con un poco de margen
  let x0 = W, y0 = H, x1 = -1, y1 = -1;
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) if (pared[y * W + x]) { if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; }
  if (x1 < 0) return {vacio: true};
  const mg = Math.round(Math.max(x1 - x0, y1 - y0) * 0.12) + 4;
  x0 -= mg; y0 -= mg; x1 += mg; y1 += mg;
  const W2 = x1 - x0 + 1, H2 = y1 - y0 + 1, p2 = new Uint8Array(W2 * H2);
  for (let y = 0; y < H2; y++) for (let x = 0; x < W2; x++) {
    const xs = x + x0, ys = y + y0;
    if (xs >= 0 && ys >= 0 && xs < W && ys < H) p2[y * W2 + x] = pared[ys * W + xs];
  }
  W = W2; H = H2; pared = p2;
  // habitaciones: se cierran las puertas engordando las paredes, y cada hueco cerrado es una habitación
  const dist = plDistancia(pared, W, H), r3 = Math.max(6, Math.round(Math.max(W, H) * P.puertas)) * 3;
  // el exterior primero, con las paredes muy engordadas (así la puerta de la calle, que es ancha, no
  // junta la casa con la calle); luego se devuelve hasta la pared
  const rg3 = Math.max(r3 * 2.2, Math.round(Math.max(W, H) * 0.06) * 3), fueraG = new Uint8Array(W * H);
  for (let i = 0; i < fueraG.length; i++) fueraG[i] = dist[i] > rg3 ? 1 : 0;
  const ext = new Uint8Array(W * H);
  {
    const {lab: le, info: ie} = plTrozos(fueraG, W, H, false);
    let cola = [];
    for (let i = 0; i < le.length; i++) if (le[i] && ie[le[i]].borde) { ext[i] = 1; cola.push(i); }
    for (let paso = 0; paso < rg3 / 3 + 2 && cola.length; paso++) {
      const sig = [];
      for (const i of cola) {
        const x = i % W, y = (i - x) / W;
        for (const [dx, dy] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
          const xx = x + dx, yy = y + dy;
          if (xx < 0 || yy < 0 || xx >= W || yy >= H) continue;
          const j = yy * W + xx;
          if (!ext[j] && !pared[j]) { ext[j] = 1; sig.push(j); }
        }
      }
      cola = sig;
    }
  }
  const libre = new Uint8Array(W * H);
  for (let i = 0; i < libre.length; i++) libre[i] = dist[i] > r3 && !ext[i] ? 1 : 0;
  const {lab, info} = plTrozos(libre, W, H, false);
  const minimo = W * H * 0.004, nuevo = new Int32Array(info.length);
  const salas = [];
  for (const t of info) {
    if (!t || t.borde || t.tam < minimo) continue;
    salas.push({id: salas.length + 1, tam: t.tam, cx: t.sx / t.tam, cy: t.sy / t.tam});
    nuevo[t.n] = salas.length;
  }
  // devolver a cada habitación lo que se comió al engordar las paredes (hasta la pared de verdad)
  const sala = new Int32Array(W * H);
  let cola = [];
  for (let i = 0; i < lab.length; i++) if (lab[i] && nuevo[lab[i]]) { sala[i] = nuevo[lab[i]]; cola.push(i); }
  for (let paso = 0; paso < r3 / 3 + 2 && cola.length; paso++) {
    const sig = [];
    for (const i of cola) {
      const x = i % W, y = (i - x) / W;
      for (const [dx, dy] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
        const xx = x + dx, yy = y + dy;
        if (xx < 0 || yy < 0 || xx >= W || yy >= H) continue;
        const j = yy * W + xx;
        if (!sala[j] && !pared[j] && !ext[j]) { sala[j] = sala[i]; sig.push(j); }
      }
    }
    cola = sig;
  }
  // punto de cada habitación: el más lejos de sus bordes (ahí va su nombre)
  const fuera = new Uint8Array(W * H);
  for (let i = 0; i < fuera.length; i++) fuera[i] = sala[i] ? 0 : 1;
  const hondo = plDistancia(fuera, W, H);
  for (const s of salas) s.hondo = -1;
  for (let i = 0; i < sala.length; i++) {
    const s = salas[sala[i] - 1];
    if (s && hondo[i] > s.hondo) { s.hondo = hondo[i]; s.px = i % W; s.py = (i - s.px) / W; }
  }
  return plRecortar({W, H, pared, sala, salas, hondo}, mg);
}
// quita el margen ancho que hizo falta para buscar el exterior (deja un 3 %)
function plRecortar(R, mg) {
  const {W, H} = R, m3 = Math.round(Math.max(W, H) * 0.03), q = Math.max(0, mg - m3);
  const W2 = W - 2 * q, H2 = H - 2 * q;
  if (q <= 0 || W2 < 10 || H2 < 10) return R;
  const corta = (a, T) => { const b = new T(W2 * H2); for (let y = 0; y < H2; y++) b.set(a.subarray((y + q) * W + q, (y + q) * W + q + W2), y * W2); return b; };
  for (const s of R.salas) { s.px -= q; s.py -= q; s.cx -= q; s.cy -= q; }
  return {W: W2, H: H2, pared: corta(R.pared, Uint8Array), sala: corta(R.sala, Int32Array), salas: R.salas, hondo: corta(R.hondo, Uint16Array)};
}

// ---------- dibujar
function plDibujo(R, opciones = {}) {
  const {W, H, pared, sala, salas} = R;
  const cv = document.createElement("canvas"); cv.width = W; cv.height = H;
  const ctx = cv.getContext("2d");
  ctx.fillStyle = "#0b1220"; ctx.fillRect(0, 0, W, H);
  const suelo = ctx.createImageData(W, H), d = suelo.data;
  const tinte = opciones.colores ? salas.map(s => plRGB(PL_COLORES[(s.id - 1) % PL_COLORES.length])) : null;
  for (let i = 0, j = 0; i < sala.length; i++, j += 4) {
    const s = sala[i];
    if (!s || (opciones.quitadas && opciones.quitadas.has(s))) continue;
    if (tinte) { const c = tinte[s - 1]; d[j] = 11 + c[0] * 0.22; d[j + 1] = 18 + c[1] * 0.22; d[j + 2] = 32 + c[2] * 0.22; }
    else { d[j] = 16; d[j + 1] = 27; d[j + 2] = 46; }
    d[j + 3] = 255;
  }
  ctx.putImageData(suelo, 0, 0);
  const pv = document.createElement("canvas"); pv.width = W; pv.height = H;
  const pc = pv.getContext("2d"), pi = pc.createImageData(W, H), q = pi.data;
  for (let i = 0, j = 0; i < pared.length; i++, j += 4) if (pared[i]) { q[j] = 56; q[j + 1] = 189; q[j + 2] = 248; q[j + 3] = 235; }
  pc.putImageData(pi, 0, 0);
  // brillo azul de las paredes (el efecto de la marca)
  const blur = Math.max(2, Math.round(Math.max(W, H) / 260));
  ctx.save(); ctx.globalAlpha = 0.85; ctx.filter = `blur(${blur * 2}px)`; ctx.drawImage(pv, 0, 0);
  ctx.filter = `blur(${blur}px)`; ctx.drawImage(pv, 0, 0); ctx.restore();
  ctx.drawImage(pv, 0, 0);
  // nombres
  const letra = Math.max(14, Math.round(Math.max(W, H) / 40));
  ctx.font = `600 ${letra}px system-ui, sans-serif`; ctx.textAlign = "center"; ctx.textBaseline = "middle";
  for (const s of salas) {
    if (opciones.quitadas && opciones.quitadas.has(s.id)) continue;
    const nombre = (opciones.nombres && opciones.nombres[s.id]) || "";
    if (!nombre) continue;
    ctx.fillStyle = "rgba(5,10,22,.65)";
    const w = ctx.measureText(nombre).width + letra;
    ctx.fillRect(s.px - w / 2, s.py - letra * 0.8, w, letra * 1.6);
    ctx.fillStyle = opciones.colores ? PL_COLORES[(s.id - 1) % PL_COLORES.length] : "rgba(186,205,230,.92)";
    ctx.fillText(nombre, s.px, s.py);
  }
  return cv;
}
function plRGB(h) { const n = parseInt(h.slice(1), 16); return [(n >> 16) & 255, (n >> 8) & 255, n & 255]; }
// la luz de una habitación: su suelo en cálido, difuminado (se pone encima del plano al encender sus luces)
function plCapaLuz(R, id) {
  const {W, H, sala} = R, f = 0.5, w = Math.max(1, Math.round(W * f)), h = Math.max(1, Math.round(H * f));
  const a = document.createElement("canvas"); a.width = W; a.height = H;
  const c = a.getContext("2d"), im = c.createImageData(W, H), d = im.data;
  for (let i = 0, j = 0; i < sala.length; i++, j += 4) if (sala[i] === id) { d[j] = 255; d[j + 1] = 196; d[j + 2] = 92; d[j + 3] = 92; }
  c.putImageData(im, 0, 0);
  const b = document.createElement("canvas"); b.width = w; b.height = h;
  const bc = b.getContext("2d"); bc.filter = `blur(${Math.max(2, Math.round(w / 120))}px)`; bc.drawImage(a, 0, 0, w, h);
  return b;
}
// sitios para las etiquetas dentro de una habitación: repartidos, lejos de la pared y de su nombre
function plSitios(R, s, n) {
  const {W, H, sala, hondo} = R;
  // hacia dentro (lejos de las paredes) y fuera de la franja de arriba, donde va el resumen del plano
  const paso = Math.max(4, Math.round(Math.sqrt(s.tam) / 14));
  const busca = (hondoMin, arriba) => {
    const c = [];
    for (let y = 0; y < H; y += paso) for (let x = 0; x < W; x += paso) {
      const i = y * W + x;
      if (sala[i] === s.id && hondo[i] >= hondoMin && y >= arriba) c.push([x, y]);
    }
    return c;
  };
  let cand = busca(s.hondo * 0.5, H * 0.14);
  if (cand.length < n + 1) cand = busca(s.hondo * 0.35, 0);
  if (!cand.length) cand = [[s.px, s.py]];
  // juntas debajo del nombre de la habitación, separadas entre sí lo justo para no taparse
  const lado = Math.max(W, H), sep = lado * 0.1, tx = s.px, ty = s.py + lado * 0.07;
  cand.sort((a, b) => Math.hypot(a[0] - tx, a[1] - ty) - Math.hypot(b[0] - tx, b[1] - ty));
  const elegidos = [[s.px, s.py]], out = [];
  for (let k = 0; k < n; k++) {
    let p = cand.find(c => elegidos.every(e => Math.hypot(c[0] - e[0], c[1] - e[1]) >= sep));
    if (!p) p = cand.find(c => elegidos.every(e => Math.hypot(c[0] - e[0], c[1] - e[1]) >= sep * 0.5)) || cand[k % cand.length];
    elegidos.push(p); out.push(p);
  }
  return out.map(([x, y]) => ({left: `${(x / W * 100).toFixed(1)}%`, top: `${(y / H * 100).toFixed(1)}%`}));
}

// ---------- qué aparatos van al plano y en qué habitación
function plUtil(id) {
  const d = dominio(id), e = est(id), dc = e?.attrs?.device_class || "", u = e?.attrs?.unit_of_measurement || "";
  if (!PL_UTILES.includes(d)) return false;
  if (d === "binary_sensor") return ["motion", "occupancy", "presence", "door", "window", "opening", "garage_door", "moisture", "smoke", "gas"].includes(dc);
  if (d === "sensor") return dc === "temperature" || dc === "humidity" || /°/.test(u);
  return true;
}
function plEsLuz(id) {
  const d = dominio(id);
  return d === "light" || (d === "switch" && /\b(luz|luces|light|lamp|l[aá]mpara|foco|plafon|plaf[oó]n|led)\b/i.test(est(id)?.nombre || id));
}
function plRepartir(salas, nombres, areaDe) {
  const ids = Object.keys(E).filter(plUtil), por = {};
  for (const s of salas) por[s.id] = [];
  for (const id of ids) {
    const area = plPlano(areaDe[id]), nom = plPlano(est(id)?.nombre || id);
    let s = salas.find(s => nombres[s.id] && area && plPlano(nombres[s.id]) === area);
    if (!s) s = salas.find(s => { const n = plPlano(nombres[s.id]); return n.length >= 3 && new RegExp(`\\b${n.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\b`).test(nom); });
    if (s) por[s.id].push(id);
  }
  return por;
}

// ---------- la ventana del creador
function abrirCreadorPlano(alAcabar) {
  const P = {img: null, giro: 0, angulo: null, sensible: 0.2, puertas: 0.022, R: null, nombres: {}, quitadas: new Set(), aparatos: null, areaDe: {}};
  let m = document.getElementById("pl-creador");
  if (!m) { m = el("div", "ed-modal"); m.id = "pl-creador"; m.setAttribute("role", "dialog"); m.setAttribute("aria-label", "Crear plano"); document.body.append(m); }
  m.hidden = false; m.innerHTML = "";
  const caja = el("div", "ed-caja pl-caja"); m.append(caja);
  const cerrar = () => { m.hidden = true; m.innerHTML = ""; };
  fetch("/api/dispositivos").then(r => r.json()).then(D => {
    for (const a of D.aparatos || []) for (const i of a.ids || []) if (a.area) P.areaDe[i] = a.area;
  }).catch(() => {});

  const cabeza = (txt, paso) => {
    caja.innerHTML = "";
    const c = el("div", "pl-cabeza");
    c.append(el("b", "", `Plano · ${paso}/3 · ${txt}`));
    const x = el("button", "btn mini", "✕"); x.type = "button"; x.title = "Cerrar sin crear"; x.onclick = cerrar; c.append(x);
    caja.append(c);
  };

  // paso 1: la foto
  function pasoFoto() {
    cabeza("La foto del plano", 1);
    caja.append(el("p", "pl-nota", "Elige una foto o imagen del plano: un papel fotografiado, el plano de la inmobiliaria o una captura. " +
      "Mejor recto, con luz y entero en la foto. Ella lo limpia, lo endereza y busca las habitaciones."));
    const inp = el("input"); inp.type = "file"; inp.accept = "image/*";
    const lab = el("label", "btn primario pl-elegir", "📷 Elegir la foto del plano"); lab.append(inp);
    inp.onchange = () => {
      const f = inp.files && inp.files[0]; if (!f) return;
      const url = URL.createObjectURL(f), img = new Image();
      img.onload = () => { P.img = img; P.giro = 0; P.angulo = null; pasoHabitaciones(); };
      img.onerror = () => aviso("No puedo abrir esa imagen. Prueba con una foto JPG o PNG.");
      img.src = url;
    };
    caja.append(lab);
  }

  // paso 2: dibujo limpio + habitaciones
  function calcular() {
    if (P.angulo === null) { P.angulo = 0; const a = plProcesar({...P, angulo: null}); P.angulo = a.angulo || 0; }
    P.R = plProcesar(P);
    P.nombres = {}; P.quitadas = new Set(); P.aparatos = null;
    if (P.R.vacio) return;
    // nombre por defecto: numeradas por tamaño (las sugerencias salen de las áreas de la casa)
    const orden = [...P.R.salas].sort((a, b) => b.tam - a.tam);
    orden.forEach((s, k) => { P.nombres[s.id] = `Habitación ${k + 1}`; });
  }
  function pasoHabitaciones(recalcular = true) {
    cabeza("Las habitaciones", 2);
    const espera = el("p", "pl-nota", "Limpiando el plano y buscando las habitaciones…"); caja.append(espera);
    setTimeout(() => {
      if (recalcular) { try { calcular(); } catch (e) { espera.textContent = "No he podido con esta imagen: " + e.message; return; } }
      espera.remove();
      if (!P.R || P.R.vacio) { caja.append(el("p", "pl-nota", "No veo paredes en esta imagen. Prueba con «Más sensible» o con otra foto.")); }
      const vista = el("div", "pl-vista"), lienzo = P.R && !P.R.vacio ? plDibujo(P.R, {colores: true, nombres: P.nombres, quitadas: P.quitadas}) : null;
      if (lienzo) { lienzo.className = "pl-lienzo"; vista.append(lienzo); }
      const lado = el("div", "pl-lado");
      const ajustes = el("div", "pl-ajustes");
      const bot = (txt, tit, fn) => { const b = el("button", "btn mini", txt); b.type = "button"; b.title = tit; b.onclick = fn; ajustes.append(b); };
      bot("⟳ Girar", "Girar el plano un cuarto de vuelta", () => { P.giro++; P.angulo = null; pasoHabitaciones(); });
      bot("Más sensible", "Coge paredes más finas o claras", () => { P.sensible = Math.max(0.05, P.sensible - 0.05); pasoHabitaciones(); });
      bot("Menos sensible", "Quita líneas que no son paredes", () => { P.sensible = Math.min(0.45, P.sensible + 0.05); pasoHabitaciones(); });
      bot("Juntar menos", "Si dos habitaciones salen juntas en una", () => { P.puertas = Math.min(0.05, P.puertas + 0.006); pasoHabitaciones(); });
      bot("Juntar más", "Si una habitación sale partida o falta", () => { P.puertas = Math.max(0.006, P.puertas - 0.006); pasoHabitaciones(); });
      bot("Otra foto", "Empezar con otra imagen", pasoFoto);
      lado.append(ajustes);
      const salas = P.R && !P.R.vacio ? P.R.salas : [];
      lado.append(el("p", "pl-nota", salas.length ? `He encontrado ${salas.length} ${salas.length === 1 ? "habitación" : "habitaciones"}. ` +
        "Pon el nombre a cada una (toca en el dibujo para ir a la suya). Quita lo que no sea una habitación." : "No encuentro habitaciones cerradas."));
      const dl = el("datalist"); dl.id = "pl-nombres";
      const areas = [...new Set(Object.values(P.areaDe))].sort();
      for (const n of areas) { const o = el("option"); o.value = n; dl.append(o); }
      lado.append(dl);
      const lista = el("div", "pl-salas"), campos = {};
      for (const s of salas) {
        const f = el("div", "pl-sala" + (P.quitadas.has(s.id) ? " quitada" : ""));
        const color = el("span", "pl-color"); color.style.background = PL_COLORES[(s.id - 1) % PL_COLORES.length];
        const t = el("input"); t.value = P.nombres[s.id] || ""; t.setAttribute("list", "pl-nombres"); t.placeholder = "Nombre";
        t.oninput = () => { P.nombres[s.id] = t.value.trim(); };
        t.onchange = () => pasoHabitaciones(false);
        const q = el("button", "btn mini", P.quitadas.has(s.id) ? "↺" : "✕"); q.type = "button";
        q.title = P.quitadas.has(s.id) ? "Volver a ponerla" : "No es una habitación";
        q.onclick = () => { P.quitadas.has(s.id) ? P.quitadas.delete(s.id) : P.quitadas.add(s.id); pasoHabitaciones(false); };
        f.append(color, t, q); lista.append(f); campos[s.id] = t;
      }
      lado.append(lista);
      if (lienzo) lienzo.onclick = ev => {
        const r = lienzo.getBoundingClientRect(), x = Math.floor((ev.clientX - r.left) / r.width * P.R.W), y = Math.floor((ev.clientY - r.top) / r.height * P.R.H);
        const s = P.R.sala[y * P.R.W + x];
        if (s && campos[s]) { campos[s].focus(); campos[s].select(); }
      };
      const sig = el("button", "btn primario", "Siguiente: aparatos →"); sig.type = "button";
      sig.disabled = !salas.some(s => !P.quitadas.has(s.id));
      sig.onclick = () => {
        for (const s of salas) if (!P.quitadas.has(s.id) && !(P.nombres[s.id] || "").trim()) return aviso("Falta el nombre de alguna habitación");
        pasoAparatos();
      };
      lado.append(sig);
      vista.append(lado); caja.append(vista);
    }, 30);
  }

  // paso 3: los aparatos de cada habitación
  function pasoAparatos() {
    cabeza("Los aparatos", 3);
    const salas = P.R.salas.filter(s => !P.quitadas.has(s.id));
    if (!P.aparatos) P.aparatos = plRepartir(salas, P.nombres, P.areaDe);
    caja.append(el("p", "pl-nota", "Esto es lo que va dentro de cada habitación (por su área o por su nombre). Quita o añade lo que quieras; " +
      "luego, en el plano, cada etiqueta se arrastra a su sitio."));
    const lista = el("div", "pl-aparatos");
    for (const s of salas) {
      const b = el("div", "pl-grupo");
      const t = el("div", "pl-grupo-t"); const color = el("span", "pl-color"); color.style.background = PL_COLORES[(s.id - 1) % PL_COLORES.length];
      t.append(color, el("b", "", esc(P.nombres[s.id])), el("small", "", `${P.aparatos[s.id].length} aparatos`)); b.append(t);
      for (const id of P.aparatos[s.id]) {
        const f = el("div", "pl-ap");
        f.append(el("span", "ico", icono(id)), el("span", "", esc(est(id)?.nombre || id)), el("small", "", plEsLuz(id) ? "ilumina la habitación" : ""));
        const q = el("button", "btn mini", "✕"); q.type = "button"; q.title = "Quitar de esta habitación";
        q.onclick = () => { P.aparatos[s.id] = P.aparatos[s.id].filter(x => x !== id); pasoAparatos(); };
        f.append(q); b.append(f);
      }
      if (typeof selectorAparato === "function") b.append(selectorAparato("", null, id => {
        for (const k in P.aparatos) P.aparatos[k] = P.aparatos[k].filter(x => x !== id);
        P.aparatos[s.id].push(id); pasoAparatos();
      }, "+ Añadir aparato (busca por nombre)"));
      lista.append(b);
    }
    caja.append(lista);
    const pie = el("div", "pl-pie");
    const atras = el("button", "btn", "← Habitaciones"); atras.type = "button"; atras.onclick = () => pasoHabitaciones(false);
    const crear = el("button", "btn primario", "Crear el plano"); crear.type = "button";
    crear.onclick = async () => {
      crear.disabled = true; crear.textContent = "Creando…";
      try { const cfg = await plCrear(P, salas); cerrar(); alAcabar(cfg); aviso("Plano creado. Arrastra las etiquetas si alguna no está en su sitio y pulsa Guardar", true); }
      catch (e) { crear.disabled = false; crear.textContent = "Crear el plano"; aviso("No se pudo crear el plano: " + e.message); }
    };
    pie.append(atras, crear); caja.append(pie);
  }

  pasoFoto();
}

async function plSubir(nombre, lienzo) {
  let c = lienzo;
  for (let k = 0; k < 4; k++) {
    const datos = c.toDataURL("image/png").split(",")[1];
    if (datos.length < 900000) {
      const j = await postJ("/api/plano/imagen", {nombre, png: datos});
      if (!j.ok) throw new Error(j.error || "no se guardó la imagen");
      return j.url;
    }
    const m = document.createElement("canvas"); m.width = Math.round(c.width * 0.75); m.height = Math.round(c.height * 0.75);
    m.getContext("2d").drawImage(c, 0, 0, m.width, m.height); c = m;
  }
  throw new Error("la imagen es demasiado grande");
}

async function plCrear(P, salas) {
  const base = "plano_" + Date.now().toString(36);
  const nombres = {}; for (const s of salas) nombres[s.id] = P.nombres[s.id].trim();
  const image = await plSubir(base, plDibujo(P.R, {nombres, quitadas: P.quitadas}));
  const elements = [], info = [];
  for (const s of salas) {
    const ids = P.aparatos[s.id] || [], sitios = plSitios(P.R, s, ids.length);
    ids.forEach((id, k) => {
      const e = est(id), dc = e?.attrs?.device_class || "";
      const etiqueta = dominio(id) === "sensor" && (dc === "temperature" || dc === "humidity" || /°/.test(e?.attrs?.unit_of_measurement || ""));
      const x = {type: etiqueta ? "state-label" : "state-icon", entity: id, style: sitios[k]};
      if (["light", "switch", "fan", "input_boolean"].includes(dominio(id))) x.tap_action = {action: "toggle"};
      elements.push(x);
    });
    const luces = ids.filter(plEsLuz);
    info.push({nombre: nombres[s.id], luces, capa: luces.length ? await plSubir(`${base}_s${s.id}`, plCapaLuz(P.R, s.id)) : ""});
  }
  return {type: "picture-elements", title: "Plano", image, elements, ialab_plano: {salas: info}};
}
