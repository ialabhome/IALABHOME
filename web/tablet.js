"use strict";
// Panel de pared de IALABHOME (/tablet): botones grandes y la barra de páginas abajo.
// Se monta solo con los aparatos de cada casa: Casa (plano o resumen), Luces y ventanas,
// Clima y Tiempo. Las páginas sin nada que enseñar no salen. Con ✏️ se quitan, se mueven y
// se vuelven a poner botones; se guarda en la casa (/api/tablet/vista), para todas las tablets.

const T = {E: {}, panel: null, vista: {ocultos: [], orden: [], tiempo_url: ""}, pagina: "casa", editar: false};
const tq = s => document.querySelector(s);
const tel = (tag, cls, html) => { const n = document.createElement(tag); if (cls) n.className = cls; if (html != null) n.innerHTML = html; return n; };
const tesc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
const tdom = id => (id || "").split(".")[0];
const tmdi = n => `<i class="mdi mdi-${n}" aria-hidden="true"></i>`;
const test = id => T.E[id] || null;
const tnombre = id => test(id)?.nombre || id;
const tfuera = id => { const s = test(id)?.estado; return s == null || s === "unavailable" || s === "unknown"; };
const tnum = (v, d = 1) => (v == null || v === "" || isNaN(Number(v))) ? "—" : Number(v).toLocaleString(IDIOMA_LOCALE, {maximumFractionDigits: d});

function taviso(txt) {
  const a = tq("#t-aviso"); a.textContent = txt; a.style.display = "block";
  clearTimeout(taviso.t); taviso.t = setTimeout(() => { a.style.display = "none"; }, 2600);
}
async function tmandar(id, accion, valor) {
  try {
    const r = await fetch("/api/accion", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({id, accion, valor})});
    const j = await r.json();
    if (!j.ok) taviso(j.error || "No se pudo");
  } catch (e) { taviso("Sin conexión con la casa"); }
}

// ---------- qué es cada aparato
function ticono(id) {
  const e = test(id), d = tdom(id), dc = e?.attrs?.device_class || "", s = e?.estado, on = ["on", "open", "opening", "playing", "detected"].includes(s);
  const propio = String(e?.attrs?.icon || "");
  if (propio.startsWith("mdi:")) return tmdi(propio.slice(4));
  if (d === "light") return tmdi(on ? "lightbulb-on" : "lightbulb-outline");
  if (d === "switch") return tmdi(dc === "outlet" ? (on ? "power-plug" : "power-plug-off-outline") : (on ? "toggle-switch" : "toggle-switch-off-outline"));
  if (d === "fan") return tmdi(on ? "fan" : "fan-off");
  if (d === "cover") return tmdi(dc === "curtain" ? "curtains" : "window-shutter");
  if (d === "climate") return tmdi("air-conditioner");
  if (d === "binary_sensor") return tmdi({motion: "motion-sensor", occupancy: "motion-sensor", presence: "home-account", door: on ? "door-open" : "door-closed",
    window: on ? "window-open-variant" : "window-closed-variant", moisture: "water-alert", smoke: "smoke-detector"}[dc] || "checkbox-blank-circle-outline");
  if (d === "sensor" && (dc === "temperature" || /°/.test(e?.attrs?.unit_of_measurement || ""))) return tmdi("thermometer");
  if (d === "sensor" && dc === "humidity") return tmdi("water-percent");
  return tmdi("circle-outline");
}
const tvisible = id => !test(id)?.oculta && !T.vista.ocultos.includes(id);
function tordenar(ids) {
  const o = T.vista.orden || [];
  return ids.sort((a, b) => {
    const ia = o.indexOf(a), ib = o.indexOf(b);
    if (ia >= 0 || ib >= 0) return (ia < 0 ? 1e9 : ia) - (ib < 0 ? 1e9 : ib);
    return tnombre(a).localeCompare(tnombre(b), "es");
  });
}
function tlista(filtro, conOcultos = false) {
  return tordenar(Object.keys(T.E).filter(id => filtro(id) && (conOcultos || tvisible(id))));
}
const esLuz = id => ["light", "switch", "fan"].includes(tdom(id));
const esPersiana = id => tdom(id) === "cover";
const esClima = id => tdom(id) === "climate";
const esTemp = id => tdom(id) === "sensor" && (test(id)?.attrs?.device_class === "temperature" || /°/.test(test(id)?.attrs?.unit_of_measurement || ""));
const esTiempo = id => tdom(id) === "weather";
const tplano = () => {
  for (const v of T.panel?.views || []) for (const c of v.cards || []) if (c.type === "picture-elements" && c.image) return c;
  return null;
};

