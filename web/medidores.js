// Medidores: el aspecto de los relojes (aires y medidores de consumo) que se elige en «Editar → Medidores».
// Se guarda en la casa dentro del aspecto («medidores»): {"todos": {...}, "<entidad>": {...}}. Sin nada, se ven como siempre.
const MED_ESTILOS = ["Restablecer", "Columnas", "Panorámica", "Menú lateral", "Lista compacta", "Aurora"];
const MED_COLOR_ESTILO = ["", "#12bca9", "#e58b26", "#ab83ff", "#29bb82", "#26d4ef"];
const MED_BASE = {estilo: 0, color: "#20c9b0", auto: true, grosor: 9, tamano: 100, brillo: 3, marcas: true};

function medConfig(id, m) {
  m = m || (typeof TEMA === "object" && TEMA && TEMA.medidores) || {};
  const estilo = ["", "columnas", "panoramica", "lateral", "lista", "aurora"].indexOf(TEMA?.distribucion);
  return m[id] || m.todos || (estilo > 0 ? {...MED_BASE, estilo} : null);
}

// p = 0..100; val y sub = textos; acento = color propio del aparato (modo del aire, aviso del medidor)
function medDibujo(cfg, p, val, sub, acento, pequeno, apagado) {
  // apagado = true: gris y sin brillo; un aire encendido manda su color de modo (calor naranja, frío azul…)
  const s = cfg.estilo, w = cfg.grosor, g = cfg.brillo;
  const color = apagado === true ? "var(--muted)" : apagado === false && acento ? acento : cfg.auto ? (MED_COLOR_ESTILO[s] || acento || "var(--acento)") : cfg.color;
  const tinta = "var(--texto)", c = "currentColor";
  p = Math.min(100, Math.max(0, Number(p) || 0));
  let cuerpo = "";
  const raya = (d, trazo, ancho, extra = "") => { cuerpo += `<path d="${d}" stroke="${trazo}" stroke-width="${ancho}" fill="none" ${extra}/>`; };
  const texto = (y, t, tam) => { cuerpo += `<text x="90" y="${y}" text-anchor="middle" fill="${tinta}" font-size="${tam}" font-weight="500">${esc(String(t))}</text>`; };
  const brillo = apagado === true ? 'opacity=".45"' : `style="filter:drop-shadow(0 0 ${g}px currentColor)"`;
  let y = 95;
  if (s === 4) {
    raya("M17 106H163", c, w, 'opacity=".17"');
    if (p > 0) raya("M17 106H163", c, w, `pathLength="100" stroke-dasharray="${p} 100" ${brillo}`);
    if (cfg.marcas) for (let k = 0; k < 20; k++) raya(`M${17 + k * 7.3} 95v22`, "var(--surf)", 1.6);
    y = 80;
  } else {
    const ang = s === 2 ? 180 : s === 1 ? 340 : 260, cy = s === 2 ? 104 : 80, r = 65;
    const pt = (a, rr) => [90 + Math.sin(a * Math.PI / 180) * rr, cy - Math.cos(a * Math.PI / 180) * rr].map(n => n.toFixed(2)).join(" ");
    const d = `M${pt(-ang / 2, r)} A65 65 0 ${ang > 180 ? 1 : 0} 1 ${pt(ang / 2, r)}`;
    raya(d, c, w, 'opacity=".16"');
    if (p > 0) raya(d, c, w, `pathLength="100" stroke-linecap="round" stroke-dasharray="${p} 101" ${brillo}`);
    if (cfg.marcas) for (let k = 0; k <= 40; k++) { const a = ang * (k / 40 - .5); raya(`M${pt(a, 54)} L${pt(a, k % 5 ? 51 : 46)}`, c, k % 5 ? 1 : 2); }
    if (s === 2 || s === 3) {
      const a = ang * (p / 100 - .5);
      raya(`M90 ${cy} L${pt(a, 55)}`, c, 3, brillo);
      cuerpo += `<circle cx="90" cy="${cy}" r="5" fill="currentColor"/>`;
      y = s === 2 ? 133 : 120;
    } else if (s === 5) {
      cuerpo += `<circle cx="90" cy="80" r="41" fill="currentColor" opacity=".10"/>`;
      raya(`M${pt(ang * (p / 100 - .5), 65)}h.1`, "#fff", 6, 'stroke-linecap="round"');
    }
  }
  if (!pequeno) { texto(y, val, String(val).length > 5 ? 21 : 28); if (sub) texto(s === 1 ? 161 : s === 2 ? 151 : 146, sub, 11); }
  return `<svg viewBox="0 0 180 170" aria-hidden="true" style="color:${color};display:block;width:100%;height:auto;margin:auto;overflow:visible">${cuerpo}</svg>`;
}

