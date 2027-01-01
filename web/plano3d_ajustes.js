"use strict";
// Ajustes del Floorplan en 3D: todo lo que se ve se puede cambiar. Nada se guarda hasta pulsar «Guardar».
(async () => {
  const $ = (q) => document.querySelector(q), ID = (new URLSearchParams(location.search).get("p") || "").replace(/[^a-f0-9]/g, ""), svg = $("#plano"), panel = $("#panel");
  const M = 57 / 100;                                             // puntos del plano por centímetro
  const el = (t, c, txt) => { const e = document.createElement(t); if (c) e.className = c; if (txt != null) e.textContent = txt; return e; };
  const s = (t, a = {}, p) => { const e = document.createElementNS("http://www.w3.org/2000/svg", t); for (const k in a) e.setAttribute(k, a[k]); if (p) p.append(e); return e; };
  let P, E = {}, sel = null, util = "mover", mueble = "sofa", antes = [], luego = [], guardado = "", traza = null, tiempo;
  const dice = (t, mal) => { const a = $("#ayuda"); a.textContent = t || ""; a.className = mal ? "mal" : ""; clearTimeout(tiempo); if (mal) tiempo = setTimeout(guia, 5000); };
  const pide = async (u, d) => { const r = await fetch(u, d && { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(d) }), j = await r.json(); if (!r.ok || j.ok === false) throw Error(j.error || "no se pudo"); return j; };

  const TIPOS = { salon: "Salón", comedor: "Comedor", cocina: "Cocina", dormitorio: "Dormitorio", bano: "Baño", pasillo: "Pasillo", despacho: "Despacho", lavadero: "Lavadero", terraza: "Terraza", garaje: "Garaje", jardin: "Jardín", patio: "Patio", piscina: "Piscina", invernadero: "Invernadero", bodega: "Bodega", sotano: "Sótano", desvan: "Desván", vestidor: "Vestidor", otra_estancia: "Otro" };
  // nombre, ancho, fondo y alto en puntos del dibujo de cada mueble (los «casa_» llevan su medida; los demás, a escala de 80), y lo que mide de salida
  const CAT = {
    sofa: ["Sofá", 78, 73, 28, 115], casa_rinconera: ["Sofá en esquina", 146, 124, 26], sillon: ["Sillón", 65, 62, 82, 48], silla: ["Silla", 62, 62, 82, 27], mesa: ["Mesa con sillas", 76, 78, 34, 95], casa_mesa: ["Mesa de madera", 66, 59, 29], mesa_auxiliar: ["Mesa baja", 72, 54, 30, 44],
    casa_tele: ["Televisor", 46, 26, 43], televisor: ["Televisor con mueble", 79, 20, 68, 80], casa_aparador: ["Aparador", 70, 24, 100], armario: ["Armario bajo", 80, 21, 35, 80], casa_alto: ["Armario alto", 26, 75, 128], escritorio: ["Escritorio completo", 79, 62, 63, 80], casa_escritorio: ["Escritorio", 113, 27, 43],
    cama: ["Cama con mesitas", 78, 75, 26, 122], casa_cama: ["Cama", 94, 122, 28], planta: ["Planta", 45, 45, 75, 28], casa_radiador: ["Radiador", 43, 13, 24], casa_nevera: ["Nevera", 34, 36, 68], casa_encimera: ["Encimera", 60, 34, 30], casa_fregadero: ["Fregadero", 34, 45, 37], casa_fuegos: ["Placa", 34, 34, 31], lavadora: ["Lavadora", 75, 75, 66, 34],
    encimera: ["Cocina corta", 80, 19, 25, 110], casa_banera: ["Bañera", 40, 88, 27], inodoro: ["Inodoro", 74, 51, 51, 38], casa_vater: ["Inodoro con cisterna", 26, 36, 33], lavabo: ["Mueble de lavabo", 80, 44, 47, 50], casa_lavamanos: ["Lavabo", 32, 30, 34],
    coche: ["Coche", 68, 42, 31, 260], piscina: ["Piscina", 78, 62, 8, 230], invernadero: ["Invernadero", 78, 56, 45, 170], puerta_jardin: ["Puerta de jardín", 72, 8, 51, 90], casa_planta: ["Planta pequeña", 16, 16, 20], casa_lavadora: ["Lavadora de frente", 34, 34, 28], placa: ["Cocina de gas", 75, 75, 67, 34] };
  const FIJOS = ["casa_aparador", "casa_alto", "casa_nevera"];      // estos llevan la altura en «h»
  const CLASES = { temp: "Temperatura", pir: "Movimiento", contacto: "Puerta o ventana", otro: "Lo que marque" };
  const ICONOS = ["lightbulb", "ceiling-light", "floor-lamp", "desk-lamp", "wall-sconce", "led-strip-variant", "string-lights", "chandelier", "power-socket-eu", "fan", "television", "speaker", "thermometer", "water-percent", "motion-sensor", "door", "window-closed-variant", "blinds", "garage", "lock", "cctv", "fridge", "washing-machine", "stove", "robot-vacuum", "air-conditioner", "radiator", "water", "flash", "fire", "flower", "car", "pool", "bell"];

  const salas = () => P.elementos.filter((e) => e.grupo === "estancias"), huecos = () => P.elementos.filter((e) => e.grupo === "aberturas");
  const nombreAp = (id) => E[id]?.nombre || id, asp = () => (P.aspecto ||= {}), ver = () => (asp().ver ||= {});
  const dentro = (c, x, y) => { let d = false; for (let i = 0, j = c.length - 1; i < c.length; j = i++) if ((c[i][1] > y) !== (c[j][1] > y) && x < (c[j][0] - c[i][0]) * (y - c[i][1]) / (c[j][1] - c[i][1]) + c[i][0]) d = !d; return d; };
  const lejos = (c, x, y) => Math.min(...c.map(([a, b], i) => { const [u, v] = c[(i + 1) % c.length], l = (u - a) ** 2 + (v - b) ** 2 || 1, t = Math.max(0, Math.min(1, ((x - a) * (u - a) + (y - b) * (v - b)) / l)); return Math.hypot(a + t * (u - a) - x, b + t * (v - b) - y); }));
  const salaEn = (x, y) => { const l = salas(), i = l.findIndex((q) => dentro(q.contorno, x, y)); return i >= 0 ? i : l.map((q, k) => [lejos(q.contorno, x, y), k]).sort((a, b) => a[0] - b[0])[0][1]; };
  const centro = (c) => { let a = 0, x = 0, y = 0; c.forEach(([u, v], i) => { const [p, q] = c[(i + 1) % c.length], k = u * q - p * v; a += k; x += (u + p) * k; y += (v + q) * k; }); const g = [x / 3 / a, y / 3 / a]; if (dentro(c, ...g)) return g;
    let m = [-1]; const X = c.map((q) => q[0]), Y = c.map((q) => q[1]), x0 = Math.min(...X), y0 = Math.min(...Y), w = Math.max(...X) - x0, h = Math.max(...Y) - y0; for (let i = 1; i < 12; i++) for (let j = 1; j < 12; j++) { const p = [x0 + w * i / 12, y0 + h * j / 12]; if (dentro(c, ...p)) { const d = lejos(c, ...p); if (d > m[0]) m = [d, p]; } } return m[1] || c[0]; };
  const med = (m) => { const k = CAT[m.tipo] || ["", 70, 70, 40, 60]; return m.tipo.startsWith("casa_") ? [m.w, m.d, FIJOS.includes(m.tipo) ? m.h || k[3] : k[3] * (m.fz || 1)] : m.conjuntoTV ? [m.lado, m.lado * .17, m.lado * .7] : [k[1], k[2], k[3]].map((v, i) => v * m.lado / 80 * ([m.fx, m.fy, m.fz][i] || 1)); };
  const ponMed = (m, i, v) => { const k = CAT[m.tipo] || ["", 70, 70, 40, 60]; if (m.tipo.startsWith("casa_")) { if (i < 2) { m[i ? "d" : "w"] = v; m.lado = Math.max(m.w, m.d); } else if (FIJOS.includes(m.tipo)) m.h = v; else m.fz = v / k[3]; } else m[["fx", "fy", "fz"][i]] = v / (k[i + 1] * m.lado / 80); };

  const de = new URLSearchParams(location.search).get("de"); if (/^\d{1,3}$/.test(de || "")) { $("#atras").href = "/#" + de; $("#atras").lastChild.textContent = "Volver"; }
  // ------------------------------------------------ guardar, deshacer y volver
  const foto = () => JSON.stringify(P);
  const marca = () => { antes.push(foto()); if (antes.length > 60) antes.shift(); luego = []; };
  const estado = () => { $("#deshacer").disabled = !antes.length; $("#rehacer").disabled = !luego.length; $("#guardar").disabled = foto() === guardado; };
  const todo = () => { pinta(); muestra(); estado(); avisa3d(); };
  const cambia = (f) => { marca(); f(); todo(); };
  const obra = async (op) => { try { const r = await pide("/api/plano3d/obra", { plano: P, op }); marca(); P = r.plano; if (!["cambia_hueco", "techo"].includes(op.que)) sel = null; todo(); return true; } catch (e) { pinta(); dice(e.message[0].toUpperCase() + e.message.slice(1), true); return false; } };
  const salta = (de, a) => { if (!de.length) return; a.push(foto()); P = JSON.parse(de.pop()); sel = null; todo(); };
  $("#deshacer").onclick = () => salta(antes, luego); $("#rehacer").onclick = () => salta(luego, antes);
  $("#guardar").onclick = async () => { try { await pide("/api/plano3d/guardar", { id: ID, plano: P }); guardado = foto(); estado(); dice("Guardado. Ya se ve así en tu Floorplan."); } catch (e) { dice("No se ha guardado: " + e.message, true); } };
  addEventListener("beforeunload", (e) => { if (P && foto() !== guardado) e.preventDefault(); });
  addEventListener("keydown", (e) => {
    if (/INPUT|SELECT/.test(e.target.tagName)) return;
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") { e.preventDefault(); e.shiftKey ? salta(luego, antes) : salta(antes, luego); }
    else if (e.key === "Delete" && sel) quita(); else if (e.key === "Escape") { elige("mover"); sel = null; todo(); }
    else if (sel?.t === "mueble" && e.key.toLowerCase() === "r") cambia(() => { const m = P.muebles_propuestos[sel.i]; m.angle = ((m.angle || 0) + 15) % 360; });
  });

  // ------------------------------------------------ el 3D, sin guardar y sin tocar la casa
  const marco = $("#tresd"); let espera3d;
  const abre3d = () => { window.PLANO_PRUEBA = JSON.parse(foto()); marco.src = "/plano3d.html?prueba=1&p=" + ID + "&t=" + Date.now(); };
  const avisa3d = () => { if (marco.hidden) return; clearTimeout(espera3d); espera3d = setTimeout(abre3d, 500); };
  $("#ver").onclick = () => { marco.hidden = !marco.hidden; $("#ver span").textContent = marco.hidden ? "Ver en 3D" : "Ver el plano"; $("#ver i").className = "mdi mdi-" + (marco.hidden ? "cube-outline" : "floor-plan"); marco.hidden ? (marco.src = "about:blank") : abre3d(); guia(); muestra(); };

  // ------------------------------------------------ herramientas
  const UTIL = [["mover", "cursor-move", "Mover"], ["pared", "wall", "Pared"], ["borra", "eraser", "Quitar pared"], ["puerta", "door", "Puerta"], ["ventana", "window-closed-variant", "Ventana"], ["mueble", "sofa", "Mueble"], ["aparato", "lightbulb-on-outline", "Luz o sensor"], ["aspecto", "palette", "Aspecto"]];
  const GUIA = { mover: "Toca algo para cambiarlo, o arrástralo para moverlo.", pared: "Arrastra de un punto a otro para levantar la pared.", borra: "Arrastra por encima del trozo de pared que quieres quitar.", puerta: "Toca la pared donde va la puerta.", ventana: "Toca la pared donde va la ventana.", mueble: "Elige el mueble y toca donde va.", aparato: "Elige el aparato y toca donde va.", aspecto: "" };
  const guia = () => dice(marco.hidden ? GUIA[util] : "Así queda. Desde aquí no se enciende nada de tu casa.");
  const elige = (u) => { util = u; if (u !== "mover") sel = null; if (!marco.hidden && u !== "aspecto") $("#ver").click(); svg.classList.toggle("pone", !["mover", "aspecto"].includes(u)); [...$("#util").children].forEach((b) => b.setAttribute("aria-pressed", b.dataset.u === u)); guia(); pinta(); muestra(); };
  UTIL.forEach(([u, i, t]) => { const b = el("button"); b.dataset.u = u; b.append(el("i", "mdi mdi-" + i), el("span", null, t)); b.onclick = () => elige(u); $("#util").append(b); });

  // ------------------------------------------------ el dibujo
  let vista = null; const encuadra = () => { const x = P.perimetro.map((q) => q[0]), y = P.perimetro.map((q) => q[1]), a = Math.min(...x) - 40, b = Math.min(...y) - 40; vista = [a, b, Math.max(...x) + 40 - a, Math.max(...y) + 40 - b]; };
  const punto = (e) => { const m = svg.getScreenCTM().inverse(), p = new DOMPoint(e.clientX, e.clientY).matrixTransform(m); return [p.x, p.y]; };
  const tinte = (q) => q.foto?.detecciones?.suelo?.color || (q.tiles ? "#c9d3da" : "#d9b98f");
  function pinta() {
    svg.setAttribute("viewBox", vista.join(" ")); svg.replaceChildren(); const u = vista[2] / Math.max(300, svg.clientWidth), es = (t, i) => sel?.t === t && sel.i === i;
    salas().forEach((q, i) => { s("polygon", { points: q.contorno.map((p) => p.join()).join(" "), fill: tinte(q), class: "sala" + (es("sala", i) ? " sel" : ""), "data-t": "sala", "data-i": i }, svg); });
    P.walls3d.forEach((w) => s("path", { d: w.map((r) => "M" + r.map((p) => p.join()).join("L") + "Z").join(""), class: "muro", "fill-rule": "evenodd", style: asp().pared ? "fill:" + asp().pared : "" }, svg));
    P.muebles_propuestos.forEach((m, i) => { const [w, d] = med(m), g = s("g", { transform: `translate(${m.x} ${m.y}) rotate(${m.angle || 0})`, class: es("mueble", i) ? "sel" : "", "data-t": "mueble", "data-i": i }, svg), r = s("rect", { x: -w / 2, y: m.conjuntoTV ? 0 : -d / 2, width: w, height: d, rx: 3, class: "mue" }, g); if (m.color) r.style.fill = m.color; const t = s("text", { "font-size": Math.max(6, Math.min(10, 10 * u + 3)), y: 3 }, g); if (w > 30 || es("mueble", i)) t.textContent = CAT[m.tipo]?.[0] || ""; });
    huecos().forEach((h, i) => { const [x, y, w, , a] = h.rect, g = s("g", { transform: `translate(${x} ${y}) rotate(${a})`, class: es("hueco", i) ? "sel" : "", "data-t": "hueco", "data-i": i }, svg); s("rect", { x: -w / 2, y: -6, width: w, height: 12, fill: h.tipo === "ventana" ? "#7dd3fc" : "#e8a35c", stroke: "#334155", class: "hue", rx: 1.5 }, g);
      if (h.tipo === "puerta") s("line", { x1: w / 2, y1: 0, x2: w / 2 - w * Math.cos((h.apertura || 0) * Math.PI / 180), y2: -w * Math.sin((h.apertura || 0) * Math.PI / 180), stroke: "#8a4b16", "stroke-width": 2.4, "pointer-events": "none" }, g); });
    salas().forEach((q) => { const [x, y] = centro(q.contorno); s("text", { x, y, "font-size": Math.max(9, 14 * u), "font-weight": 700, style: "paint-order:stroke;stroke:#ffffffb0;stroke-width:3px" }, svg).textContent = q.nombre; });
    const T = 24 * u, ap = (q, i, t, icono) => { const f = s("foreignObject", { x: q.x - T / 2, y: q.y - T / 2, width: T, height: T, class: "ap " + t + (es(t, i) ? " sel" : ""), "data-t": t, "data-i": i }, svg), d = el("div"); d.style.cssText = `zoom:${u}`; d.append(el("i", "mdi mdi-" + icono)); d.title = nombreAp(q.id); f.append(d); };
    P.etiquetas.forEach((q, i) => ap(q, i, "etiqueta", q.icono || { temp: "thermometer", pir: "motion-sensor", contacto: q.puerta ? "door" : "window-closed-variant" }[q.clase] || "gauge"));
    P.luces_propuestas.forEach((q, i) => ap(q, i, "luz", q.icono || "lightbulb"));
    if (traza) s("line", { x1: traza[0][0], y1: traza[0][1], x2: traza[1][0], y2: traza[1][1], stroke: util === "borra" ? "#ef4444" : "#14b8a6", "stroke-width": util === "borra" ? 14 : 7, "stroke-opacity": .75, "stroke-linecap": "round" }, svg);
  }
  // la pared nueva sale recta y se pega a las esquinas cercanas
  const imán = (p, o) => { let [x, y] = p; const r = vista[2] / svg.clientWidth * 12, e = P.walls3d.flat(2).map((q) => [Math.hypot(q[0] - x, q[1] - y), q]).sort((a, b) => a[0] - b[0])[0]; if (e && e[0] < r) return e[1].slice(); if (o) { const a = Math.atan2(y - o[1], x - o[0]), k = Math.round(a / (Math.PI / 12)) * Math.PI / 12; if (Math.abs(a - k) < .09) { const l = Math.hypot(x - o[0], y - o[1]); x = o[0] + l * Math.cos(k); y = o[1] + l * Math.sin(k); } } return [x, y]; };
  const COSA = { mueble: () => P.muebles_propuestos, luz: () => P.luces_propuestas, etiqueta: () => P.etiquetas, hueco: huecos }; let coge = null; const dedos = new Map();
  svg.onpointerdown = (e) => {
    svg.setPointerCapture(e.pointerId); dedos.set(e.pointerId, [e.clientX, e.clientY]); if (dedos.size === 2) { const [a, b] = [...dedos.values()]; coge = { pinza: Math.hypot(a[0] - b[0], a[1] - b[1]), v: vista.slice(), p: punto({ clientX: (a[0] + b[0]) / 2, clientY: (a[1] + b[1]) / 2 }) }; traza = null; return; }
    const p = punto(e), n = e.target.closest("[data-t]");
    if (util === "pared" || util === "borra") { const q = util === "pared" ? imán(p) : p; traza = [q, q]; return; }
    if (["puerta", "ventana"].includes(util)) { obra({ que: "hueco", tipo: util, x: p[0], y: p[1] }).then((ok) => { if (ok) { sel = { t: "hueco", i: huecos().length - 1 }; todo(); } }); return; }
    if (util === "mueble") { const k = CAT[mueble], c = mueble.startsWith("casa_"); cambia(() => { P.muebles_propuestos.push({ tipo: mueble, x: r1(p[0]), y: r1(p[1]), angle: 0, estancia: salaEn(...p), ...(c ? { w: k[1], d: k[2], lado: Math.max(k[1], k[2]) } : { lado: k[4] }) }); sel = { t: "mueble", i: P.muebles_propuestos.length - 1 }; }); util = "mover"; const i = sel; elige("mover"); sel = i; todo(); return; }
    if (util === "aparato") { ponAparato(p); return; }
    if (n) { const t = n.dataset.t, i = +n.dataset.i; sel = { t, i }; if (util === "aspecto") { const q = sel; elige("mover"); sel = q; } if (COSA[t]) { const q = COSA[t]()[i], o = t === "hueco" ? q.rect : [q.x, q.y]; coge = { t, i, de: p, x: o[0], y: o[1], era: foto() }; } else coge = { fondo: [e.clientX, e.clientY], v: vista.slice() }; pinta(); muestra(); }
    else { coge = { fondo: [e.clientX, e.clientY], v: vista.slice(), nada: true }; }
  };
  const r1 = (v) => Math.round(v * 10) / 10;
  svg.onpointermove = (e) => {
    if (dedos.has(e.pointerId)) dedos.set(e.pointerId, [e.clientX, e.clientY]); const p = punto(e);
    if (traza) { traza[1] = util === "pared" ? imán(p, traza[0]) : p; pinta(); return; } if (!coge) return;
    if (coge.pinza) { const [a, b] = [...dedos.values()]; if (b) zoom(coge.pinza / Math.max(20, Math.hypot(a[0] - b[0], a[1] - b[1])), coge.p, coge.v); return; }
    if (coge.fondo) { const k = 1 / svg.getScreenCTM().a, dx = e.clientX - coge.fondo[0], dy = e.clientY - coge.fondo[1]; if (Math.hypot(dx, dy) > 4) { coge.mueve = true; vista = [coge.v[0] - dx * k, coge.v[1] - dy * k, coge.v[2], coge.v[3]]; svg.setAttribute("viewBox", vista.join(" ")); } return; }
    const dx = p[0] - coge.de[0], dy = p[1] - coge.de[1]; if (!coge.mueve && Math.hypot(dx, dy) < vista[2] / svg.clientWidth * 4) return; coge.mueve = true; const q = COSA[coge.t]()[coge.i];
    if (coge.t === "hueco") { q.rect[0] = coge.x + dx; q.rect[1] = coge.y + dy; } else { q.x = r1(coge.x + dx); q.y = r1(coge.y + dy); } pinta();
  };
  svg.onpointerup = svg.onpointercancel = async (e) => {
    dedos.delete(e.pointerId); const c = coge, t = traza; coge = traza = null;
    if (t) { if (e.type === "pointerup" && Math.hypot(t[0][0] - t[1][0], t[0][1] - t[1][1]) > 6) await obra({ que: util === "pared" ? "pared" : "borra_pared", a: t[0], b: t[1] }); pinta(); return; }
    if (c?.nada && !c.mueve) { sel = null; pinta(); muestra(); } if (!c?.t || !c.mueve) return;
    if (c.t === "hueco") { const q = huecos()[c.i].rect, a = { x: q[0], y: q[1] }; P = JSON.parse(c.era); await obra({ que: "cambia_hueco", n: c.i, ...a }); return; }
    antes.push(c.era); luego = []; const q = COSA[c.t]()[c.i], n = salaEn(q.x, q.y); if (c.t === "etiqueta") q.sala = n; else { q.estancia = n; if (c.t === "luz") q.estanciaId = salas()[n].id; } todo();
  };
  const zoom = (k, p, v = vista) => { const w = Math.min(8000, Math.max(80, v[2] * k)); k = w / v[2]; vista = [p[0] - (p[0] - v[0]) * k, p[1] - (p[1] - v[1]) * k, w, v[3] * k]; pinta(); };
  svg.onwheel = (e) => { e.preventDefault(); zoom(Math.exp(e.deltaY * .0012), punto(e)); }; svg.ondblclick = (e) => { if (!e.target.closest("[data-t]")) { encuadra(); pinta(); } }; addEventListener("resize", () => P && pinta());

  // ------------------------------------------------ el panel de la derecha
  const campo = (t, n) => { const l = el("label", "c"); l.append(el("span", null, t), n); panel.append(l); return n; };
  const texto = (t, v, f, a = {}) => { const i = Object.assign(el("input"), { value: v ?? "" }, a); if (a.lista) i.setAttribute("list", a.lista); i.onchange = () => cambia(() => f(i.value.trim())); return campo(t, i); };
  const numero = (t, v, min, max, f, paso = 1) => { const i = Object.assign(el("input"), { type: "number", min, max, step: paso, value: +(Math.round(v / paso) * paso).toFixed(2) }); i.onchange = () => { const n = Math.min(max, Math.max(min, +i.value)); if (Number.isFinite(n)) cambia(() => f(n)); }; return campo(t, i); };
  const desliza = (t, v, min, max, f, paso = 1) => { const i = Object.assign(el("input"), { type: "range", min, max, step: paso, value: v }); i.onchange = () => cambia(() => f(+i.value)); return campo(t, i); };
  const opcion = (t, v, o, f) => { const i = el("select"); for (const k in o) { const x = el("option", null, o[k]); x.value = k; i.append(x); } i.value = v; i.onchange = () => f(i.value); return campo(t, i); };
  const marcaSi = (t, v, f) => { const i = Object.assign(el("input"), { type: "checkbox", checked: v }); i.onchange = () => cambia(() => f(i.checked)); return campo(t, i); };
  const color = (t, v, base, f) => { const d = el("div", "dos"), i = Object.assign(el("input"), { type: "color", value: /^#[0-9a-f]{6}$/i.test(v || "") ? v : base }); i.onchange = () => cambia(() => f(i.value)); d.append(i); if (v) { const b = el("button", "b", "El de siempre"); b.onclick = (e) => { e.preventDefault(); cambia(() => f(null)); }; d.append(b); } return campo(t, d); };
  const boton = (t, i, f, c = "", donde = panel) => { const b = el("button", "b " + c); b.append(el("i", "mdi mdi-" + i), el("span", null, t)); b.onclick = f; donde.append(b); return b; };
  const pon = (o, k, v) => { if (v == null || v === "") delete o[k]; else o[k] = v; };
  const icono = (q) => { panel.append(el("h3", null, "Icono")); const d = el("div", "iconos"); ICONOS.forEach((n) => { const b = el("button"); b.title = n; b.setAttribute("aria-pressed", q.icono === n); b.append(el("i", "mdi mdi-" + n)); b.onclick = () => cambia(() => pon(q, "icono", q.icono === n ? null : n)); d.append(b); }); panel.append(d); };
  const libres = () => { const ya = new Set([...P.luces_propuestas, ...P.etiquetas].map((q) => q.id)), d = $("#aparatos"); d.replaceChildren(); Object.keys(E).filter((k) => !ya.has(k) && !E[k].oculta).sort((a, b) => nombreAp(a).localeCompare(nombreAp(b))).forEach((k) => { const o = el("option"); o.value = k; o.label = nombreAp(k); d.append(o); }); };
  const cual = (v) => E[v] ? v : Object.keys(E).find((k) => nombreAp(k).toLowerCase() === v.toLowerCase());
  const claseDe = (id) => { const d = id.split(".")[0], a = E[id]?.attrs || {}, c = E[id]?.clase_propia || a.device_class; return ["light", "switch", "fan", "input_boolean"].includes(d) ? "luz" : d === "cover" || ["door", "window", "opening", "garage_door"].includes(c) ? "contacto" : ["motion", "occupancy", "presence"].includes(c) ? "pir" : c === "temperature" || /°/.test(a.unit_of_measurement || "") ? "temp" : "otro"; };
  const cambiaAparato = (q) => texto("Aparato", q.id, (v) => { const k = cual(v); if (!k || [...P.luces_propuestas, ...P.etiquetas].some((o) => o !== q && o.id === k)) { dice(k ? "Ese aparato ya está puesto" : "No encuentro ese aparato", true); return; } q.id = k; if ("entidad" in q) q.entidad = k; }, { lista: "aparatos" });
  let nuevo = "";
  const ponAparato = (p) => { const id = cual(nuevo); if (!id) { dice("Elige antes el aparato en la lista", true); return; } const c = claseDe(id), n = salaEn(...p); let i;
    cambia(() => { if (c === "luz") { P.luces_propuestas.push({ id, entidad: id, estancia: n, estanciaId: salas()[n].id, x: r1(p[0]), y: r1(p[1]), on: false }); i = { t: "luz", i: P.luces_propuestas.length - 1 }; } else { P.etiquetas.push({ id, clase: c, x: r1(p[0]), y: r1(p[1]), sala: n, puerta: /door|garage/.test(E[id]?.attrs?.device_class || "") }); i = { t: "etiqueta", i: P.etiquetas.length - 1 }; } }); nuevo = ""; elige("mover"); sel = i; todo(); };
  const techo = () => +P.altura_metros || 2.5;
  const quita = () => { if (!sel) return; const { t, i } = sel; if (t === "hueco") return obra({ que: "quita_hueco", n: i }); if (t === "sala") return obra({ que: "quita_cuarto", n: i }); cambia(() => { COSA[t]().splice(i, 1); sel = null; }); };

  function muestra() {
    const arriba = panel.scrollTop, era = panel.dataset.de, de = sel ? sel.t + sel.i : util; panel.replaceChildren(); libres(); const tit = (i, t) => { const h = el("h2"); h.append(el("i", "mdi mdi-" + i), el("span", null, t)); panel.append(h); };
    if (sel?.t === "sala") {
      const q = salas()[sel.i], d = () => ((q.foto ||= {}).detecciones ||= {}); tit("floor-plan", "Cuarto"); texto("Nombre", q.nombre, (v) => { if (v) q.nombre = v.slice(0, 60); });
      opcion("Qué es", q.tipo, { ...TIPOS, ...(TIPOS[q.tipo] ? {} : { [q.tipo]: q.tipo }) }, (v) => cambia(() => { q.tipo = v; }));
      opcion("Suelo", q.tiles ? "b" : "m", { m: "Madera", b: "Baldosa" }, (v) => cambia(() => { if (v === "b") q.tiles = [q.contorno]; else delete q.tiles; }));
      color("Color del suelo", q.foto?.detecciones?.suelo?.color, "#b98d62", (v) => { if (v) d().suelo = { color: v }; else delete d().suelo; }); color("Color de pared", q.foto?.detecciones?.pared?.color, "#eee4d4", (v) => { if (v) d().pared = { color: v }; else delete d().pared; });
      { const n = sel.i, suyo = P.alturas_estancias?.[q.id], i = Object.assign(el("input"), { type: "number", min: 1.8, max: 6, step: .05, value: suyo || techo() }); i.onchange = () => { const m = +i.value; if (m) obra({ que: "techo", n, metros: m === techo() ? null : m }); }; campo("Altura del techo (m)", i); if (suyo) boton("La de toda la casa", "restore", () => obra({ que: "techo", n }), "ancho"); }
      if (salas().length > 1) { const o = { "": "Elige cuál…" }; salas().forEach((x, i) => { if (i !== sel.i) o[i] = x.nombre; }); const a = sel.i; opcion("Unirlo con", "", o, (v) => v && obra({ que: "une_cuartos", a, b: +v })); }
      panel.append(el("h3", null, "Lo que hay dentro")); const l = el("div", "lista"); panel.append(l); const pone = (t, i, ic, n) => { const b = el("button"); b.append(el("i", "mdi mdi-" + ic), el("span", null, n)); b.onclick = () => { sel = { t, i }; todo(); }; l.append(b); }; const n = sel.i;
      P.luces_propuestas.forEach((x, i) => x.estancia === n && pone("luz", i, "lightbulb", x.nombrePropio || nombreAp(x.id))); P.etiquetas.forEach((x, i) => x.sala === n && pone("etiqueta", i, "gauge", x.nombrePropio || nombreAp(x.id))); P.muebles_propuestos.forEach((x, i) => x.estancia === n && pone("mueble", i, "sofa", CAT[x.tipo]?.[0] || x.tipo));
      const f = el("div", "fila2"); panel.append(f); boton("Quitar este cuarto", "delete", quita, "mal", f);
    } else if (sel?.t === "mueble") {
      const m = P.muebles_propuestos[sel.i], [w, d, h] = med(m), o = {}; for (const k in CAT) o[k] = CAT[k][0]; tit("sofa", "Mueble");
      opcion("Qué es", m.tipo, o, (v) => cambia(() => { const [a, b] = med(m), k = CAT[v]; for (const x of ["w", "d", "h", "fx", "fy", "fz", "conjuntoTV", "alto", "estantes"]) delete m[x]; m.tipo = v; if (v.startsWith("casa_")) { m.w = k[1]; m.d = k[2]; m.lado = Math.max(m.w, m.d); } else m.lado = k[4]; }));
      numero("Ancho (cm)", w / M, 10, 1200, (v) => ponMed(m, 0, v * M)); numero("Fondo (cm)", d / M, 5, 1200, (v) => ponMed(m, 1, v * M)); numero("Alto (cm)", h / M, 3, 260, (v) => ponMed(m, 2, v * M)); numero("Giro (grados)", m.angle || 0, -360, 360, (v) => { m.angle = v; });
      const g = el("div", "fila2"); panel.append(g); const gira = (a) => cambia(() => { m.angle = (((m.angle || 0) + a) % 360 + 360) % 360; }); boton("15°", "rotate-left", () => gira(-15), "", g); boton("90°", "rotate-right", () => gira(90), "", g); boton("15°", "rotate-right", () => gira(15), "", g);
      color("Color", m.color, "#8f9aa5", (v) => pon(m, "color", v)); const f = el("div", "fila2"); panel.append(f); boton("Otro igual", "content-copy", () => cambia(() => { P.muebles_propuestos.push({ ...JSON.parse(JSON.stringify(m)), x: m.x + 22, y: m.y + 22 }); sel = { t: "mueble", i: P.muebles_propuestos.length - 1 }; }), "", f); boton("Quitar", "delete", quita, "mal", f);
    } else if (sel?.t === "luz") {
      const q = P.luces_propuestas[sel.i]; tit("lightbulb", q.nombrePropio || nombreAp(q.id)); cambiaAparato(q); texto("Nombre que sale", q.nombrePropio, (v) => pon(q, "nombrePropio", v.slice(0, 60)), { placeholder: nombreAp(q.id) });
      color("Color de la luz", q.color, "#ffce8b", (v) => pon(q, "color", v)); desliza("Cuánto alumbra", q.fuerza || 1, .2, 3, (v) => { q.fuerza = v; }, .1); icono(q); const f = el("div", "fila2"); panel.append(f); boton("Quitar del plano", "delete", quita, "mal", f);
    } else if (sel?.t === "etiqueta") {
      const q = P.etiquetas[sel.i]; tit("gauge", q.nombrePropio || nombreAp(q.id)); cambiaAparato(q); texto("Nombre que sale", q.nombrePropio, (v) => pon(q, "nombrePropio", v.slice(0, 60)), { placeholder: nombreAp(q.id) }); opcion("Qué enseña", q.clase, CLASES, (v) => cambia(() => { q.clase = v; }));
      if (q.clase === "contacto") opcion("Dónde está", q.puerta ?? q.id.includes("puerta") ? "p" : "v", { p: "En una puerta", v: "En una ventana" }, (v) => cambia(() => { q.puerta = v === "p"; })); icono(q); const f = el("div", "fila2"); panel.append(f); boton("Quitar del plano", "delete", quita, "mal", f);
    } else if (sel?.t === "hueco") {
      const h = huecos()[sel.i], n = sel.i; tit(h.tipo === "puerta" ? "door" : "window-closed-variant", h.tipo === "puerta" ? "Puerta" : "Ventana"); opcion("Qué es", h.tipo, { puerta: "Puerta", ventana: "Ventana" }, (v) => obra({ que: "cambia_hueco", n, tipo: v }));
      const i = Object.assign(el("input"), { type: "number", min: 35, max: 550, value: Math.round(h.rect[2] / M) }); i.onchange = () => obra({ que: "cambia_hueco", n, ancho: +i.value * M }); campo("Ancho (cm)", i);
      if (h.tipo === "puerta") { desliza("Cuánto se abre", Math.abs(h.apertura || 0), 0, 90, (v) => { h.apertura = (Math.sign(h.apertura) || 1) * v; }); color("Color", h.color, "#cd9c6c", (v) => pon(h, "color", v)); const g = el("div", "fila2"); panel.append(g); boton("Abrir al otro lado", "flip-vertical", () => cambia(() => { h.apertura = -(h.apertura || 45); }), "", g); boton("Bisagra al otro lado", "flip-horizontal", () => cambia(() => { h.rect[4] = (h.rect[4] + 360) % 360 >= 180 ? h.rect[4] - 180 : h.rect[4] + 180; h.apertura = -(h.apertura || 0); }), "", g); }
      const f = el("div", "fila2"); panel.append(f); boton("Quitar y tapar la pared", "delete", quita, "mal", f);
    } else if (util === "mueble") {
      tit("sofa", "Mueble nuevo"); const g = el("div", "cat"); for (const k in CAT) { const b = el("button", "b" + (k === mueble ? " si" : ""), CAT[k][0]); b.onclick = () => { mueble = k; muestra(); }; g.append(b); } panel.append(g);
    } else if (util === "aparato") {
      tit("lightbulb-on-outline", "Luz o sensor nuevo"); panel.append(el("p", "d", "Escribe el nombre del aparato, elígelo en la lista y toca en el plano donde va. Vale cualquiera de tu casa.")); const i = Object.assign(el("input"), { value: nuevo, placeholder: "Busca el aparato" }); i.setAttribute("list", "aparatos"); i.oninput = () => { nuevo = i.value.trim(); }; campo("Aparato", i);
    } else {
      const a = asp(), v = ver(); tit("palette", "Aspecto"); color("Paredes", a.pared, "#eee4d4", (x) => pon(a, "pared", x)); color("Borde de arriba", a.canto, "#fffaef", (x) => pon(a, "canto", x)); color("Puertas", a.puerta, "#cd9c6c", (x) => pon(a, "puerta", x)); color("Marcos", a.marco, "#b58a62", (x) => pon(a, "marco", x)); color("Fondo", a.detras, "#1c252d", (x) => pon(a, "detras", x));
      numero("Altura del techo (m)", techo(), 1.8, 6, (x) => { P.altura_metros = Math.round(x * 100) / 100; }, .05); numero("Alto de las paredes (cm)", (a.alto || 42) / M, 20, 260, (x) => { a.alto = r1(x * M); }); marcaSi("Pared alta al fondo", a.fondo !== false, (x) => { a.fondo = x; }); desliza("Luz del día", a.dia ?? 7, 0, 100, (x) => { a.dia = x; });
      panel.append(el("h3", null, "Lo que se ve")); for (const [k, t] of [["muebles", "Muebles"], ["temp", "Temperaturas"], ["pir", "Movimiento"], ["contacto", "Puertas y ventanas"], ["otro", "Otros sensores"], ["resumen", "Resumen de arriba"], ["entrar", "Entrar en casa"], ["todo", "Encender y apagar todo"]]) marcaSi(t, v[k] !== false, (x) => { v[k] = x; }); marcaSi("Nombres de los cuartos", !!v.nombres, (x) => { v.nombres = x; });
      desliza("Tamaño de los iconos", a.tam || 1, .6, 1.8, (x) => { a.tam = x; }, .1); panel.append(el("h3", null, "Vista de inicio"));
      if (marco.hidden) panel.append(el("p", "d", "Pulsa «Ver en 3D», coloca la casa como te guste y vuelve aquí.")); else boton("Empezar siempre con esta vista", "camera", () => { const q = marco.contentWindow.document.querySelector("#sitio iframe")?.contentWindow?.casaVista?.(); if (!q) return dice("Espera a que se abra el 3D", true); marca(); for (const k in q) a[k] = Math.round(q[k] * 1000) / 1000; estado(); muestra(); dice("Empezará con esta vista."); }, "ancho");
      if (a.giro != null) boton("La vista de siempre", "restore", () => cambia(() => { delete a.giro; delete a.inclinacion; delete a.zoom; }), "ancho").style.marginTop = "8px";
      panel.append(el("h3", null, "Volver atrás")); const vuelve = (c, t) => async () => { if (!confirm(t)) return; try { const r = await pide("/api/plano3d/volver", { id: ID, cual: c }); marca(); P = r.plano; guardado = foto(); sel = null; encuadra(); todo(); dice("Hecho."); } catch (e) { dice(e.message[0].toUpperCase() + e.message.slice(1), true); } };
      boton("Lo último que guardé antes", "history", vuelve("anterior", "¿Volver a lo que había antes de guardar la última vez?"), "ancho"); boton("Como salió al principio", "backup-restore", vuelve("original", "¿Dejar el 3D como salió al principio? Lo de ahora se queda en «Lo último que guardé antes»."), "ancho mal").style.marginTop = "8px";
    }
    panel.scrollTop = era === de ? arriba : 0; panel.dataset.de = de;
  }

  try {
    const r = await fetch("/local/plano3d/" + ID + ".json?t=" + Date.now()); if (!r.ok) throw Error(); P = await r.json();
  } catch (_) { dice("No encuentro el 3D de esta casa", true); clearTimeout(tiempo); return; }
  try { E = await (await fetch("/api/estados")).json(); } catch (_) { /* sin la casa se puede dibujar igual */ }
  P.altas ||= []; P.muebles_propuestos ||= []; ver(); guardado = foto(); encuadra(); elige("mover"); estado();
})();