// ---------- páginas
const PAGINAS = [
  {id: "casa", nombre: "Casa", icono: "home", hay: () => true, pintar: pCasa},
  {id: "luces", nombre: "Luces y ventanas", icono: "lightbulb-on-outline", hay: () => Object.keys(T.E).some(id => esLuz(id) || esPersiana(id)), pintar: pLuces},
  {id: "clima", nombre: "Clima", icono: "thermometer", hay: () => Object.keys(T.E).some(id => esClima(id) || esTemp(id)), pintar: pClima},
  {id: "tiempo", nombre: "Tiempo", icono: "weather-partly-cloudy", hay: () => !!T.vista.tiempo_url || Object.keys(T.E).some(esTiempo), pintar: pTiempo},
];

function pintarBarra() {
  const b = tq("#t-barra"); b.innerHTML = "";
  for (const p of PAGINAS) {
    if (!p.hay()) continue;
    const x = tel("button", p.id === T.pagina ? "activa" : "", `<span>${tesc(p.nombre)}</span>${tmdi(p.icono)}`);
    x.onclick = () => { T.pagina = p.id; pintar(); };
    b.append(x);
  }
  const ed = tel("button", "peq" + (T.editar ? " activa" : ""), `<span>${T.editar ? "Listo" : "Cambiar"}</span>${tmdi(T.editar ? "check" : "pencil")}`);
  ed.onclick = () => { T.editar = !T.editar; document.body.classList.toggle("t-ed", T.editar); pintar(); };
  const re = tel("button", "peq", `<span>Recargar</span>${tmdi("refresh")}`);
  re.onclick = () => location.reload();
  b.append(ed, re);
}
function pintar() {
  if (!PAGINAS.find(p => p.id === T.pagina)?.hay()) T.pagina = "casa";
  pintarBarra();
  const m = tq("#t-pagina"), arriba = m.scrollTop; m.innerHTML = "";
  if (T.editar) m.append(panelEditar());
  PAGINAS.find(p => p.id === T.pagina).pintar(m);
  m.scrollTop = arriba;
}

// botones de editar encima de cada cosa: quitar y mover
function conEditar(nodo, id) {
  if (!T.editar) return nodo;
  const b = tel("div", "t-ed-btns");
  const mover = d => {
    const ids = PAGINAS.find(p => p.id === T.pagina) && [...document.querySelectorAll("[data-id]")].map(n => n.dataset.id);
    const i = ids.indexOf(id), j = i + d; if (i < 0 || j < 0 || j >= ids.length) return;
    [ids[i], ids[j]] = [ids[j], ids[i]];
    T.vista.orden = [...ids, ...(T.vista.orden || []).filter(x => !ids.includes(x))];
    guardarVista(); pintar();
  };
  for (const [txt, tit, fn] of [["◀", "Mover antes", () => mover(-1)], ["▶", "Mover después", () => mover(1)],
                                ["✕", "Quitar de la tablet", () => { T.vista.ocultos = [...new Set([...T.vista.ocultos, id])]; guardarVista(); pintar(); }]]) {
    const x = tel("button", "", txt); x.title = tit; x.onclick = ev => { ev.stopPropagation(); fn(); }; b.append(x);
  }
  nodo.dataset.id = id; nodo.append(b);
  return nodo;
}
function panelEditar() {
  const p = tel("div", "t-ed-panel");
  p.append(tel("b", "", "Cambiar la tablet"), tel("small", "", "Quita (✕) o mueve (◀ ▶) cada botón. Se guarda solo, para todas las tablets de la casa."));
  if (T.vista.ocultos.length) {
    const f = tel("div", "fila"); f.append(tel("span", "", "Quitados:"));
    for (const id of T.vista.ocultos) {
      const x = tel("button", "", `↺ ${tesc(tnombre(id))}`); x.title = "Volver a ponerlo";
      x.onclick = () => { T.vista.ocultos = T.vista.ocultos.filter(o => o !== id); guardarVista(); pintar(); };
      f.append(x);
    }
    p.append(f);
  }
  const f2 = tel("div", "fila");
  const url = tel("input"); url.placeholder = "Web del tiempo para la página Tiempo (opcional, https://…)"; url.value = T.vista.tiempo_url || "";
  const g = tel("button", "si", "Guardar web");
  g.onclick = () => {
    const v = url.value.trim();
    if (v && !/^https?:\/\//i.test(v)) return taviso("La web tiene que empezar por http:// o https://");
    T.vista.tiempo_url = v; guardarVista(); pintar();
  };
  f2.append(url, g); p.append(f2);
  return p;
}
async function guardarVista() {
  try {
    const r = await fetch("/api/tablet/vista", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(T.vista)});
    const j = await r.json(); if (!j.ok) taviso(j.error || "No se guardó");
  } catch (e) { taviso("No se guardó: sin conexión"); }
}