function medCaja(cfg, svg, voz) {
  const d = el("div", "medidor");
  d.innerHTML = svg; d.style.maxWidth = Math.round(cfg.tamano * 2.15) + "px";
  d.setAttribute("role", "img"); d.setAttribute("aria-label", voz);
  return d;
}

// Los pintores de siempre, envueltos: si hay medidor elegido para esa entidad (o para todos), cambia el reloj
(() => {
  if (typeof PINTOR !== "object") return;
  const termo = PINTOR.thermostat, aguja = PINTOR.gauge;
  PINTOR.thermostat = function (c) {
    const t = termo.call(this, c), cfg = medConfig(c.entity), e = est(c.entity), aro = t.querySelector(".aro");
    if (!cfg || !e || !aro) return t;
    const a = e.attrs || {}, obj = a.temperature, min = a.min_temp ?? 16, max = a.max_temp ?? 30;
    const p = obj != null ? ((obj - min) / (max - min)) * 100 : 0;
    const modo = {heat: "#f97316", cool: "#38bdf8", dry: "#a78bfa", fan_only: "#94a3b8", heat_cool: "#34d399", auto: "#34d399"}[e.estado] || "";
    const sub = (T_ESTADO[e.estado] || e.estado) + (a.current_temperature != null ? " · ahora " + a.current_temperature + "°" : "");
    const caja = medCaja(cfg, medDibujo(cfg, p, obj != null ? obj + "°" : "—", sub, modo, false, e.estado === "off" ? true : modo ? false : undefined), (c.name || e.nombre || c.entity) + ": " + sub);
    if (e.estado === "off") { caja.classList.add("apagado"); caja.style.opacity = ".75"; }
    aro.replaceWith(caja);
    return t;
  };
  PINTOR.gauge = function (c) {
    const t = aguja.call(this, c), cfg = medConfig(c.entity), e = est(c.entity), g = t.querySelector(".gauge");
    if (!cfg || !g) return t;
    const v = Number(e?.estado), min = c.min ?? 0, max = c.max ?? 100;
    const p = isNaN(v) ? 0 : ((v - min) / (max - min)) * 100;
    let acento = "";
    if (c.severity) { const s = c.severity; acento = "#34d399"; if (s.yellow != null && v >= s.yellow) acento = "#fbbf24"; if (s.red != null && v >= s.red) acento = "#f87171"; }
    const estilo = cfg.estilo;
    g.innerHTML = medDibujo(cfg, p, isNaN(v) ? "—" : Math.round(v).toLocaleString(IDIOMA_LOCALE), e?.attrs?.unit_of_measurement || "", acento);
    if (acento) g.style.borderBottom = "3px solid " + acento;
    g.classList.add("medidor"); g.style.maxWidth = Math.round(cfg.tamano * 2.15) + "px"; g.dataset.estilo = estilo;
    return t;
  };
})();

// Todos los relojes del panel (de todas las pestañas), para elegir uno solo
function medLista() {
  const vistos = new Map();
  const mirar = c => {
    if (!c || typeof c !== "object") return;
    if ((c.type === "thermostat" || c.type === "gauge") && c.entity && !vistos.has(c.entity))
      vistos.set(c.entity, c.name || c.title || E[c.entity]?.nombre || c.entity);
    for (const h of c.cards || []) mirar(h);
  };
  for (const v of (PANEL && PANEL.views) || []) { for (const c of v.cards || []) mirar(c); for (const s of v.sections || []) for (const c of s.cards || []) mirar(c); }
  return [...vistos];
}