// ---------- Casa: el plano si lo hay; si no, un resumen
function pCasa(m) {
  const d = new Date();
  const r = tel("div", "t-reloj", `<span class="h">${d.toLocaleTimeString(IDIOMA_LOCALE, {hour: "2-digit", minute: "2-digit"})}</span>
    <span class="f">${(s => s.charAt(0).toUpperCase() + s.slice(1))(d.toLocaleDateString(IDIOMA_LOCALE, {weekday: "long", day: "numeric", month: "long"}))}</span>`);
  const w = tlista(esTiempo)[0];
  const chips = tel("div", "t-chips");
  if (w) chips.append(tel("span", "", `${tmdi("weather-partly-cloudy")} ${tnum(test(w).attrs?.temperature)} °`));
  const luces = tlista(esLuz).filter(id => test(id)?.estado === "on").length;
  chips.append(tel("span", "", `${tmdi("lightbulb-on-outline")} ${luces ? `${luces} ${luces === 1 ? "luz encendida" : "luces encendidas"}` : "Luces apagadas"}`));
  const abiertas = tlista(esPersiana).filter(id => test(id)?.estado === "open" || Number(test(id)?.attrs?.current_position) > 0).length;
  if (tlista(esPersiana).length) chips.append(tel("span", "", `${tmdi("window-shutter")} ${abiertas ? `${abiertas} ${abiertas === 1 ? "abierta" : "abiertas"}` : "Todo cerrado"}`));
  const temps = tlista(esTemp).map(id => Number(test(id)?.estado)).filter(n => !isNaN(n));
  if (temps.length) { const lo = Math.min(...temps), hi = Math.max(...temps); chips.append(tel("span", "", `${tmdi("thermometer")} ${lo === hi ? tnum(lo) : `${tnum(lo)} – ${tnum(hi)}`} °C`)); }
  const caja = tel("div", "t-inicio"); caja.append(r, chips);
  const c = tplano();
  if (c) caja.append(planoTablet(c));
  else if (!Object.keys(T.E).length) caja.append(tel("div", "t-vacio", "Aún no hay aparatos en la casa. Añádelos desde IALABHOME y aparecerán aquí solos."));
  else caja.append(tel("div", "t-vacio", "Si haces el plano de la casa (EDITAR → «+ Plano» en IALABHOME), saldrá aquí."));
  m.append(caja);
  clearTimeout(pCasa.t); pCasa.t = setTimeout(() => { if (T.pagina === "casa" && !T.editar) pintar(); }, (60 - d.getSeconds()) * 1000 + 50);
}
function planoTablet(c) {
  if (typeof pv3dTarjeta === "function") c = pv3dTarjeta(c);   // en 3D: la foto 3D con todo recolocado
  const caja = tel("div", "t-plano"), l = tel("div", "lienzo");
  const base = tel("img"); base.src = c.image; base.alt = "Plano de la casa";
  base.onload = () => l.style.setProperty("--ar", (base.naturalWidth / base.naturalHeight).toFixed(3));
  l.append(base);
  if (typeof pvAntes === "function") pvAntes(c, test);   // etiquetas por el id fijo del aparato
  for (const s of c.ialab_plano?.salas || []) {
    if (s.puntos && typeof pvMontar === "function") continue;   // con su forma, la luz la pinta el plano vivo
    if (!s.capa || !(s.luces || []).some(id => test(id)?.estado === "on")) continue;
    const luz = tel("img", "capa"); luz.src = s.capa; luz.alt = ""; l.append(luz);
  }
  for (const x of c.elements || []) {
    if (!x.entity || !["state-icon", "state-label", "state-badge"].includes(x.type) || !tvisible(x.entity)) continue;
    const id = x.entity, e = test(id), on = ["on", "open"].includes(e?.estado);
    const valor = x.type === "state-label" ? `<span>${tesc(tnum(e?.estado))}${tesc(e?.attrs?.unit_of_measurement || "")}</span>` : "";
    const t = tel("div", "etq" + (on ? " on" : ""), ticono(id) + valor);
    t.style.left = x.style?.left || "50%"; t.style.top = x.style?.top || "50%"; t.title = tnombre(id);
    t.onclick = () => {
      if (["light", "switch", "fan", "input_boolean"].includes(tdom(id))) tmandar(id, "toggle");
      else if (tdom(id) === "cover") tmandar(id, e?.estado === "open" ? "close_cover" : "open_cover");
      else taviso(`${tnombre(id)}: ${e?.estado ?? "—"}`);
    };
    l.append(t);
  }
  caja.append(l);
  // habitaciones vivas: luz, temperatura, consumo, aire y acercarse al tocar (plano_vivo.js)
  if (typeof pvMontar === "function")
    pvMontar(c, caja, l, {E: T.E, est: test, mandar: id => tmandar(id, "toggle"), icono: ticono, nombre: tnombre,
      detalle: id => taviso(`${tnombre(id)}: ${test(id)?.estado ?? "—"}`),
      texto: id => { const e = test(id), u = e?.attrs?.unit_of_measurement;
        return isNaN(Number(e?.estado)) || e?.estado === "" ? String(e?.estado ?? "—") : tnum(e.estado) + (u ? " " + u : ""); }});
  return caja;
}
// el plano vivo pide repintar (al llegar las habitaciones o al cambiar de modo)
function PV_REPINTAR() { if (T.pagina === "casa" && !T.editar) pintar(); }

// ---------- Luces y ventanas
function pLuces(m) {
  const luces = tlista(esLuz), pers = tlista(esPersiana);
  if (luces.length) {
    m.append(tel("div", "t-titulo", "Luces y enchufes"));
    const g = tel("div", "t-rejilla");
    for (const id of luces) {
      const s = test(id)?.estado, b = tel("button", "t-boton" + (s === "on" ? " on" : "") + (tfuera(id) ? " fuera" : ""),
        `<b>${tesc(tnombre(id))}</b>${ticono(id)}<small>${tfuera(id) ? "sin conexión" : s === "on" ? "Encendida" : "Apagada"}</small>`);
      b.onclick = () => { if (T.editar) return; b.classList.toggle("on"); tmandar(id, "toggle"); };
      g.append(conEditar(b, id));
    }
    m.append(g);
  }
  if (pers.length) {
    m.append(tel("div", "t-titulo", "Persianas y ventanas"));
    const g = tel("div", "t-persianas");
    for (const id of pers) g.append(conEditar(persiana(id), id));
    if (pers.length > 1) {
      const t = tel("div", "t-todas");
      t.append(tel("b", "", "Todas"));
      for (const [txt, ic, acc] of [["Abrir todas", "chevron-double-up", "open_cover"], ["Parar", "stop", "stop_cover"], ["Cerrar todas", "chevron-double-down", "close_cover"]]) {
        const x = tel("button", "", `${tmdi(ic)}${txt}`);
        x.onclick = () => { if (!T.editar) pers.forEach(id => tmandar(id, acc)); };
        t.append(x);
      }
      g.append(t);
    }
    m.append(g);
  }
  if (!luces.length && !pers.length) m.append(tel("div", "t-vacio", "No hay luces ni persianas en la casa."));
}
function persiana(id) {
  const e = test(id), a = e?.attrs || {};
  const pos = a.current_position != null ? Number(a.current_position) : (e?.estado === "open" ? 100 : e?.estado === "closed" ? 0 : null);
  const p = tel("div", "t-persiana");
  p.append(tel("b", "", tesc(tnombre(id))));
  const lama = tel("div", "t-lama");
  const ab = tel("div", "abierto"); ab.style.height = `${pos ?? 0}%`; lama.append(ab);
  const txt = tfuera(id) ? "sin conexión" : pos == null ? (e?.estado || "—") : pos >= 100 ? "Abierta" : pos <= 0 ? "Cerrada" : "Abierta";
  lama.append(tel("div", "pct", `${pos == null ? "" : `${Math.round(pos)} %`}<small>${tesc(txt.toUpperCase())}</small>`));
  const fl = tel("div", "t-flechas");
  for (const [ic, acc, tit] of [["chevron-up", "open_cover", "Subir"], ["stop", "stop_cover", "Parar"], ["chevron-down", "close_cover", "Bajar"]]) {
    const x = tel("button", "", tmdi(ic)); x.title = tit; x.onclick = () => { if (!T.editar) tmandar(id, acc); }; fl.append(x);
  }
  p.append(lama, fl);
  if (a.current_position != null || a.supported_features == null || (Number(a.supported_features) & 4)) {
    const ps = tel("div", "t-pos");
    for (const n of [25, 50, 75]) { const x = tel("button", "", `${n}%`); x.onclick = () => { if (!T.editar) tmandar(id, "set_cover_position", n); }; ps.append(x); }
    p.append(ps);
  }
  return p;
}