function editarMedidores() {
  const antes = JSON.parse(JSON.stringify(TEMA || {})), a = JSON.parse(JSON.stringify(TEMA || {}));
  a.medidores = a.medidores || {};
  let m = document.getElementById("ed-medidores");
  if (!m) { m = el("div", "ed-modal"); m.id = "ed-medidores"; m.setAttribute("role", "dialog"); m.setAttribute("aria-label", "Medidores"); document.body.append(m); }
  const repintar = () => { temaAplicar(a); if (typeof pintarVista === "function") pintarVista(); };
  const salir = () => { temaAplicar(antes); if (typeof pintarVista === "function") pintarVista(); m.remove(); };
  let destino = "todos";
  const lista = medLista();
  const actual = () => ({...MED_BASE, ...(medConfig(destino, a.medidores) || {})});
  const poner = cfg => {
    if (destino === "todos") a.medidores = {};          // cambiar «Todos» quita los sueltos
    a.medidores[destino] = cfg; pintar();
  };
  const pintar = () => {
    repintar();
    m.innerHTML = "";
    const cfg = actual(), hay = !!medConfig(destino, a.medidores);
    const caja = el("div", "ed-caja aspecto med-caja");
    caja.append(el("b", "", "Medidores"), el("small", "", "Cómo se ven los relojes de los aires y de los consumos. Para todos o para uno solo."));
    const sel = el("select");
    for (const [v, t] of [["todos", "Todos"], ...lista]) { const o = el("option", "", esc(t)); o.value = v; o.selected = v === destino; sel.append(o); }
    sel.onchange = () => { destino = sel.value; pintar(); };
    caja.append(campo("Aplicar a", sel));
    const vista = el("div", "med-vista", medDibujo(cfg, 68, "24°", "Vista previa", "", false));
    vista.style.width = Math.round(cfg.tamano * 1.65) + "px";
    if (!hay) vista.style.opacity = ".55";
    caja.append(vista);
    const ops = el("div", "dist-opciones med-opciones");
    MED_ESTILOS.forEach((nombre, i) => {
      const b = el("button", "", medDibujo({...MED_BASE, estilo: i}, 68, "", "", "", true) + `<span>${esc(nombre)}</span>`);
      b.type = "button"; b.setAttribute("aria-pressed", String(hay ? cfg.estilo === i : i === 0));
      b.onclick = () => {
        if (i === 0) { if (destino === "todos") a.medidores = {}; else delete a.medidores[destino]; pintar(); return; }   // Original = como siempre
        poner({...cfg, estilo: i, auto: true});
      };
      ops.append(b);
    });
    caja.append(ops);
    if (hay) {
      const rango = (txt, k, lo, hi) => {
        const r = el("input"); r.type = "range"; r.min = lo; r.max = hi; r.value = cfg[k];
        r.onchange = () => poner({...cfg, [k]: +r.value}); caja.append(campo(txt, r));
      };
      const col = el("input"); col.type = "color"; col.value = cfg.color;
      col.onchange = () => poner({...cfg, color: col.value, auto: false});
      caja.append(campo("Color", col));
      const marca = (txt, k) => {
        const l = el("label", "ed-campo"), c = el("input"); c.type = "checkbox"; c.checked = cfg[k];
        c.onchange = () => poner({...cfg, [k]: c.checked}); l.append(c, el("span", "", esc(txt))); caja.append(l);
      };
      marca("Color del estilo", "auto");
      rango("Grosor", "grosor", 3, 16); rango("Tamaño", "tamano", 60, 115); rango("Brillo", "brillo", 0, 9);
      marca("Mostrar marcas", "marcas");
    }
    caja.append(el("small", "", destino === "todos" ? "Cambiar «Todos» quita los ajustes de cada medidor suelto." : "Solo cambia este medidor. «Restablecer» le devuelve el de todos."));
    const pie = el("div", "as-pie");
    const boton = (txt, cls, fn) => { const b = el("button", "btn " + cls, txt); b.type = "button"; b.onclick = fn; pie.append(b); };
    boton("Cancelar", "", salir);
    boton("Guardar", "primario", async () => {
      const j = await temaGuardar(a);
      if (j.ok) { m.remove(); if (typeof pintarVista === "function") pintarVista(); aviso("Medidores guardados", true); }
      else aviso("No se pudo guardar: " + (j.error || ""));
    });
    caja.append(pie); m.append(caja);
  };
  m.onclick = ev => { if (ev.target === m) salir(); };
  pintar();
}

// En un navegador nuevo el aspecto llega después de pintar: si trae medidores, se vuelve a pintar con ellos
fetch("/api/aspecto").then(r => r.json()).then(a => {
  if (a && (a.distribucion || (a.medidores && Object.keys(a.medidores).length)) && typeof pintarVista === "function") setTimeout(pintarVista, 0);
}).catch(() => {});