// ---------- Clima
function pClima(m) {
  const aires = tlista(esClima), temps = tlista(esTemp);
  if (aires.length) {
    m.append(tel("div", "t-titulo", "Aires y calefacción"));
    const g = tel("div", "t-persianas");
    for (const id of aires) g.append(conEditar(aire(id), id));
    m.append(g);
  }
  if (temps.length) {
    m.append(tel("div", "t-titulo", "Temperaturas"));
    const g = tel("div", "t-rejilla");
    for (const id of temps) {
      const b = tel("div", "t-boton on" + (tfuera(id) ? " fuera" : ""), `<b>${tesc(tnombre(id))}</b>${ticono(id)}<small style="font-size:22px;color:var(--texto);font-weight:700">${tesc(tnum(test(id)?.estado))} °</small>`);
      g.append(conEditar(b, id));
    }
    m.append(g);
  }
}
const MODOS = {off: "Apagado", cool: "Frío", heat: "Calor", auto: "Auto", dry: "Seco", fan_only: "Ventilar", heat_cool: "Auto"};
function aire(id) {
  const e = test(id), a = e?.attrs || {}, obj = a.temperature != null ? Number(a.temperature) : null, paso = Number(a.target_temp_step) || 0.5;
  const c = tel("div", "t-clima");
  c.append(tel("b", "", tesc(tnombre(id))));
  c.append(tel("div", "grande", obj == null ? (MODOS[e?.estado] || e?.estado || "—") : `${tnum(obj)} °`));
  c.append(tel("small", "", `Ahora ${tnum(a.current_temperature)} ° · ${MODOS[e?.estado] || e?.estado || "—"}`));
  if (obj != null) {
    const f = tel("div", "fila");
    const menos = tel("button", "", tmdi("minus")), mas = tel("button", "", tmdi("plus"));
    menos.onclick = () => { if (!T.editar) tmandar(id, "set_temperature", Math.max(Number(a.min_temp) || 16, obj - paso)); };
    mas.onclick = () => { if (!T.editar) tmandar(id, "set_temperature", Math.min(Number(a.max_temp) || 30, obj + paso)); };
    f.append(menos, mas); c.append(f);
  }
  const modos = (a.hvac_modes || ["off", "cool", "heat"]).filter(x => MODOS[x]).slice(0, 4);
  const f2 = tel("div", "fila modos");
  for (const md of modos) {
    const x = tel("button", md === e?.estado ? "si" : "", MODOS[md]); x.onclick = () => { if (!T.editar) tmandar(id, "set_hvac_mode", md); }; f2.append(x);
  }
  c.append(f2);
  return c;
}

// ---------- Tiempo
const CIELO = {sunny: "weather-sunny", "clear-night": "weather-night", cloudy: "weather-cloudy", partlycloudy: "weather-partly-cloudy",
  rainy: "weather-rainy", pouring: "weather-pouring", fog: "weather-fog", snowy: "weather-snowy", windy: "weather-windy", lightning: "weather-lightning",
  "lightning-rainy": "weather-lightning-rainy", hail: "weather-hail", exceptional: "alert-circle-outline"};
const CIELO_T = {sunny: "Soleado", "clear-night": "Despejado", cloudy: "Nublado", partlycloudy: "Algo nublado", rainy: "Lluvia", pouring: "Lluvia fuerte",
  fog: "Niebla", snowy: "Nieve", windy: "Viento", lightning: "Tormenta", "lightning-rainy": "Tormenta", hail: "Granizo"};
function pTiempo(m) {
  const t = tel("div", "t-tiempo");
  const w = tlista(esTiempo)[0];
  if (w && !T.vista.tiempo_url) {
    const e = test(w), a = e.attrs || {};
    t.append(tel("div", "t-ahora", `${tmdi(CIELO[e.estado] || "weather-partly-cloudy")}<div><div class="g">${tnum(a.temperature)} °</div>
      <div>${tesc(CIELO_T[e.estado] || e.estado)} · humedad ${tnum(a.humidity, 0)} % · viento ${tnum(a.wind_speed, 0)} ${tesc(a.wind_speed_unit || "")}</div></div>`));
    const dias = (a.prevision?.dias || a.forecast || []).slice(0, 7);
    if (dias.length) {
      const g = tel("div", "t-dias");
      dias.forEach((d, i) => {
        const f = new Date(d.dia || d.datetime);
        const nom = i === 0 ? "Hoy" : isNaN(f) ? "" : f.toLocaleDateString(IDIOMA_LOCALE, {weekday: "long"});
        g.append(tel("div", "t-dia", `<b style="text-transform:capitalize">${tesc(nom)}</b>${tmdi(CIELO[d.cielo || d.condition] || "weather-partly-cloudy")}
          <span style="font-size:22px;font-weight:700">${tnum(d.max ?? d.temperature, 0)}°</span><small style="color:var(--muted)">${tnum(d.min ?? d.templow, 0)}°</small>`));
      });
      t.append(g);
    }
  }
  if (T.vista.tiempo_url) { const f = tel("iframe", "t-web"); f.src = T.vista.tiempo_url; f.title = "Tiempo"; t.append(f); }
  if (!t.children.length) t.append(tel("div", "t-vacio", "No hay tiempo en la casa. Con «Cambiar» puedes poner la web del tiempo que quieras."));
  m.append(t);
}

// ---------- arranque y en directo
let tPintarLuego = null;
function repintarPronto() { if (T.editar) return; clearTimeout(tPintarLuego); tPintarLuego = setTimeout(pintar, 250); }
async function tarrancar() {
  try {
    const [e, p, v] = await Promise.all([fetch("/api/estados").then(r => r.json()), fetch("/api/panel").then(r => r.json()).catch(() => null),
      fetch("/api/tablet/vista").then(r => r.json()).catch(() => ({}))]);
    Object.assign(T.E, e); T.panel = p;
    T.vista = {ocultos: [], orden: [], tiempo_url: "", ...(v && v.vista ? v.vista : {})};
  } catch (err) { tq("#t-conexion").style.display = "block"; setTimeout(tarrancar, 5000); return; }
  pintar();
  const es = new EventSource("/eventos");
  es.onmessage = ev => {
    const m = JSON.parse(ev.data);
    if (m.tipo === "estado") { T.E[m.id] = m; repintarPronto(); }
    else if (m.tipo === "borrada") { delete T.E[m.id]; repintarPronto(); }
  };
  es.onerror = () => { tq("#t-conexion").style.display = "block"; };
  es.onopen = () => { tq("#t-conexion").style.display = "none"; };
}
tarrancar();
