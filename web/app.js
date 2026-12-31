"use strict";
// IALABHOME: pinta el panel de la casa con el estado en vivo de IALABHOME.

const E = {};            // estados: id -> {estado, attrs, nombre, fuente}
let PANEL = {views: []};
let MONEDA = "€";        // el símbolo de la moneda de la casa (Ajustes → La casa)
let vistaActual = 0;
const montadas = [];     // tarjetas pintadas: {el, cfg, ids:Set}

// ---------- textos en castellano
const T_ESTADO = {on: "Encendido", off: "Apagado", unavailable: "No disponible", unknown: "Desconocido",
  open: "Abierta", closed: "Cerrada", opening: "Abriendo", closing: "Cerrando", stopped: "Parada",
  playing: "Sonando", paused: "En pausa", idle: "En reposo", standby: "En espera",
  heat: "Calor", cool: "Frío", dry: "Seco", fan_only: "Ventilador", heat_cool: "Auto", auto: "Auto",
  locked: "Cerrada", unlocked: "Abierta", home: "En casa", not_home: "Fuera",
  armed_away: "Armada (fuera)", armed_home: "Armada (en casa)", disarmed: "Desarmada", triggered: "¡Disparada!"};
const T_BINARIO = {
  occupancy: ["Hay alguien", "Nadie"], motion: ["Movimiento", "Quieto"], presence: ["Hay alguien", "Nadie"],
  door: ["Abierta", "Cerrada"], window: ["Abierta", "Cerrada"], opening: ["Abierta", "Cerrada"], garage_door: ["Abierta", "Cerrada"],
  moisture: ["¡FUGA!", "Seco"], smoke: ["¡HUMO!", "Bien"], gas: ["¡GAS!", "Bien"], battery: ["Batería baja", "Bien"],
  connectivity: ["Conectado", "Desconectado"], problem: ["Problema", "Bien"], tamper: ["¡Manipulado!", "Bien"],
  vibration: ["Vibra", "Quieto"], light: ["Luz", "Oscuro"], plug: ["Enchufado", "Desenchufado"], power: ["Con corriente", "Sin corriente"],
};
const T_TIEMPO = {sunny: "Soleado", "clear-night": "Despejado", cloudy: "Nublado", partlycloudy: "Algo nublado",
  rainy: "Lluvia", pouring: "Lluvia fuerte", fog: "Niebla", windy: "Viento", "windy-variant": "Viento y nubes",
  snowy: "Nieve", "snowy-rainy": "Aguanieve", lightning: "Tormenta", "lightning-rainy": "Tormenta y lluvia", hail: "Granizo", exceptional: "Raro"};
const I_TIEMPO = {sunny: "☀️", "clear-night": "🌙", cloudy: "☁️", partlycloudy: "⛅", rainy: "🌧️", pouring: "🌧️", fog: "🌫️",
  windy: "💨", "windy-variant": "💨", snowy: "❄️", "snowy-rainy": "🌨️", lightning: "🌩️", "lightning-rainy": "⛈️", hail: "🌨️"};

const dominio = id => (id || "").split(".")[0];
const est = id => E[id] || null;
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));

// Iconos Material Design (libres, Apache 2.0), guardados en IALABHOME: sin internet.
// Orden: el icono que trae el aparato (mdi:…), luego por tipo y estado.
const LARGA = 20;   // filas a partir de las cuales una lista se reparte en columnas
const mdi = n => `<i class="mdi mdi-${n}" aria-hidden="true"></i>`;
function icono(id) {
  const e = est(id), d = dominio(id), dc = e?.attrs?.device_class || "", s = e?.estado;
  const propio = String(e?.attrs?.icon || "");
  if (propio.startsWith("mdi:")) return mdi(propio.slice(4));
  const on = ["on", "open", "opening", "playing", "home", "detected"].includes(s);
  const nom = id + " " + (e?.nombre || "");
  if (d === "light") return mdi(on ? "lightbulb-on" : "lightbulb-outline");
  if (d === "switch") return /luz|lamp|l1|l2|mesa|sofa|espejo/i.test(nom) ? mdi(on ? "lightbulb-on" : "lightbulb-outline") : mdi(on ? "power-plug" : "power-plug-off-outline");
  if (d === "fan") return mdi(on ? "fan" : "fan-off");
  // las «Cortina …» de la casa también son persianas (suben y bajan): icono de cortina solo si el aparato lo dice
  if (d === "cover") return dc === "curtain" ? mdi(on ? "curtains" : "curtains-closed") : mdi(on ? "window-shutter-open" : "window-shutter");
  if (d === "climate") return mdi(s === "heat" ? "fire" : s === "off" ? "air-conditioner" : "snowflake");
  if (d === "media_player") return mdi(/echo|alexa/i.test(nom) ? "speaker-message" : "speaker");
  if (d === "script") return mdi("script-text-play-outline");
  if (d === "automation") return mdi(on ? "robot" : "robot-off-outline");
  if (d === "camera") return mdi("cctv");
  if (d === "weather") return mdi({sunny: "weather-sunny", "clear-night": "weather-night", cloudy: "weather-cloudy", partlycloudy: "weather-partly-cloudy",
    rainy: "weather-rainy", pouring: "weather-pouring", fog: "weather-fog", snowy: "weather-snowy", windy: "weather-windy", lightning: "weather-lightning"}[s] || "weather-partly-cloudy");
  if (d === "binary_sensor") return mdi({occupancy: on ? "motion-sensor" : "motion-sensor-off", motion: on ? "motion-sensor" : "motion-sensor-off",
    door: on ? "door-open" : "door-closed", window: on ? "window-open-variant" : "window-closed-variant", opening: on ? "square-rounded-outline" : "square-rounded",
    moisture: on ? "water-alert" : "water-check", smoke: on ? "smoke-detector-alert" : "smoke-detector", gas: on ? "gas-cylinder" : "gas-cylinder",
    connectivity: on ? "lan-connect" : "lan-disconnect", battery: on ? "battery-alert" : "battery", problem: on ? "alert-circle" : "check-circle-outline",
    presence: on ? "home-account" : "home-outline", vibration: on ? "vibrate" : "crop-portrait"}[dc] || (on ? "checkbox-marked-circle" : "checkbox-blank-circle-outline"));
  if (d === "sensor") {
    if (dc === "battery") { const n = Math.round(Number(s) / 10) * 10; return mdi(isNaN(n) ? "battery-unknown" : n >= 100 ? "battery" : n <= 0 ? "battery-outline" : `battery-${n}`); }
    return mdi({temperature: "thermometer", humidity: "water-percent", power: "flash", energy: "lightning-bolt", voltage: "sine-wave", current: "current-ac",
      illuminance: "brightness-5", pressure: "gauge", atmospheric_pressure: "gauge", wind_speed: "weather-windy", precipitation: "weather-rainy",
      precipitation_intensity: "weather-pouring", irradiance: "solar-power", signal_strength: "wifi", carbon_dioxide: "molecule-co2", pm25: "blur",
      monetary: "cash", duration: "timer-outline", timestamp: "clock-outline", frequency: "sine-wave", power_factor: "angle-acute"}[dc] || "chart-line");
  }
  if (d === "update") return mdi("package-up");
  if (d === "person" || d === "device_tracker") return mdi(s === "home" ? "home-account" : "account-arrow-right");
  if (d === "button" || d === "input_button") return mdi("gesture-tap-button");
  if (d === "number" || d === "input_number") return mdi("ray-vertex");
  if (d === "select" || d === "input_select") return mdi("format-list-bulleted");
  if (d === "remote") return mdi("remote");
  if (d === "siren") return mdi("bullhorn");
  return mdi("circle-medium");
}

function textoEstado(id) {
  const e = est(id);
  if (!e) return "No existe";
  const s = e.estado, d = dominio(id);
  if (s === "unavailable" || s === "unknown") return T_ESTADO[s];
  if (d === "binary_sensor") {
    const par = T_BINARIO[e.attrs?.device_class];
    return par ? (s === "on" ? par[0] : par[1]) : (T_ESTADO[s] || s);
  }
  if (d === "weather") return T_TIEMPO[s] || s;
  if (d === "automation") return s === "on" ? "Activa" : "Parada";
  if (d === "script") return s === "on" ? "En marcha" : "Lista";
  if (d === "sensor" || d === "number" || d === "input_number") {
    const n = Number(s);
    const v = isNaN(n) ? s : (Math.abs(n) >= 100 ? Math.round(n) : Math.round(n * 10) / 10).toLocaleString(IDIOMA_LOCALE);
    return `${v}${e.attrs?.unit_of_measurement ? " " + e.attrs.unit_of_measurement : ""}`;
  }
  if (d === "cover" && e.attrs?.current_position != null && s !== "closed") return `${T_ESTADO[s] || s} · ${e.attrs.current_position}%`;
  return T_ESTADO[s] || s;
}

// Plano en 3D dentro de su tarjeta (ver3d: la página que lo dibuja). El dibujo de siempre sigue en la tarjeta:
// vuelve quitando ver3d. Lo que se edita es lo que se ve: con el 3D puesto, editar lleva a los ajustes del 3D.
const ajustes3D = c => { const m = c?.type === "picture-elements" && /^\/plano3d\.html\?p=([a-f0-9]+)$/.exec(c.ver3d || ""); return m ? `/plano3d_ajustes.html?p=${m[1]}&de=${vistaActual}` : ""; };
const enTresD = c => c?.type === "picture-elements" && !!c.ver3d && (!document.body.classList.contains("editando") || !!ajustes3D(c));
function planoTresD(c) {
  const t = el("div", "tarjeta plano-3d"), f = el("iframe");
  f.src = c.ver3d; f.title = c.title || "Floorplan";
  t.append(f);
  return t;
}

// Qué es cada etiqueta del plano y cómo se pinta (por tipo de aparato, no por nombres de la casa)
function claseEnPlano(id) {
  const e = est(id), d = dominio(id), dc = e?.attrs?.device_class || "", s = e?.estado, u = e?.attrs?.unit_of_measurement || "";
  const fuera = !e || s === "unavailable" || s === "unknown", on = s === "on";
  if (["light", "switch", "fan", "input_boolean"].includes(d)) return {tipo: "luz", activo: on, fuera};
  if (d === "binary_sensor" && ["motion", "occupancy", "presence", "moving"].includes(dc)) return {tipo: "mov", activo: on, fuera};
  if (d === "binary_sensor" && ["door", "window", "opening", "garage_door"].includes(dc)) return {tipo: "puerta", activo: on, fuera};
  if (d === "binary_sensor" && ["moisture", "smoke", "gas", "problem", "safety", "tamper"].includes(dc)) return {tipo: "alarma", activo: on, fuera};
  if (d === "cover") return {tipo: "puerta", activo: !fuera && s !== "closed", fuera};
  const n = Number(s);
  if ((dc === "temperature" || /°/.test(u)) && !isNaN(n) && !fuera) {
    // frío azul → agradable verde → calor naranja/rojo
    const c = n < 17 ? "#60a5fa" : n < 20 ? "#38bdf8" : n < 24 ? "#34d399" : n < 27 ? "#fbbf24" : "#f87171";
    return {tipo: "temp", activo: false, fuera, num: n, color: c};
  }
  if ((dc === "humidity" || u === "%") && dc !== "battery" && !isNaN(n) && !fuera) return {tipo: "hum", activo: false, fuera, color: n > 70 ? "#60a5fa" : "#93c5fd"};
  return {tipo: "otro", activo: false, fuera};
}

const conmutable = id => ["switch", "light", "fan", "input_boolean", "automation", "siren"].includes(dominio(id));

// ---------- órdenes
async function mandar(id, accion, valor) {
  try {
    const r = await fetch("/api/accion", {method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({id, accion, valor})});
    const j = await r.json();
    if (!j.ok) aviso(j.error || "No se pudo");
  } catch (e) { aviso("Sin conexión con IALABHOME"); }
}
async function servicio(dom, srv, datos) {
  try {
    const r = await fetch("/api/servicio", {method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({dominio: dom, servicio: srv, datos})});
    const j = await r.json();
    if (!j.ok) aviso(j.error || "No se pudo");
  } catch (e) { aviso("Sin conexión con IALABHOME"); }
}
function aviso(txt, bien = false) {
  const a = document.getElementById("aviso");
  a.textContent = txt; a.hidden = false; a.classList.toggle("bien", bien);
  clearTimeout(aviso.t); aviso.t = setTimeout(() => a.hidden = true, 4000);
}

// ---------- piezas
function el(tag, cls, html) { const x = document.createElement(tag); if (cls) x.className = cls; if (html != null) x.innerHTML = html; return x; }
function punto(id) {
  const f = est(id)?.fuente || "", st = est(id)?.estado;
  if (st === "unavailable" || st === "unknown") { const p = el("span", "punto sin"); p.title = "Sin datos ahora"; return p; }
  const directo = f && !["zigbee-espera", "guardado", "copia", "nada"].includes(f);
  const p = el("span", "punto " + (directo ? "zigbee" : f === "zigbee-espera" ? "espera" : ""));
  p.title = directo ? `En vivo (${f})` : f === "zigbee-espera" ? "Esperando que el aparato hable" : "Último dato guardado (sin datos en vivo todavía)";
  return p;
}
function interruptor(id, nombre) {
  const b = el("button", "interruptor");
  b.setAttribute("role", "switch");
  b.setAttribute("aria-checked", est(id)?.estado === "on" ? "true" : "false");
  b.setAttribute("aria-label", nombre);
  b.disabled = !est(id) || est(id).estado === "unavailable";
  b.onclick = () => { b.setAttribute("aria-checked", b.getAttribute("aria-checked") === "true" ? "false" : "true"); mandar(id, "toggle"); };
  return b;
}

// Hora del último dato de una entidad: «18:42» hoy, «ayer 23:10», «07/12 09:05». Sin dato desde el arranque: nada.
function horaDe(ts) {
  if (!ts) return "";
  const d = new Date(ts * 1000), hoy = new Date();
  const hm = d.toLocaleTimeString(IDIOMA_LOCALE, {hour: "2-digit", minute: "2-digit"});
  const dias = Math.round((new Date(hoy.toDateString()) - new Date(d.toDateString())) / 86400000);
  if (dias === 0) return hm;
  if (dias === 1) return `ayer ${hm}`;
  return `${d.toLocaleDateString(IDIOMA_LOCALE, {day: "2-digit", month: "2-digit"})} ${hm}`;
}

// Cambiar el nombre de un aparato o sensor (vacío = el de siempre). Lo guarda IALABHOME.
// Cambiar nombre sin botones a la vista: doble clic en el nombre (PC) o dedo pulsado (móvil).
// Lo mismo en el título de una tarjeta (vacío = quitar el título).
for (const tipo of ["dblclick", "contextmenu"]) {
  document.addEventListener(tipo, ev => {
    if (!ev.target.closest) return;
    if (ev.target.closest("[data-ficha]")) return;
    const h = ev.target.closest(".tarjeta > h2");
    if (h && vistaActual >= 0 && h.closest("#tablero")) { ev.preventDefault(); retitular(h.textContent); }
  });
}
async function retitular(actual) {
  const nuevo = prompt(`Título de la tarjeta «${actual}» (vacío = quitar el título):`, actual);
  if (nuevo === null || nuevo === actual) return;
  const j = await (await fetch("/api/panel/titulo", {method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({vista: vistaActual, antes: actual, titulo: nuevo})})).json();
  if (!j.ok) return aviso(j.error || "No se pudo");
  PANEL = await (await fetch("/api/panel")).json();
  pintarVista();
}
async function renombrar(id, actual) {
  const nuevo = prompt(`Nombre nuevo para «${actual}» (déjalo vacío para volver al de siempre):`, actual);
  if (nuevo === null) return;
  const j = await (await fetch("/api/nombre", {method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({id, nombre: nuevo})})).json();
  if (!j.ok) return aviso(j.error || "No se pudo");
  Object.assign(E, await (await fetch("/api/estados")).json());
  pintarVista();
  return true;
}

// «1312603815703519232 Battery Power» → «Battery Power»: el número de fábrica no le dice nada a nadie
function limpiarNombre(n) { return String(n || "").replace(/^\s*\d{8,}[\s_-]+/, "").trim() || String(n || ""); }

// una caja que se ha quedado sin nada dentro (todo lo suyo ya no existe) no se pinta
function vacia(t) {
  const algo = t.querySelector(".baldosa, .fila, img, svg, canvas, .termo, button, input, .tiempo, p");
  return algo || (typeof EDITOR !== "undefined" && EDITOR.on) ? t : document.createComment("caja vacía");
}

// baldosa: icono, nombre y valor grande; se pulsa para ver la ficha (y el icono enciende/apaga)
function baldosa(cfg) {
  const id = cfg.entity, e = est(id);
  if (!e && !(typeof EDITOR !== "undefined" && EDITOR.on)) return document.createComment("no existe: " + id);
  const nombre = limpiarNombre((e?.renombrado ? e.nombre : cfg.name) || e?.nombre || id);
  const on = e && ["on", "open", "playing", "heat", "cool", "dry", "fan_only", "heat_cool", "auto"].includes(e.estado);
  const sin = !e || ["unavailable", "unknown"].includes(e.estado);
  const b = el("div", "baldosa" + (on ? " on" : "") + (sin ? " sin" : ""));
  const ic = el("div", "ico" + (on ? " on" : ""), cfg.icon && String(cfg.icon).startsWith("mdi:") ? mdi(cfg.icon.slice(4)) : icono(id));
  if (e && conmutable(id)) { ic.classList.add("pulsable"); ic.title = on ? "Apagar" : "Encender";
    ic.onclick = ev => { ev.stopPropagation(); mandar(id, on ? "turn_off" : "turn_on"); }; }
  const n = el("div", "b-nombre", esc(nombre)), v = el("div", "b-valor", esc(e ? textoEstado(id) : "No existe"));
  b.append(ic, n, v);
  if (e) { b.dataset.ficha = id; n.dataset.id = id; n.dataset.nombre = nombre; b.title = "Pulsa para ver todo"; }
  return b;
}

function fila(cfg) {
  if (typeof cfg === "string") cfg = {entity: cfg};
  if (cfg.type === "section" || cfg.type === "divider") { const s = el("div", "fila"); s.innerHTML = `<b>${esc(cfg.label || "")}</b>`; return s; }
  const id = cfg.entity;
  if (!id) return el("div");
  const e = est(id), d = dominio(id);
  const nombre = limpiarNombre((e?.renombrado ? e.nombre : cfg.name) || e?.nombre || id);
  if (!e && !(typeof EDITOR !== "undefined" && EDITOR.on)) return document.createComment("no existe: " + id);
  const f = el("div", "fila");
  const on = e && ["on", "open", "playing", "heat", "cool", "dry", "fan_only", "heat_cool", "auto"].includes(e.estado);
  const alerta = d === "binary_sensor" && on && ["moisture", "smoke", "gas", "tamper", "problem"].includes(e?.attrs?.device_class);
  f.append(el("div", "ico" + (alerta ? " alerta" : on ? " on" : ""), icono(id)));
  const n = el("div", "nombre", esc(nombre));
  f.append(n);
  if (!e) { f.append(el("span", "valor apagado", "No existe")); return f; }
  n.dataset.id = id; n.dataset.nombre = nombre; f.dataset.ficha = id; n.title = "Pulsa para ver todo";
  const h = horaDe(e.ts);
  if (h) n.innerHTML += `<small class="hora" title="Último dato recibido">${h}</small>`;
  if (conmutable(id)) {
    f.append(punto(id), interruptor(id, nombre));
  } else if (d === "cover") {
    n.innerHTML += `<small>${esc(textoEstado(id))}</small>`;
    f.classList.add("persiana");
    const g = el("div", "grupo persiana");
    for (const [txt, acc, lab] of [["▲", "open_cover", "Subir"], ["■", "stop_cover", "Parar"], ["▼", "close_cover", "Bajar"]]) {
      const b = el("button", "btn", txt); b.setAttribute("aria-label", `${lab} ${nombre}`); b.onclick = () => mandar(id, acc); g.append(b);
    }
    f.append(punto(id), g);
  } else if (d === "script" || d === "button" || d === "scene") {
    const b = el("button", "btn", d === "button" ? "Pulsar" : "Ejecutar");
    b.onclick = () => mandar(id, d === "button" ? "press" : "turn_on");
    f.append(punto(id), b);
  } else {
    const v = el("span", "valor" + (e.estado === "off" || e.estado === "closed" ? " apagado" : ""), esc(textoEstado(id)));
    f.append(punto(id), v);
  }
  return f;
}

// ---------- tarjetas
const PINTOR = {
  entities(c) {
    const t = el("div", "tarjeta compacta");   // todas las listas igual de pequeñas
    if (c.title) t.append(el("h2", "", esc(c.title)));
    const filas = c.entities || [];
    // lista larga (automatizaciones, scripts…): a lo ancho de la página y repartida en columnas
    const dentro = filas.length > LARGA ? el("div", "columnas") : t;
    if (filas.length > LARGA) { t.classList.add("larga"); t.append(dentro); }
    for (const r of filas) dentro.append(fila(r));
    return t;
  },
  entity(c) {   // una sola entidad: igual que una fila de lista (mismo texto y tamaño que las demás tarjetas)
    const t = el("div", "tarjeta compacta");
    if (c.title) t.append(el("h2", "", esc(c.title)));
    t.append(fila({entity: c.entity, name: c.name}));
    return t;
  },
  thermostat(c) {
    const id = c.entity, e = est(id), t = el("div", "tarjeta");
    t.append(el("h2", "", esc(c.name || e?.nombre || id)));
    if (!e) { t.append(el("div", "no-hay", "No existe")); return t; }
    const a = e.attrs || {}, obj = a.temperature, min = a.min_temp ?? 16, max = a.max_temp ?? 30;
    const color = {heat: "#f97316", cool: "#38bdf8", dry: "#a78bfa", fan_only: "#94a3b8", heat_cool: "#34d399", auto: "#34d399"}[e.estado] || "color-mix(in srgb,var(--muted) 55%,var(--surf))";
    const p = obj != null ? Math.round(((obj - min) / (max - min)) * 100) : 0;
    const box = el("div", "termo");
    const aro = el("div", "aro"); aro.style.setProperty("--p", p + "%"); aro.style.setProperty("--c", color);
    aro.innerHTML = `<div><div class="obj">${obj != null ? esc(obj) + "°" : "—"}</div><div class="act">${esc(T_ESTADO[e.estado] || e.estado)}${a.current_temperature != null ? " · ahora " + esc(a.current_temperature) + "°" : ""}</div></div>`;
    box.append(aro);
    const g = el("div", "grupo");
    const paso = a.target_temp_step || 1;
    const menos = el("button", "btn grande", "−"), mas = el("button", "btn grande", "+");
    menos.setAttribute("aria-label", "Bajar temperatura"); mas.setAttribute("aria-label", "Subir temperatura");
    menos.onclick = () => obj != null && mandar(id, "set_temperature", Math.max(min, obj - paso));
    mas.onclick = () => obj != null && mandar(id, "set_temperature", Math.min(max, obj + paso));
    g.append(menos, punto(id), mas); box.append(g);
    const chips = el("div", "chips");
    for (const m of a.hvac_modes || []) {
      const b = el("button", "chip", esc(T_ESTADO[m] || m)); b.setAttribute("aria-pressed", e.estado === m ? "true" : "false");
      b.onclick = () => mandar(id, "set_hvac_mode", m); chips.append(b);
    }
    box.append(chips); t.append(box);
    return t;
  },
  gauge(c) {
    const id = c.entity, e = est(id), t = el("div", "tarjeta");
    t.append(el("h2", "", esc(c.name || e?.nombre || id)));
    const v = Number(e?.estado), min = c.min ?? 0, max = c.max ?? 100;
    const frac = isNaN(v) ? 0 : Math.max(0, Math.min(1, (v - min) / (max - min)));
    let color = "var(--acento)";
    if (c.severity) {
      const s = c.severity; color = "#34d399";
      if (s.yellow != null && v >= s.yellow) color = "#fbbf24";
      if (s.red != null && v >= s.red) color = "#f87171";
    }
    const ang = Math.PI * (1 - frac), x = 100 + 80 * Math.cos(ang), y = 100 - 80 * Math.sin(ang);
    const g = el("div", "gauge");
    if (e) { g.dataset.ficha = id; g.style.cursor = "pointer"; g.title = "Pulsa para ver todo"; }      // la aguja abre su ficha, como las demás tarjetas
    if (document.documentElement.dataset.agujas === "cristal" && window.dibujoAguja) {      // con las agujas «de cristal», la misma que el panel de energía
      g.innerHTML = dibujoAguja({ frac: isNaN(v) ? null : frac, valor: isNaN(v) ? "—" : Math.round(v).toLocaleString(IDIOMA_LOCALE), pie: e?.attrs?.unit_of_measurement || "",
        voz: textoEstado(id), color: c.severity ? color : "" });
      t.append(g); return t;
    }
    g.innerHTML = `<svg viewBox="0 0 200 115" width="230" role="img" aria-label="${esc(textoEstado(id))}">
      <path d="M20 100 A80 80 0 0 1 180 100" fill="none" style="stroke:var(--surf2)" stroke-width="16" stroke-linecap="round"/>
      <path d="M20 100 A80 80 0 0 1 ${x.toFixed(1)} ${y.toFixed(1)}" fill="none" style="stroke:${color}" stroke-width="16" stroke-linecap="round"/>
      ${c.needle ? `<line x1="100" y1="100" x2="${x.toFixed(1)}" y2="${y.toFixed(1)}" style="stroke:var(--texto)" stroke-width="3"/>` : ""}
    </svg><div class="num">${isNaN(v) ? "—" : Math.round(v).toLocaleString(IDIOMA_LOCALE)}</div><div class="uni">${esc(e?.attrs?.unit_of_measurement || "")}</div>`;
    const r = el("div", "fila"); r.style.justifyContent = "center"; r.append(punto(id));
    t.append(g); return t;
  },
  "custom:mini-graph-card"(c) {
    const t = el("div", "tarjeta");
    if (c.name) t.append(el("h2", "", esc(c.name)));
    for (const x of c.entities || []) {
      const cfg = typeof x === "string" ? {entity: x} : x, id = cfg.entity;
      const s = el("div", "serie");
      s.dataset.ficha = id;
      const nombre = cfg.name || est(id)?.nombre || id;
      const unidad = est(id)?.attrs?.unit_of_measurement || "";
      const clave = (nombre + " " + id).toLowerCase();
      const flujo = /export/.test(clave) ? "export" : /import/.test(clave) ? "import" : "";
      const electrico = {V:["sine-wave","#ffc45a"], A:["current-ac","#42d6ff"], W:["flash","#32deb2"], kW:["flash","#32deb2"], Hz:["sine-wave","#d3a6ff"],
        kWh:[flujo ? "transmission-tower-" + flujo : "lightning-bolt", flujo === "export" ? "#b9a2ff" : "#71aaff"]}[unidad];
      const clima = /lluvia|rain/.test(clave) ? (/año|year/.test(clave) ? "weather-pouring" : "weather-rainy") :
        /radiaci|irradiance/.test(clave) ? "solar-power" : /viento|wind/.test(clave) ? "weather-windy" :
        {"°C":"thermometer","°F":"thermometer",lx:"white-balance-sunny",hPa:"gauge"}[unidad] || (/hum/.test(clave) ? "water-percent" : "");
      const simbolo = electrico?.[0] || clima;
      const lectura = parseFloat(est(id)?.estado);
      const valorSerie = electrico && Number.isFinite(lectura)
        ? lectura.toLocaleString(IDIOMA_LOCALE, {maximumFractionDigits: unidad === "kWh" ? 3 : 2}) + " " + unidad
        : textoEstado(id);
      s.innerHTML = `<span class="n"><span class="serie-icon">${simbolo ? mdi(simbolo) : icono(id)}</span>${esc(nombre)}</span><span class="valor">${esc(valorSerie)}</span><div></div>`;
      t.append(s);
      graficaRica(s.querySelector("div"), id, c.hours_to_show || 24, cfg.color || electrico?.[1] || "var(--acento)", true);
    }
    return t;
  },
  "weather-forecast"(c) {
    const id = c.entity, e = est(id), t = el("div", "tarjeta");
    t.append(el("h2", "", esc(c.name || "Tiempo")));
    if (!e) { t.append(el("div", "no-hay", "No existe")); return t; }
    const a = e.attrs || {};
    t.append(el("div", "tiempo", `<div style="font-size:46px">${I_TIEMPO[e.estado] || "⛅"}</div>
      <div><div class="t">${esc(a.temperature ?? "—")}${esc(a.temperature_unit || "°")}</div><div>${esc(T_TIEMPO[e.estado] || T_ESTADO[e.estado] || e.estado)}</div>
      <div class="nombre"><small>Humedad ${esc(a.humidity ?? "—")}% · viento ${esc(a.wind_speed ?? "—")} ${esc(a.wind_speed_unit || "")}</small></div></div>`));
    const dias = (a.prevision?.dias || []).slice(0, 5);
    if (dias.length) {                                          // la previsión de los próximos días, a la vista
      const tira = el("div", "tp-tira");
      dias.forEach((d, i) => tira.append(el("div", "tp-mini", `<small>${esc(diaCorto(d.dia, i).slice(0, 3))}</small><span>${I_TIEMPO[d.cielo] || "⛅"}</span><b>${grados(d.max)}</b><small>${grados(d.min)}</small>`)));
      t.append(tira);
    }
    t.style.cursor = "pointer"; t.title = "Pulsa para ver la previsión"; t.tabIndex = 0; t.setAttribute("role", "button");
    t.onclick = () => abrirTiempo(id);
    t.onkeydown = (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); abrirTiempo(id); } };
    return t;
  },
  "media-control"(c) {
    const id = c.entity, e = est(id), t = el("div", "tarjeta media");
    t.append(el("h2", "", esc(c.name || e?.nombre || id)));
    if (!e) { t.append(el("div", "no-hay", "No existe")); return t; }
    const a = e.attrs || {};
    t.append(el("div", "titulo", esc(a.media_title ? `${a.media_title}${a.media_artist ? " · " + a.media_artist : ""}` : textoEstado(id))));
    const g = el("div", "grupo");
    for (const [txt, acc, lab] of [["⏮", "media_previous_track", "Anterior"], [e.estado === "playing" ? "⏸" : "▶", "media_play_pause", "Pausa o seguir"], ["⏭", "media_next_track", "Siguiente"]]) {
      const b = el("button", "btn grande", txt); b.setAttribute("aria-label", lab); b.onclick = () => mandar(id, acc); g.append(b);
    }
    g.append(punto(id)); t.append(g);
    if (a.volume_level != null) {
      const r = el("input"); r.type = "range"; r.min = 0; r.max = 100; r.value = Math.round(a.volume_level * 100);
      r.setAttribute("aria-label", "Volumen"); r.onchange = () => mandar(id, "volume_set", r.value / 100); t.append(r);
    }
    return t;
  },
  "service-button"(c) {
    const t = el("div", "tarjeta");
    const b = el("button", "btn grande", esc(c.title || c.name || c.service));
    const [dom, srv] = String(c.service || "").split(".");
    b.onclick = () => servicio(dom, srv, c.service_data || c.data || {});
    t.append(b); return t;
  },
  "picture-entity"(c) {
    const id = c.entity, t = el("div", "tarjeta camara");
    t.append(el("h2", "", esc(c.name || est(id)?.nombre || id)));
    if (dominio(id) === "camera") {
      const img = el("img"); img.alt = "Cámara " + id; t.append(img);
      img.style.cursor = "zoom-in"; img.title = "Abrir la cámara en una ventana nueva";
      img.onclick = () => window.open(`/camara.html?id=${encodeURIComponent(id)}&nombre=${encodeURIComponent(c.name || est(id)?.nombre || id)}`, "_blank");
      const poner = () => img.src = `/api/camara?id=${encodeURIComponent(id)}&t=${Date.now()}`;
      poner(); const iv = setInterval(() => document.body.contains(img) ? poner() : clearInterval(iv), 10000);
    } else t.append(fila(id));
    return t;
  },
  "picture-elements"(c) {
    if (enTresD(c)) return planoTresD(c);
    if (typeof pv3dTarjeta === "function") c = pv3dTarjeta(c);   // en 3D: la foto 3D con todo recolocado
    const t = el("div", "tarjeta");
    if (c.title) t.append(el("h2", "", esc(c.title)));
    // la caja recorta; dentro, el lienzo (dibujo + etiquetas) es lo que se acerca a una habitación
    const p = el("div", "plano"), lz = el("div", "plano-lienzo"), cuenta = {}, temps = [];
    if (typeof pvAntes === "function") pvAntes(c, est);   // etiquetas por el id fijo del aparato
    p.append(lz);
    if (c.image) { const base = el("img"); base.src = c.image; base.alt = "Plano"; lz.append(base); }
    // plano hecho con el creador: cada habitación se ilumina cuando se enciende una de sus luces
    for (const s of c.ialab_plano?.salas || []) {
      if (s.puntos && typeof pvMontar === "function") continue;   // con su forma, la luz la pinta el plano vivo
      if (!s.capa || !(s.luces || []).some(id => est(id)?.estado === "on")) continue;
      const luz = el("img", "capa-sala"); luz.src = s.capa; luz.alt = ""; lz.append(luz);
    }
    (c.elements || []).forEach((x, i) => {
      const st = x.style || {};
      if (x.type === "image" && x.entity && x.state_image) {
        const img = el("img", "capa"); const s = est(x.entity)?.estado;
        const src = x.state_image[s] || x.image; if (!src) return;
        img.src = src; img.alt = ""; Object.assign(img.style, {left: st.left, top: st.top, width: st.width}); lz.append(img);
      } else if ((x.type === "state-label" || x.type === "state-icon" || x.type === "state-badge") && x.entity) {
        const k = claseEnPlano(x.entity), nombre = est(x.entity)?.nombre || x.entity;
        cuenta[k.tipo] = (cuenta[k.tipo] || 0) + (k.activo ? 1 : 0);
        if (k.tipo === "temp" && k.num != null) temps.push(k.num);
        const solo = k.tipo === "luz" || k.tipo === "mov" || (k.tipo === "puerta" && !k.activo);
        const l = el("div", `etq e-${k.tipo}${k.activo ? " activo" : ""}${k.fuera ? " fuera" : ""}${solo ? " redonda" : ""}`,
          (x.type === "state-icon" || solo || k.tipo !== "otro" ? icono(x.entity) : "") + (solo ? "" : ` <span>${esc(textoEstado(x.entity))}</span>`));
        if (k.color) l.style.setProperty("--c", k.color);
        l.dataset.i = i; l.title = `${nombre}: ${textoEstado(x.entity)}`;
        Object.assign(l.style, {left: st.left, top: st.top}); lz.append(l);
        if (k.tipo === "luz" && k.activo) { const h = el("div", "halo"); Object.assign(h.style, {left: st.left, top: st.top}); lz.insertBefore(h, lz.children[1] || null); }
        const accion = x.tap_action?.action || x.tap_action;
        l.onclick = ev => { if (document.body.classList.contains("editando")) return; ev.stopPropagation();
          if (accion === "toggle" && conmutable(x.entity)) { l.classList.toggle("activo"); mandar(x.entity, "toggle"); } else abrirDetalle(x.entity, l); };
        l.oncontextmenu = ev => { if (document.body.classList.contains("editando")) return; ev.preventDefault(); abrirDetalle(x.entity, l); };
      }
    });
    // resumen arriba: lo que se ve de un vistazo
    const r = el("div", "plano-resumen"), pon = (ic, txt, cls) => r.append(el("span", cls || "", mdi(ic) + " " + txt));
    if (cuenta.luz) pon("lightbulb-on", `${cuenta.luz} ${cuenta.luz === 1 ? "luz encendida" : "luces encendidas"}`, "r-luz");
    if (cuenta.mov) pon("motion-sensor", `Movimiento en ${cuenta.mov} ${cuenta.mov === 1 ? "sitio" : "sitios"}`, "r-mov");
    if (cuenta.puerta) pon("door-open", `${cuenta.puerta} ${cuenta.puerta === 1 ? "abierta" : "abiertas"}`, "r-puerta");
    if (temps.length) { const lo = Math.min(...temps), hi = Math.max(...temps), f = n => n.toLocaleString(IDIOMA_LOCALE, {maximumFractionDigits: 1});
      pon("thermometer", lo === hi ? `${f(lo)} °C` : `${f(lo)} – ${f(hi)} °C`, "r-temp"); }
    if (!r.children.length) pon("home-outline", "Todo tranquilo");
    p.append(r);
    if (typeof pvMontar === "function")
      pvMontar(c, p, lz, {E, est, mandar: id => mandar(id, "toggle"), detalle: abrirDetalle, icono,
        nombre: id => est(id)?.nombre || id, texto: textoEstado});
    t.append(p);   // solo el dibujo, sin lista debajo
    return t;
  },
  markdown(c) {
    const t = el("div", "tarjeta texto");
    const lineas = String(c.content || "").split("\n");
    for (const l of lineas) {
      const h = l.match(/^\s*#{1,6}\s+(.*)$/);
      if (h) { t.append(el("h2", "", esc(h[1]))); continue; }
      if (!l.trim()) continue;
      t.append(el("p", "", esc(l).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>")));
    }
    return t;
  },
  tile(c) { return baldosa(c); },
  "vertical-stack"(c) {   // una sola caja: el título de arriba (markdown/heading) y lo de dentro sin cajas sueltas
    const t = el("div", "tarjeta pila");
    for (const k of c.cards || []) {
      const x = pintar(k, true);
      if (x.nodeType !== 1) continue;
      if (k.type === "markdown" && x.children.length === 1 && x.firstChild.tagName === "H2") { t.append(x.firstChild); continue; }
      x.classList.remove("tarjeta"); x.classList.add("dentro"); t.append(x);
    }
    return vacia(t);
  },
  "horizontal-stack"(c) {
    const t = el("div", "tarjeta pila"), g = el("div", "fila-cajas");
    for (const k of c.cards || []) { const x = pintar(k, true); if (x.nodeType !== 1) continue; x.classList.remove("tarjeta"); x.classList.add("dentro"); g.append(x); }
    t.append(g); return vacia(t);
  },
  grid(c) {
    const t = el("div", "tarjeta pila"), g = el("div", "rejilla");
    if (c.title) t.append(el("h2", "", esc(c.title)));
    g.style.setProperty("--cols", Math.min(Number(c.columns) || 3, 4));
    for (const k of c.cards || []) { const x = pintar(k, true); if (x.nodeType !== 1) continue; x.classList.remove("tarjeta"); x.classList.add("dentro"); g.append(x); }
    t.append(g); return vacia(t);
  },
  heading(c) { const t = el("div", "tarjeta texto"); t.append(el("h2", "", esc(c.heading || c.title || ""))); return t; },
};

function idsDe(cfg) {
  const ids = new Set();
  if (enTresD(cfg)) return ids;   // el 3D se actualiza solo: si se repintara, volvería a cargar
  (function r(x) {
    if (Array.isArray(x)) x.forEach(r);
    else if (x && typeof x === "object") { for (const [k, v] of Object.entries(x)) { if (k === "entity" && typeof v === "string") ids.add(v); else r(v); } }
    else if (typeof x === "string" && /^[a-z_]+\.[a-z0-9_]+$/.test(x)) ids.add(x);
  })(cfg);
  // plano con habitaciones: lo que hay en ellas también lo repinta (plano_vivo.js)
  if (cfg?.type === "picture-elements" && typeof pvIds === "function") for (const i of pvIds(cfg)) ids.add(i);
  return ids;
}

function pintar(cfg, dentro) {
  const f = PINTOR[cfg.type];
  if (f) return f(cfg);
  // tarjeta que aún no sé pintar: enseño sus aparatos con mando, no un hueco
  const ids = [...idsDe(cfg)].filter(id => est(id));
  if (!ids.length) return document.createComment("tarjeta sin aparatos: " + cfg.type);
  const t = el("div", "tarjeta pila");
  if (cfg.title || cfg.name) t.append(el("h2", "", esc(cfg.title || cfg.name)));
  const g = el("div", "rejilla"); g.style.setProperty("--cols", ids.length > 4 ? 3 : 2);
  for (const id of ids) g.append(baldosa({entity: id}));
  t.append(g); return t;
}

function grafica(svg, id, horas, color) {
  fetch(`/api/serie?id=${encodeURIComponent(id)}&horas=${horas}`).then(r => r.json()).then(pts => {
    if (!pts.length) { svg.innerHTML = `<text x="4" y="28" style="fill:var(--muted)" font-size="12">sin historia aún</text>`; return; }
    const t0 = Date.now() / 1000 - horas * 3600, t1 = Date.now() / 1000;
    let lo = Math.min(...pts.map(p => p[1])), hi = Math.max(...pts.map(p => p[1]));
    if (hi === lo) { hi += 1; lo -= 1; }
    const xy = pts.map(([t, v]) => [((t - t0) / (t1 - t0)) * 300, 42 - ((v - lo) / (hi - lo)) * 38]);
    xy.push([300, xy[xy.length - 1][1]]);
    const d = xy.map((p, i) => (i ? "L" : "M") + p[0].toFixed(1) + " " + p[1].toFixed(1)).join(" ");
    svg.innerHTML = `<path d="${d} L300 46 L${xy[0][0].toFixed(1)} 46 Z" style="fill:${color}" opacity=".15"/><path d="${d}" fill="none" style="stroke:${color}" stroke-width="2"/>`;
  }).catch(() => {});
}

// Cada gráfica se pide a la casa una vez y vale tres minutos: la pantalla se repinta a menudo y no debe volver a pedirlas.
const SERIES = new Map();
function leerSerie(id, horas) {
  const clave = id + "|" + horas, ya = SERIES.get(clave);
  if (ya && Date.now() - ya.t < 180000) return ya.p;
  const p = fetch(`/api/serie?id=${encodeURIComponent(id)}&horas=${horas}`).then(r => { if (!r.ok) throw new Error("serie"); return r.json(); });
  SERIES.set(clave, {t: Date.now(), p});
  p.catch(() => { if (SERIES.get(clave)?.p === p) SERIES.delete(clave); });
  return p;
}

// La gráfica con sus valores: ahora, máximo, mínimo y media; rayas con su cifra, las horas abajo
// y, al pasar el dedo o el ratón, el valor de ese momento.
let secuenciaDegradado = 0;
function graficaRica(cont, id, horas, color = "var(--acento)", mini = false) {
  if (mini) cont.parentElement.style.setProperty("--serie-color", color);
  cont.className = "graf-rica" + (mini ? " mini" : "");
  if (!cont.querySelector(".gr-lienzo")) cont.innerHTML = `<p class="gr-nota">Cargando…</p>`;
  leerSerie(id, horas).then(pts => {
    pts = (pts || []).filter(p => Array.isArray(p) && isFinite(p[1]));
    if (!pts.length) { cont.innerHTML = `<p class="gr-nota">Sin historia aún: se va apuntando desde que el aparato manda datos.</p>`; return; }
    const u = est(id)?.attrs?.unit_of_measurement || "";
    const t1 = Date.now() / 1000, t0 = t1 - horas * 3600;
    const vs = pts.map(p => p[1]);
    let lo = Math.min(...vs), hi = Math.max(...vs);
    const ult = pts[pts.length - 1];
    // Máx y Mín: en una gráfica de un día o menos son los de HOY (desde las 00:00), no los de ayer por la tarde;
    // la raya sigue enseñando todas las horas pedidas. En gráficas de varios días, los de todo el tramo.
    const medianoche = new Date().setHours(0, 0, 0, 0) / 1000, deHoy = horas <= 24;
    const tramo = deHoy && !mini ? pts.filter(p => p[0] >= medianoche) : pts;
    const cuenta = tramo.length ? tramo : [ult];
    const pMax = cuenta.reduce((a, p) => p[1] > a[1] ? p : a), pMin = cuenta.reduce((a, p) => p[1] < a[1] ? p : a);
    const eMax = deHoy && !mini ? "Máx hoy" : "Máx", eMin = deHoy && !mini ? "Mín hoy" : "Mín";      // en pequeño no cabe «hoy»
    const vivo = parseFloat(est(id)?.estado), ahora = isFinite(vivo) ? vivo : ult[1];      // «ahora» es lo que marca en este momento
    // la media cuenta el tiempo que duró cada valor, no cuántas veces cambió
    let suma = 0, dur = 0;
    pts.forEach((p, i) => { const d = Math.max(0, (i + 1 < pts.length ? pts[i + 1][0] : t1) - Math.max(p[0], t0)); suma += p[1] * d; dur += d; });
    const media = dur ? suma / dur : ult[1];
    const dec = (hi - lo) >= 50 || Math.abs(hi) >= 1000 ? 0 : (hi - lo) >= 5 ? 1 : 2;
    const num = v => v.toFixed(dec).replace(".", ",") + (u ? " " + u : "");
    const cuando = t => { const d = new Date(t * 1000), h = d.toLocaleTimeString(IDIOMA_LOCALE, {hour: "2-digit", minute: "2-digit"});
      return horas > 24 ? d.toLocaleDateString(IDIOMA_LOCALE, {weekday: "short", day: "numeric"}) + " " + h : h; };
    const margen = (hi - lo) * 0.12 || Math.max(Math.abs(hi) * 0.05, 0.5), y0 = lo - margen, y1 = hi + margen;
    const W = 1000, H = 200, X = t => Math.max(0, (t - t0) / (t1 - t0)) * W, Y = v => H - ((v - y0) / (y1 - y0)) * H;
    const xy = pts.map(p => [X(p[0]), Y(p[1])]); xy.push([W, xy[xy.length - 1][1]]);
    if (hi === lo) xy.unshift([0, xy[0][1]]);                  // no ha cambiado en todo el rato: raya de lado a lado
    const d = xy.map((p, i) => (i ? "L" : "M") + p[0].toFixed(1) + " " + p[1].toFixed(1)).join(" ");
    const grad = "serie-" + (++secuenciaDegradado);
    const compacto = v => v.toLocaleString(IDIOMA_LOCALE, {maximumFractionDigits:u === "kWh" ? 3 : dec});
    const rayas = mini ? [(lo + hi) / 2] : [hi, (hi + lo) / 2, lo];
    cont.innerHTML = `
      ${mini ? `<div class="gr-cab"><span title="${cuando(pMin[0])}">${eMin} <b>${compacto(pMin[1])}</b></span><span>${document.documentElement.lang === "en" ? "Avg" : document.documentElement.lang === "pt-BR" ? "Média" : "Media"} <b>${compacto(media)}</b></span><span title="${cuando(pMax[0])}">${eMax} <b>${compacto(pMax[1])}</b></span></div>` : `
      <div class="gr-cab">${mini ? "" : `<span>Ahora <b>${num(ahora)}</b></span>`}<span>${eMax} <b>${num(pMax[1])}</b>${mini ? "" : ` <i>${cuando(pMax[0])}</i>`}</span><span>${eMin} <b>${num(pMin[1])}</b>${mini ? "" : ` <i>${cuando(pMin[0])}</i>`}</span>${mini ? "" : `<span>Media <b>${num(media)}</b></span>`}</div>`}
      <div class="gr-lienzo"><svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-hidden="true">
        ${rayas.map(v => `<line class="gr-raya" x1="0" x2="${W}" y1="${Y(v).toFixed(1)}" y2="${Y(v).toFixed(1)}"/>`).join("")}
        ${mini ? `<defs><linearGradient id="${grad}" x2="0" y2="1"><stop stop-color="var(--serie-color)" stop-opacity=".48"/><stop offset="1" stop-color="var(--serie-color)" stop-opacity=".025"/></linearGradient></defs>` : ""}
        <path d="${d} L${W} ${H} L${xy[0][0].toFixed(1)} ${H} Z" style="fill:${mini ? 'url(#'+grad+')' : color}" opacity="${mini ? 1 : .16}"/>
        <path class="gr-traza" d="${d}" fill="none" style="stroke:${color}"/>
        <line class="gr-cursor" x1="0" x2="0" y1="0" y2="${H}" hidden/></svg>
        ${mini ? `<span class="gr-fin" style="top:${Y(ult[1])/H*100}%"></span>` : rayas.map(v => `<span class="gr-cifra" style="top:${(Y(v) / H * 100).toFixed(1)}%">${num(v)}</span>`).join("")}
        <i class="gr-punto" hidden></i><div class="gr-flota" hidden></div></div>
      ${mini ? "" : `<div class="gr-eje"><span>${cuando(t0)}</span><span>${cuando((t0 + t1) / 2)}</span><span>ahora</span></div>`}`;
    const lienzo = cont.querySelector(".gr-lienzo"), cursor = cont.querySelector(".gr-cursor"), punto = cont.querySelector(".gr-punto"), flota = cont.querySelector(".gr-flota");
    punto.style.background = color;
    lienzo.onpointermove = (e) => {
      const r = lienzo.getBoundingClientRect(), t = t0 + Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * (t1 - t0);
      let p = pts[0]; for (const q of pts) { if (q[0] <= t) p = q; else break; }          // el valor que había en ese momento
      const x = X(Math.max(t, pts[0][0])), y = Y(p[1]);
      cursor.setAttribute("x1", x); cursor.setAttribute("x2", x); cursor.removeAttribute("hidden");
      punto.hidden = false; punto.style.left = (x / W * 100) + "%"; punto.style.top = (y / H * 100) + "%";
      flota.textContent = `${cuando(Math.max(t, pts[0][0]))} · ${num(p[1])}`; flota.hidden = false;
      flota.style.left = Math.max(0, Math.min(r.width - flota.offsetWidth, x / W * r.width - flota.offsetWidth / 2)) + "px";
    };
    lienzo.onpointerleave = () => { cursor.setAttribute("hidden", ""); punto.hidden = true; flota.hidden = true; };
  }).catch(() => { cont.innerHTML = `<p class="gr-nota">No se pudo leer la gráfica.</p>`; });
}

// La previsión del tiempo: las próximas horas y los próximos días, en una ventana.
function diaCorto(iso, i) {
  if (i === 0) return "Hoy";
  if (i === 1) return "Mañana";
  const d = new Date(iso + "T12:00:00"), s = d.toLocaleDateString(IDIOMA_LOCALE, {weekday: "long"});
  return s.charAt(0).toUpperCase() + s.slice(1);
}
function grados(v) { return v == null ? "—" : Math.round(v) + "°"; }
function abrirTiempo(id) {
  const e = est(id), p = e?.attrs?.prevision;
  let m = document.getElementById("tiempo-modal");
  if (!m) { m = el("div", "ed-modal"); m.id = "tiempo-modal"; m.setAttribute("role", "dialog"); m.setAttribute("aria-label", "Previsión del tiempo"); document.body.append(m); }
  const cerrar = () => { m.hidden = true; m.innerHTML = ""; };
  m.innerHTML = ""; m.hidden = false; m.onclick = (ev) => { if (ev.target === m) cerrar(); };
  const c = el("div", "ed-caja tiempo-caja"), a = e?.attrs || {};
  c.append(el("h2", "", "Previsión del tiempo"));
  c.append(el("div", "tiempo", `<div style="font-size:46px">${I_TIEMPO[e?.estado] || "⛅"}</div>
    <div><div class="t">${esc(a.temperature ?? "—")}${esc(a.temperature_unit || "°")}</div><div>${esc(T_TIEMPO[e?.estado] || e?.estado || "")}</div>
    <div class="nombre"><small>Humedad ${esc(a.humidity ?? "—")}% · viento ${esc(a.wind_speed ?? "—")} ${esc(a.wind_speed_unit || "")}</small></div></div>`));
  if (!p || !(p.dias || []).length) {
    c.append(el("p", "gr-nota", "Todavía no hay previsión: la casa la baja cada media hora. Si sigue sin salir, mira que la casa tenga internet."));
  } else {
    if ((p.horas || []).length) {
      c.append(el("h3", "", "Próximas horas"));
      const tira = el("div", "tp-horas");
      for (const h of p.horas) {
        const d = new Date(h.t * 1000);
        tira.append(el("div", "tp-hora", `<small>${String(d.getHours()).padStart(2, "0")} h</small><span class="tp-ico">${I_TIEMPO[h.cielo] || "⛅"}</span><b>${grados(h.temp)}</b><small class="${h.lluvia > 0 ? "tp-lluvia" : ""}">${h.lluvia > 0 ? String(h.lluvia).replace(".", ",") + " mm" : "&nbsp;"}</small>`));
      }
      c.append(tira);
    }
    c.append(el("h3", "", "Próximos días"));
    const dias = el("div", "tp-dias");
    p.dias.forEach((d, i) => dias.append(el("div", "tp-dia", `<span class="tp-nom">${esc(diaCorto(d.dia, i))}</span><span class="tp-ico">${I_TIEMPO[d.cielo] || "⛅"}</span><span class="tp-cielo">${esc(T_TIEMPO[d.cielo] || "")}</span><span class="${d.lluvia > 0 ? "tp-lluvia" : "tp-seco"}">${d.lluvia > 0 ? String(d.lluvia).replace(".", ",") + " mm" : "sin lluvia"}</span><span class="tp-temp"><b>${grados(d.max)}</b> / ${grados(d.min)}</span>`)));
    c.append(dias);
  }
  const pie = el("div", "as-pie"), b = el("button", "primario", "Cerrar"); b.type = "button"; b.onclick = cerrar; pie.append(b); c.append(pie);
  m.append(c);
}

function botonDetalle(id, nombre, clase = "") {
  const b = el("button", `abrir-detalle ${clase}`, esc(nombre));
  b.type = "button";
  b.dataset.detalle = id;
  b.setAttribute("aria-haspopup", "dialog");
  b.setAttribute("aria-label", `Ver ficha de ${nombre}`);
  b.onclick = () => abrirDetalle(id, b);
  return b;
}



// ---------- selector de iconos (buscas, ves el dibujo, pulsas)
let NOMBRES_MDI;
async function nombresMdi() {
  if (NOMBRES_MDI) return NOMBRES_MDI;
  const css = await (await fetch("/mdi/css/materialdesignicons.min.css")).text();
  NOMBRES_MDI = [...new Set([...css.matchAll(/\.mdi-([a-z0-9-]+)::?before/g)].map(m => m[1]))];
  return NOMBRES_MDI;
}
// palabras en castellano -> lo que se busca en los nombres de los iconos
const ICONO_ES = {luz: "lightbulb", bombilla: "lightbulb", lampara: "lamp", "lámpara": "lamp", enchufe: "power-plug", ventilador: "fan",
  aire: "air-conditioner", persiana: "window-shutter", cortina: "curtains", puerta: "door", ventana: "window", temperatura: "thermometer",
  humedad: "water-percent", agua: "water", fuga: "water-alert", sol: "solar", placa: "solar-panel", bateria: "battery", "batería": "battery",
  camara: "cctv", "cámara": "cctv", altavoz: "speaker", tele: "television", "televisión": "television", nevera: "fridge", lavadora: "washing-machine",
  horno: "stove", cocina: "stove", cama: "bed", sofa: "sofa", "sofá": "sofa", movimiento: "motion-sensor", alarma: "alarm-light", gas: "gas-cylinder",
  humo: "smoke-detector", termo: "water-boiler", calefaccion: "radiator", "calefacción": "radiator", riego: "sprinkler", jardin: "flower",
  "jardín": "flower", coche: "car", casa: "home", rayo: "flash", energia: "lightning-bolt", "energía": "lightning-bolt", reloj: "clock",
  interruptor: "toggle-switch", boton: "gesture-tap-button", "botón": "gesture-tap-button", candado: "lock", llave: "key", wifi: "wifi",
  router: "router-wireless", ordenador: "desktop-tower", sai: "power-plug-battery", contador: "meter-electric", tiempo: "weather-partly-cloudy",
  lluvia: "weather-rainy", viento: "weather-windy", gato: "cat", perro: "dog", escalera: "stairs", garaje: "garage", timbre: "doorbell"};
function elegirIcono(actual) {
  return new Promise(async listo => {
    const nombres = await nombresMdi();
    const dlg = el("dialog", "detalle-aparato elegir-icono");
    const cab = el("div", "detalle-cab");
    const vista = el("span", "detalle-icono", actual.startsWith("mdi:") ? mdi(actual.slice(4)) : mdi("help-circle-outline"));
    const tit = el("h2", "", "Elegir icono");
    const cerrar = el("button", "btn", "Cancelar"); cerrar.type = "button";
    cab.append(vista, tit, cerrar);
    const cuerpo = el("div", "detalle-cuerpo");
    const buscar = el("input"); buscar.type = "search"; buscar.placeholder = "Buscar: luz, enchufe, fan, persiana…";
    buscar.style.cssText = "width:100%;font-size:1rem;padding:10px;box-sizing:border-box";
    const quitar = el("button", "btn", "Quitar (volver al de siempre)"); quitar.type = "button";
    const rejilla = el("div", "rejilla-iconos");
    const nota = el("p", "detalle-nota");
    cuerpo.append(buscar, rejilla, nota, quitar);
    dlg.append(cab, cuerpo); document.body.append(dlg); dlg.showModal(); buscar.focus();
    let fin = null;
    const acabar = v => { fin = v; dlg.close(); };
    dlg.onclose = () => { dlg.remove(); listo(fin); };
    cerrar.onclick = () => acabar(null);
    quitar.onclick = () => acabar("");
    const pintar = () => {
      const q = buscar.value.trim().toLowerCase();
      const q2 = ICONO_ES[q] || q.replace(/\s+/g, "-");
      const lista = q ? nombres.filter(x => x.includes(q2) || x.includes(q)) : nombres;
      rejilla.replaceChildren();
      for (const nom of lista.slice(0, 240)) {
        const b = el("button", "icono-opcion" + ("mdi:" + nom === actual ? " elegido" : ""), mdi(nom) + `<small>${esc(nom)}</small>`);
        b.type = "button"; b.title = "mdi:" + nom;
        b.onclick = () => acabar("mdi:" + nom);
        rejilla.append(b);
      }
      nota.textContent = lista.length > 240 ? `${lista.length} iconos: escribe más para afinar.` : lista.length ? `${lista.length} iconos` : "Ninguno con ese nombre.";
    };
    buscar.oninput = pintar; pintar();
  });
}

// ---------- ficha de entidad y dispositivo
const GRUPOS_DETALLE = {control: "Controles", sensor: "Sensores", config: "Configuración",
  diagnostico: "Diagnóstico", oculta: "Entidades ocultas"};
const FUENTES_DETALLE = {zigbee: "Zigbee", tuya: "Tuya", midea: "Midea", broadlink: "Broadlink",
  camaras: "Cámaras", iammeter: "IAMMETER", red: "Red local", ialabhome: "IALABHOME", guardado: "Estado guardado"};
let fichaAbierta;

async function datosDetalle(ruta, id, signal) {
  const url = id == null ? ruta : `${ruta}?id=${encodeURIComponent(id)}`;
  const r = await fetch(url, {signal});
  if (!r.ok) return null;
  return r.json();
}

function identificarTuya(aparatos, id, idDispositivo) {
  const vinculo = (idDispositivo || "").startsWith("tuya:") ? idDispositivo.slice(5) : "";
  const aparato = aparatos.find(a => a.entidades?.some(e => e.id === id))
    || aparatos.find(a => vinculo && a.id === vinculo);
  return aparato || (vinculo ? {id: vinculo} : null);
}

function valorDetalle(linea) {
  if (est(linea.id)) return textoEstado(linea.id) ?? "Sin datos";
  if (linea.estado == null) return "Sin datos";
  return [T_ESTADO[linea.estado] || linea.estado, linea.unidad].filter(v => v !== "" && v != null).join(" ");
}

function senalDetalle(id, lineas) {
  const medidas = new Map();
  for (const x of [{id}, ...lineas]) {
    const e = est(x.id);
    const attrs = e?.attrs || {};
    for (const [k, titulo, unidad] of [["linkquality", "LQI (Zigbee)", ""], ["rssi", "RSSI", "dBm"],
      ["signal_strength", "Intensidad", ""], ["wifi_signal", "Wi-Fi", ""]]) {
      if (!medidas.has(titulo) && attrs[k] != null && typeof attrs[k] !== "object") {
        medidas.set(titulo, [attrs[k], unidad].filter(v => v !== "").join(" "));
      }
    }
    if (x.grupo !== "diagnostico" && attrs.device_class !== "signal_strength" && x.id !== id) continue;
    const etiqueta = /(?:linkquality|_lqi)(?:_|$)/i.test(x.id) ? "LQI (Zigbee)"
      : /(?:^|[_.])rssi(?:_|$)/i.test(x.id) ? "RSSI"
      : attrs.device_class === "signal_strength" || /(?:signal_strength|wifi_signal)(?:_|$)/i.test(x.id) ? "Intensidad" : "";
    const n = e?.estado ?? x.estado;
    if (etiqueta && n != null && n !== "" && Number.isFinite(Number(n))) {
      medidas.set(etiqueta, [n, attrs.unit_of_measurement || x.unidad].filter(v => v != null && v !== "").join(" "));
    }
  }
  return [...medidas].map(([etiqueta, valor]) => `${etiqueta}: ${valor}`).join(" · ") || "Sin datos de señal";
}

function listaDetalle(pares) {
  const lista = el("dl", "detalle-datos");
  for (const [clave, valor] of pares) {
    if (valor == null || valor === "") continue;
    const dato = el("div"), termino = el("dt"), contenido = el("dd");
    termino.textContent = clave;
    contenido.textContent = valor;
    dato.append(termino, contenido);
    lista.append(dato);
  }
  return lista;
}

function refrescarDetalle(ficha) {
  const e = est(ficha.id) || ficha.entidad || {};
  const estado = valorDetalle({id: ficha.id, ...e});
  if (ficha.auto) {                          // una auto: encendida o no, cuántas veces ha saltado y la última
    ficha.estado.textContent = ficha.auto.activa ? "Encendida" : "Apagada";
    ficha.senal.textContent = `${ficha.auto.veces || 0}`;
    ficha.fecha.textContent = ficha.auto.ultima ? new Date(ficha.auto.ultima * 1000).toLocaleString(IDIOMA_LOCALE) : "Aún no ha saltado";
    for (const [linea, nodo] of ficha.estados) nodo.textContent = valorDetalle(linea);
    return;
  }
  ficha.estado.textContent = estado;
  ficha.senal.textContent = senalDetalle(ficha.id, ficha.lineas);
  ficha.fecha.textContent = e.ts ? new Date(e.ts * 1000).toLocaleString(IDIOMA_LOCALE) : "Sin datos";
  for (const [linea, nodo] of ficha.estados) nodo.textContent = valorDetalle(linea);
}

const ACCIONES_ES = {turn_on: "Encender", turn_off: "Apagar", toggle: "Cambiar", open_cover: "Subir", close_cover: "Bajar",
  stop_cover: "Parar", set_cover_position: "Posición", set_hvac_mode: "Modo", set_temperature: "Temperatura",
  set_fan_mode: "Ventilador", select_option: "Elegir", set_value: "Poner", press: "Pulsar", lock: "Cerrar", unlock: "Abrir"};

async function abrirDetalle(id, disparador) {
  const anterior = fichaAbierta;
  anterior?.peticion.abort();
  const dialogo = anterior?.dialogo || el("dialog", "detalle-aparato");
  const volver = anterior?.volver || disparador || document.activeElement;
  const peticion = new AbortController();
  const ficha = fichaAbierta = {id, dialogo, volver, peticion, lineas: [], estados: []};
  const e = est(id);
  const titulo = el("h2"); titulo.id = "detalle-aparato-titulo";
  titulo.textContent = e?.nombre || id;
  const cerrar = el("button", "btn detalle-cerrar", "Cerrar");
  cerrar.type = "button";
  cerrar.onclick = () => dialogo.close();
  dialogo.setAttribute("aria-labelledby", titulo.id);
  dialogo.onclick = ev => { if (ev.target === dialogo) dialogo.close(); };
  dialogo.onclose = () => {
    fichaAbierta?.peticion.abort();
    fichaAbierta = null;
    dialogo.remove();
    if (volver?.isConnected) volver.focus();
    else [...document.querySelectorAll("[data-detalle]")].find(b => b.dataset.detalle === volver?.dataset?.detalle)?.focus();
  };
  const cab = el("div", "detalle-cab");
  cab.append(el("span", "detalle-icono", icono(id)), titulo, cerrar);
  const cuerpo = el("div", "detalle-cuerpo");
  const cargando = el("p", "detalle-nota", "Cargando ficha…"); cargando.setAttribute("role", "status");
  cuerpo.append(cargando);
  dialogo.replaceChildren(cab, cuerpo);
  if (!dialogo.isConnected) { document.body.append(dialogo); dialogo.showModal(); }
  cerrar.focus();
  let d, aparato;
  try { d = await datosDetalle("/api/ficha", id, peticion.signal); } catch (_) {}
  if (fichaAbierta !== ficha) return;
  const ap = d?.aparato || {};
  if (ap.id) {
    try { aparato = await datosDetalle("/api/dispositivo", ap.id, peticion.signal); } catch (_) {}
    if (fichaAbierta !== ficha) return;
  }
  aparato = aparato || {};
  const fuente = est(id)?.fuente || e?.fuente;
  const idDispositivo = aparato.id || ap.id;
  const esTuya = fuente === "tuya" || aparato.integracion === "tuya"
    || /^tuya\b/i.test(d?.integracion || "") || (idDispositivo || "").startsWith("tuya:");
  let tuya;
  if (esTuya) {
    let inventario;
    try { inventario = await datosDetalle("/api/tuya/aparatos", null, peticion.signal); } catch (_) {}
    if (fichaAbierta !== ficha) return;
    tuya = identificarTuya(inventario?.aparatos || [], id, idDispositivo);
  }
  ficha.entidad = d;
  ficha.lineas = [...new Map([...(tuya?.entidades || []), ...(d?.entidades || []), ...(aparato.lineas || [])]
    .map(x => [x.id, x])).values()];
  const nombre = est(id)?.nombre || d?.nombre || id;
  titulo.textContent = nombre;
  cuerpo.replaceChildren();
  if (!d) cuerpo.append(el("p", "detalle-nota", e ? "Mostrando los datos disponibles en el panel." : "No se encontraron datos de esta entidad."));
  ficha.estado = el("strong");
  ficha.senal = el("span");
  ficha.fecha = el("time");
  const resumen = el("div", "detalle-resumen");
  for (const [etiqueta, valor] of [["Estado", ficha.estado], ["Señal", ficha.senal], ["Último dato", ficha.fecha]]) {
    const bloque = el("div");
    bloque.append(el("span", "detalle-etiqueta", etiqueta), valor);
    resumen.append(bloque);
  }
  const porque = el("p", "detalle-porque", "Buscando por qué cambió…");
  fetch(`/api/sabe/porque?id=${encodeURIComponent(id)}`).then(r => r.json())
    .then(j => { porque.innerHTML = `<b>¿Por qué?</b> ${esc(j.texto || "Sin datos.")}`; })
    .catch(() => { porque.textContent = ""; });
  // Por dónde llega IALABHOME a este aparato ahora (Zigbee, red de casa o nube) y su última orden
  const ruta = el("p", "detalle-porque detalle-ruta", "");
  fetch(`/api/entidad/ruta?id=${encodeURIComponent(id)}`).then(r => r.json()).then(j => {
    const c = j.conexion || {}, o = j.ultima_orden;
    const hace = s => s == null ? "" : s < 90 ? `${s} s` : s < 5400 ? `${Math.round(s / 60)} min` : s < 172800 ? `${Math.round(s / 3600)} h` : `${Math.round(s / 86400)} días`;
    let h = c.camino ? `<b>Cómo va:</b> ${esc(c.camino)}${c.detalle ? ` <small>— ${esc(c.detalle)}</small>` : ""}` : "";
    if (j.sensor)
      h += `${h ? "<br>" : ""}<b>Último mensaje:</b> ${j.ultimo_mensaje_s != null ? "hace " + hace(j.ultimo_mensaje_s) : "no se sabe"}`
        + (j.sin_comunicacion ? ` · <b style="color:var(--mal,#ff6b6b)">sin comunicación</b>: el valor es el último que dio`
                              : ` · <b>valor sin cambiar</b> desde hace ${hace(j.sin_cambiar_s)}`);
    if (o) {
      const hora = new Date(o.ts * 1000).toLocaleTimeString(IDIOMA_LOCALE, {hour: "2-digit", minute: "2-digit"});
      const acc = ACCIONES_ES[o.accion] || o.accion;
      const val = o.valor == null ? "" : ` ${o.valor}`;
      const res = o.resultado === "cumplida" ? "✓ cumplida" : o.resultado === "esperando" ? "… esperando"
        : o.resultado === "ya estaba así" ? "✓ ya estaba así" : o.resultado === "sin comprobar" ? "enviada (no se puede comprobar)"
        : `✗ ${o.resultado}`;
      h += `${h ? "<br>" : ""}<b>Última orden:</b> ${esc(acc + val)} · ${hora} · por ${esc(o.camino.toLowerCase())} · ${esc(res)}`
        + (o.causa ? ` <small>(${esc(o.causa)})</small>` : "");
    }
    if (j.auto && fichaAbierta === ficha) {     // es una auto: qué hace, y se abre y se enciende desde aquí
      const a = j.auto;
      ficha.auto = a;
      const et = resumen.querySelectorAll(".detalle-etiqueta");
      if (et[1]) et[1].textContent = "Veces que ha saltado";
      if (et[2]) et[2].textContent = "Última vez";
      refrescarDetalle(ficha);
      h = `<b>Qué hace:</b> ${esc(a.resumen || "")}`
        + (a.entiende ? "" : `<br><b style="color:var(--mal,#ff6b6b)">Tiene cosas que IALABHOME aún no entiende:</b> ábrela y cámbialas`)
        + (a.error ? `<br><b style="color:var(--mal,#ff6b6b)">Último fallo:</b> ${esc(a.error)}` : "")
        + (h ? `<br>${h}` : "");
      const botones = el("div", "grupo");
      const abrir = el("button", "btn", "✎ Abrir para cambiarla"); abrir.type = "button";
      abrir.onclick = async () => {
        const x = await (await fetch(`/api/autos/texto?id=${encodeURIComponent(id)}`)).json();
        dialogo.close();
        editarAuto(id, x.texto || "");
      };
      const poner = el("button", "btn", a.activa ? "Apagarla" : "Encenderla"); poner.type = "button";
      poner.onclick = async () => {
        const r = await (await fetch("/api/autos/activar", {method: "POST", headers: {"Content-Type": "application/json"},
          body: JSON.stringify({id, activa: !a.activa})})).json();
        if (!r.ok) { alert(r.error || "No se pudo"); return; }
        a.activa = !a.activa;
        poner.textContent = a.activa ? "Apagarla" : "Encenderla";
        refrescarDetalle(ficha);
      };
      botones.append(abrir, poner);
      ruta.after(botones);
    }
    ruta.innerHTML = h;
    ruta.hidden = !h;
  }).catch(() => { ruta.hidden = true; });
  cuerpo.append(resumen, porque, ruta);
  const numero = parseFloat(est(id)?.estado ?? d?.estado);
  if (!isNaN(numero) && !conmutable(id)) {                    // lo que mide con número enseña su gráfica: 6 h, 24 h o 7 días
    const caja = el("div", "detalle-grafica"), sel = el("div", "grupo"), graf = el("div");
    for (const [t, h] of [["6 h", 6], ["24 h", 24], ["7 días", 168]]) {
      const b = el("button", "btn", t); b.type = "button";
      b.onclick = () => { for (const o of sel.children) o.classList.toggle("activa", o === b); graficaRica(graf, id, h); };
      sel.append(b);
    }
    caja.append(graf, sel); cuerpo.append(caja); sel.children[1].click();
  }
  cuerpo.append(listaDetalle([
    ["ID de entidad", id], ["Integración", aparato.integracion_nombre || d?.integracion || FUENTES_DETALLE[fuente] || fuente],
    ["Dispositivo", aparato.nombre || ap.nombre || tuya?.nombre], ["ID de dispositivo (Tuya)", esTuya ? tuya?.id || "Sin ID facilitado por Tuya" : ""],
    ["Fabricante", aparato.fabricante], ["Modelo", aparato.modelo || ap.tipo], ["Firmware", aparato.firmware],
    ["Área", aparato.area], ["A través de", aparato.via || tuya?.gateway], ["Dirección IP", aparato.ip || tuya?.ip],
    ["Conexión", (aparato.conectado ?? ap.conectado) === true ? "Conectado" : (aparato.conectado ?? ap.conectado) === false ? "Sin respuesta" : ""],
    ["Clase de entidad", d?.clase], ["Nombre original", d?.nombre_original !== nombre ? d?.nombre_original : ""],
  ]));
  if (e || d) {
    // Configuración de la entidad: nombre, icono (lista con dibujos y buscador), visible → Actualizar
    const conf = el("div", "detalle-seccion conf-entidad");
    conf.append(el("h3", "", "Configuración"));
    const ent = est(id) || {};
    const cNom = el("label", "campo-conf", "<small>Nombre</small>");
    const iNom = el("input"); iNom.value = nombre; cNom.append(iNom);
    let elegido = ent.icono_propio || "";
    const cIco = el("div", "campo-conf");
    const bIco = el("button", "selector-icono"); bIco.type = "button";
    const pintaBIco = () => {
      const muestra = elegido || (ent.attrs?.icon) || "";
      bIco.innerHTML = `<span class="ico-actual">${muestra.startsWith("mdi:") ? mdi(muestra.slice(4)) : icono(id)}</span>`
        + `<span><small>Icono</small><br>${esc(elegido || "El de siempre")}</span><span class="flecha">▾</span>`;
    };
        const lista = el("div", "lista-iconos"); lista.hidden = true;
    const busca = el("input"); busca.type = "search"; busca.placeholder = "🔍 Buscar icono: luz, enchufe, fan…";
    const filas = el("div", "filas-iconos");
    lista.append(busca, filas);
    const pintaLista = async () => {
      const nombres = await nombresMdi();
      const q = busca.value.trim().toLowerCase(), q2 = ICONO_ES[q] || q.replace(/\s+/g, "-");
      const hay = q ? nombres.filter(x => x.includes(q2) || x.includes(q)) : nombres;
      filas.replaceChildren();
      const fila0 = el("button", "fila-icono", mdi("restore") + "<span>El de siempre</span>"); fila0.type = "button";
      fila0.onclick = () => { elegido = ""; lista.hidden = true; pintaBIco(); };
      if (!q) filas.append(fila0);
      for (const nom of hay.slice(0, 150)) {
        const f = el("button", "fila-icono" + ("mdi:" + nom === elegido ? " elegido" : ""), mdi(nom) + `<span>mdi:${esc(nom)}</span>`); f.type = "button";
        f.onclick = () => { elegido = "mdi:" + nom; lista.hidden = true; pintaBIco(); };
        filas.append(f);
      }
      if (hay.length > 150) filas.append(el("p", "detalle-nota", `${hay.length} iconos: escribe más para afinar.`));
      if (!hay.length) filas.append(el("p", "detalle-nota", "Ninguno con ese nombre."));
    };
    busca.oninput = pintaLista;
    bIco.onclick = () => { lista.hidden = !lista.hidden; if (!lista.hidden) { busca.value = ""; pintaLista(); busca.focus(); } };
    pintaBIco(); cIco.append(bIco, lista);
    // personalizar: la unidad que enseña y de qué tipo es (vacío = lo de siempre)
    const attrsDeSiempre = ent.attrs || {};
    const cUni = el("label", "campo-conf", "<small>Unidad</small>");
    const iUni = el("input"); iUni.value = ent.unidad_propia || ""; iUni.maxLength = 24;
    iUni.placeholder = ent.unidad_propia ? "La de siempre" : (attrsDeSiempre.unit_of_measurement || "Sin unidad");
    cUni.append(iUni);
    const cCla = el("label", "campo-conf", "<small>Qué es</small>");
    const iCla = el("select");
    const deSiempre = el("option", "", "Lo de siempre"); deSiempre.value = ""; iCla.append(deSiempre);
    for (const [valor, texto] of TIPOS_DE_APARATO[id.split(".")[0]] || []) {
      const o = el("option", "", esc(texto)); o.value = valor; iCla.append(o);
    }
    if (ent.clase_propia && ![...iCla.options].some(o => o.value === ent.clase_propia)) {
      const o = el("option", "", esc(ent.clase_propia)); o.value = ent.clase_propia; iCla.append(o);
    }
    iCla.value = ent.clase_propia || "";
    cCla.append(iCla);
    const personalizable = iCla.options.length > 1 || !isNaN(parseFloat(ent.estado));
    const cId = el("label", "campo-conf", "<small>ID de la entidad</small>");
    const iId = el("input"); iId.value = id; iId.readOnly = true; cId.append(iId);
    const cVis = el("label", "campo-conf fila-vis");
    const iVis = el("input"); iVis.type = "checkbox"; iVis.checked = !ent.oculta;
    cVis.append(el("span", "", "<b>Visible</b><br><small>Si la quitas, no sale en los paneles; sigue funcionando en las autos.</small>"), iVis);
    const act = el("button", "btn primario", "Guardar"); act.type = "button";
    act.onclick = async () => {
      try {
        if (iNom.value.trim() !== nombre) {
          await fetch("/api/nombre", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({id, nombre: iNom.value.trim()})});
        }
        const j = await (await fetch("/api/entidad/ajustar", {method: "POST", headers: {"Content-Type": "application/json"},
          body: JSON.stringify({id, icono: elegido, oculta: !iVis.checked, unidad: iUni.value.trim(), clase: iCla.value})})).json();
        if (!j.ok) return aviso(j.error || "No se pudo");
        Object.assign(E, await (await fetch("/api/estados")).json());
        aviso("Guardado", true); pintarVista(); if (fichaAbierta === ficha) abrirDetalle(id);
      } catch (_) { aviso("No se pudo guardar"); }
    };
    conf.append(cNom, cIco);
    if (personalizable) conf.append(cUni, cCla);
    conf.append(cId, cVis, act);
    cuerpo.append(conf);
    const botones = el("div"); botones.style.cssText = "display:flex;gap:8px;flex-wrap:wrap;margin-top:8px";
    if (aparato.id) {
      const dev = el("button", "btn", "Abrir el dispositivo →");
      dev.onclick = () => { dialogo.close(); location.hash = "dispositivos?" + new URLSearchParams({p: "dispositivos", ap: aparato.id}); vistaActual = -5; pintarVista(); };
      botones.append(dev);
    }
    const camb = el("button", "btn", "Cambiar por otro aparato…");
    camb.onclick = () => { camb.disabled = true; cuerpo.append(cambiarAparato(id)); };
    botones.append(camb);
    cuerpo.append(botones);
  }
  const relacionadas = ficha.lineas.filter(x => x.id !== id);
  if (relacionadas.length) {
    cuerpo.append(el("h3", "", "Entidades del dispositivo"));
    for (const [grupo, etiqueta] of Object.entries(GRUPOS_DETALLE)) {
      const lineas = relacionadas.filter(x => (x.grupo || "sensor") === grupo);
      if (!lineas.length) continue;
      const seccion = el("details", "detalle-seccion");
      seccion.open = grupo === "diagnostico";
      seccion.append(el("summary", "", `${etiqueta} · ${lineas.length}`));
      for (const x of lineas) {
        const fila = el("div", "detalle-relacion");
        const boton = botonDetalle(x.id, x.nombre || x.id);
        if (x.nombre && x.nombre !== x.id) {
          const identificador = el("code", "detalle-id-entidad");
          identificador.textContent = x.id;
          boton.append(identificador);
        }
        const valor = el("span", "detalle-valor");
        fila.append(boton, valor);
        seccion.append(fila);
        ficha.estados.push([x, valor]);
      }
      cuerpo.append(seccion);
    }
  }
  if (aparato.actividad?.length) {
    const actividad = el("details", "detalle-seccion");
    actividad.append(el("summary", "", "Actividad reciente"));
    actividad.append(listaDetalle(aparato.actividad.map(x => [
      [horaDe(x.t), x.nombre || x.id].filter(Boolean).join(" · "),
      [T_ESTADO[x.valor] || x.valor, x.causa].filter(Boolean).join(" · "),
    ])));
    cuerpo.append(actividad);
  }
  const attrs = e?.attrs || {};
  const privado = /(?:password|passwd|contrase|secret|token|clave|api[_-]?key|local[_-]?key|credential|authorization|cookie)/i;
  const campos = Object.entries(attrs).filter(([k]) => !privado.test(k));
  if (campos.length) {
    const atributos = el("details", "detalle-seccion");
    atributos.append(el("summary", "", "Atributos de la entidad"));
    atributos.append(listaDetalle(campos.map(([k, v]) => [k, typeof v === "object"
      ? JSON.stringify(v, (llave, valor) => privado.test(llave) ? undefined : valor, 2) : String(v)])));
    cuerpo.append(atributos);
  }
  refrescarDetalle(ficha);
}

// ---------- ventana de una entidad
document.addEventListener("click", ev => {
  if (!ev.target.closest || ev.target.closest("button, input, select, a, .interruptor, .grupo")) return;
  const f = ev.target.closest("[data-ficha]");
  if (f) abrirDetalle(f.dataset.ficha, f);
});
const TXT_ESTADO = {on: "Encendido", off: "Apagado", open: "Abierto", closed: "Cerrado", unavailable: "No disponible",
  unknown: "Desconocido", home: "En casa", not_home: "Fuera", playing: "Reproduciendo", idle: "En reposo"};
function txtFicha(e) {
  if (e.estado === null || e.estado === undefined) return "Desconocido";
  return (TXT_ESTADO[e.estado] || e.estado) + (e.unidad ? " " + e.unidad : "");
}
async function abrirFicha(id) {
  let fondo = document.querySelector(".ventana-ficha");
  if (!fondo) {
    fondo = el("div", "ventana-ficha");
    fondo.onclick = ev => { if (ev.target === fondo) cerrarFicha(); };
    document.body.append(fondo);
    document.addEventListener("keydown", ev => { if (ev.key === "Escape") cerrarFicha(); });
  }
  fondo.dataset.id = id;
  let d;
  try { d = await (await fetch(`/api/ficha?id=${encodeURIComponent(id)}`)).json(); } catch { return aviso("Sin conexión con IALABHOME"); }
  if (d.error) return aviso("Esa entidad no existe");
  const caja = el("div", "cuerpo-ficha"); fondo.textContent = ""; fondo.append(caja);
  const cab = el("div", "cab-ficha");
  const x = el("button", "btn", "✕"); x.setAttribute("aria-label", "Cerrar"); x.onclick = cerrarFicha;
  const tit = el("div"); tit.append(el("div", "d", esc([d.aparato.nombre, d.integracion].filter(Boolean).join(" · "))), el("h2", "", esc(d.nombre)));
  cab.append(el("div", "ico", icono(id)), tit, x); caja.append(cab);
  // pestañas: Info · Aparato · Configuración
  const tabs = el("div", "tabs-ficha"), zona = el("div");
  const pest = [["Info", info], ["Aparato", aparato], ["Configuración", configuracion]];
  for (const [t, fn] of pest) {
    const b = el("button", "btn", t);
    b.onclick = () => { for (const o of tabs.children) o.classList.toggle("activa", o === b); zona.textContent = ""; fn(); };
    tabs.append(b);
  }
  caja.append(tabs, zona);
  tabs.children[0].classList.add("activa"); info();

  function info() {
    const v = el("div", "valor-ficha");
    if (conmutable(id)) { v.append(el("span", "", esc(txtFicha(d))), interruptor(id, d.nombre)); }
    else v.textContent = txtFicha(d);
    zona.append(v);
    if (d.ts) zona.append(el("div", "d", "Último dato: " + esc(horaDe(d.ts))));
    if (d.estado !== null && !isNaN(parseFloat(d.estado))) {
      const sel = el("div", "grupo");
      const svg = el("div");
      for (const [t, h] of [["6 h", 6], ["24 h", 24], ["7 días", 168]]) {
        const b = el("button", "btn", t); b.onclick = () => { for (const o of sel.children) o.classList.toggle("activa", o === b); graficaRica(svg, id, h); };
        sel.append(b);
      }
      zona.append(svg, sel); sel.children[1].click();
    }
  }
  function aparato() {
    if (!d.aparato.nombre) zona.append(el("p", "d", "Esta entidad no pertenece a ningún aparato con más entidades."));
    else zona.append(el("p", "d", esc(d.aparato.nombre + (d.aparato.tipo ? " · " + d.aparato.tipo : "") +
      (d.aparato.conectado === true ? " · conectado" : d.aparato.conectado === false ? " · no contesta" : ""))));
    if (d.aparato.id) {
      const b = el("button", "btn", "Abrir el dispositivo →");
      b.onclick = () => { cerrarFicha(); location.hash = "dispositivos?" + new URLSearchParams({p: "dispositivos", ap: d.aparato.id}); vistaActual = -5; pintarVista(); };
      zona.append(b);
    }
    for (const [g, t] of GRUPOS_AP) {
      const es = d.entidades.filter(e => e.grupo === g);
      if (!es.length) continue;
      zona.append(el("h3", "", t));
      for (const e of es) {
        const f = el("div", "fila"); f.dataset.ficha = e.id; f.title = e.id;
        f.append(el("div", "ico", icono(e.id)), el("div", "nombre", esc(e.nombre) + `<small style="display:block;opacity:.6">${esc(e.id)}</small>`));
        if (conmutable(e.id) && e.estado !== null) f.append(interruptor(e.id, e.nombre_largo));
        else if (e.opciones.length) {
          const s = el("select"); for (const o of e.opciones) { const op = el("option", "", esc(o)); op.value = o; op.selected = o === e.estado; s.append(op); }
          s.onchange = () => mandar(e.id, "select_option", s.value); f.append(s);
        } else f.append(el("span", "valor", esc(txtFicha(e))));
        zona.append(f);
      }
    }
  }
  function configuracion() {
    const l1 = el("label", "campo-ficha", "Nombre"); const nom = el("input"); nom.value = d.nombre; l1.append(nom);
    const l2 = el("label", "campo-ficha", "ID de la entidad"); const ide = el("input"); ide.value = id; ide.readOnly = true; l2.append(ide);
    const l4 = el("label", "campo-ficha", "Icono (mdi:…; vacío = el de siempre)");
    const filaIco = el("div"); filaIco.style.cssText = "display:flex;gap:10px;align-items:center;margin-top:4px";
    const prev = el("div", "ico", icono(id)); const ico = el("input"); ico.value = d.icono_propio || ""; ico.placeholder = d.icono || "mdi:lightbulb";
    ico.style.flex = "1"; ico.setAttribute("list", "lista-iconos");
    ico.oninput = () => { const v = ico.value.trim().replace(/^mdi:/, ""); prev.innerHTML = v ? mdi(v) : icono(id); };
    filaIco.append(prev, ico); l4.append(filaIco);
    zona.append(l1, l4, l2);
    const ayuda = el("p", "d", 'Busca el nombre en <a href="https://pictogrammers.com/library/mdi/" target="_blank" rel="noopener">pictogrammers.com/library/mdi</a> (por ejemplo «lightbulb», «fan», «air-conditioner», «power-plug»).');
    zona.append(ayuda);
    if (!document.getElementById("lista-iconos")) {
      const dl = el("datalist"); dl.id = "lista-iconos";
      for (const n of ["lightbulb", "lightbulb-outline", "ceiling-light", "lamp", "led-strip-variant", "power-plug", "power-socket-eu", "fan",
        "air-conditioner", "thermometer", "water-percent", "radiator", "water-boiler", "washing-machine", "fridge", "television",
        "speaker", "window-shutter", "curtains", "door", "garage", "gate", "lock", "motion-sensor", "smoke-detector", "gas-cylinder",
        "flash", "lightning-bolt", "solar-power", "battery", "home", "sofa", "bed", "desk-lamp", "pump", "sprinkler", "cctv", "bell", "alarm-light"])
        { const o = el("option"); o.value = "mdi:" + n; dl.append(o); }
      document.body.append(dl);
    }
    if (d.unidad) { const l3 = el("label", "campo-ficha", "Unidad"); const u = el("input"); u.value = d.unidad; u.readOnly = true; l3.append(u); zona.append(l3); }
    if (d.renombrado) zona.append(el("p", "d", "Nombre de siempre: " + esc(d.nombre_original || "—") + " (deja el nombre vacío para volver a él)"));
    const b = el("button", "btn primario", "Guardar");
    b.onclick = async () => {
      const j = await (await fetch("/api/entidad/ajustar", {method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({id, nombre: nom.value === d.nombre && !d.renombrado ? "" : nom.value, icono: ico.value})})).json();
      if (!j.ok) return aviso(j.error || "No se pudo");
      Object.assign(E, await (await fetch("/api/estados")).json());
      aviso("Guardado", true); pintarVista(); abrirFicha(id);
    };
    zona.append(b);
  }
}
function cerrarFicha() { document.querySelector(".ventana-ficha")?.remove(); }

// ---------- Dispositivos y entidades
const GRUPOS_AP = [["control", "Controles"], ["sensor", "Sensores"], ["config", "Configuración"], ["diagnostico", "Diagnóstico"],
  ["oculta", "Deshabilitadas"]];
const pintaDispositivos_abiertos = new Set();   // bloques que el usuario dejó abiertos
async function pintarDispositivos() {
  const main = document.getElementById("tablero");
  main.className = "dispositivos"; main.innerHTML = ""; montadas.length = 0;
  const par = new URLSearchParams((location.hash.split("?")[1] || ""));
  const pest = par.get("p") || "integraciones", filtro = par.get("int") || "", apId = par.get("ap") || "";
  const ir = (p, extra = {}) => { const q = new URLSearchParams({p, ...extra}); location.hash = "dispositivos?" + q; pintarDispositivos(); };
  const vuelta = pintarDispositivos.vuelta = (pintarDispositivos.vuelta || 0) + 1;   // si llegan dos a la vez, pinta solo la última
  let D; try { D = await (await fetch("/api/dispositivos")).json(); } catch { main.append(el("div", "tarjeta", "Sin conexión con IALABHOME")); return; }
  if (vuelta !== pintarDispositivos.vuelta) return;
  main.innerHTML = "";
  const caja = el("div", "tarjeta disp"); main.append(caja);
  const cab = el("div", "disp-cab");
  cab.append(el("h2", "", "Dispositivos y entidades"));
  const tabs = el("div", "tabs-ficha");
  for (const [k, t] of [["integraciones", "Integraciones"], ["dispositivos", "Dispositivos"], ["entidades", "Entidades"]]) {
    const b = el("button", "btn" + (pest === k ? " activa" : ""), t); b.onclick = () => ir(k, filtro ? {int: filtro} : {}); tabs.append(b);
  }
  cab.append(tabs); caja.append(cab);
  const nomInt = Object.fromEntries(D.integraciones.map(i => [i.id, i.nombre]));
  if (apId) return pintarUnAparato(caja, apId, ir);
  const busca = el("input"); busca.placeholder = "Buscar…"; busca.className = "disp-buscar";
  const lista = el("div");
  if (filtro) {
    const f = el("div", "disp-filtro", "Integración: <b>" + esc(nomInt[filtro] || filtro) + "</b> ");
    const q = el("button", "btn", "✕ quitar filtro"); q.onclick = () => ir(pest); f.append(q); caja.append(f);
  }
  if (pest !== "integraciones") caja.append(busca);
  if (pest === "dispositivos" && filtro === "zigbee" && !apId) {   // Zigbee colgado: se reinicia solo él, sin tocar lo demás
    const b = el("button", "btn", trH("Reiniciar Zigbee")), m = el("span", "msg");
    b.onclick = async () => {
      if (!confirm(trH("¿Reiniciar Zigbee? Los aparatos Zigbee no contestarán durante unos 30 segundos."))) return;
      b.disabled = true; m.textContent = trH("Reiniciando…");
      try {
        const r = await (await fetch("/api/zigbee/reiniciar", {method: "POST", headers: {"Content-Type": "application/json"}, body: "{}"})).json();
        m.textContent = r.ok ? trH("Hecho: Zigbee vuelve en unos 30 segundos.") : r.error;
      } catch { m.textContent = trH("No contesta IALABHOME."); }
      setTimeout(() => { b.disabled = false; }, 20000);
    };
    const fila = el("div"); fila.style.cssText = "margin:0 0 12px;display:flex;gap:10px;align-items:center"; fila.append(b, m); caja.append(fila);
  }
  if (pest === "dispositivos") {
    const bh = el("button", "btn", "Habitaciones"); bh.onclick = () => gestionarHabitaciones(caja, () => ir("dispositivos"));
    caja.append(bh);
  }
  caja.append(lista);
  if (pest === "integraciones") {
    const mas = el("a", "btn primario", trH("＋ Añadir integración")); mas.href = "/ajustes#anadir-integracion";
    mas.style.cssText = "display:inline-block;text-decoration:none;margin:0 0 12px"; lista.append(mas);
    const g = el("div", "disp-integ");
    for (const i of D.integraciones) {
      const t = el("div", "disp-card"); t.onclick = () => ir("dispositivos", {int: i.id});
      t.append(el("b", "", esc(i.nombre)), el("div", "d", `${i.aparatos} dispositivo${i.aparatos === 1 ? "" : "s"} · ${i.entidades} entidades`));
      g.append(t);
    }
    lista.append(g); return;
  }
  if (pest === "dispositivos") {
    const pinta = () => {
      const q = busca.value.toLowerCase(); lista.textContent = "";
      let tabla = el("div", "disp-sec disp-lista");
      const sirve = D.aparatos.filter(a => (!filtro || a.integracion === filtro) &&
        (!q || (a.nombre + " " + (a.modelo || "") + " " + (a.area || "") + " " + (nomInt[a.integracion] || "")).toLowerCase().includes(q)));
      const nombres = new Set(sirve.map(a => a.nombre));
      const padres = sirve.filter(a => !a.via || !nombres.has(a.via));
      const pintaFila = (a, hijo) => {
        const r = el("div", "disp-item" + (hijo ? " hijo" : ""));
        const idT = String(a.id_origen || a.id || "").startsWith("tuya:") ? "ID " + String(a.id_origen || a.id).slice(5) : "";
        const sub = [a.area, a.modelo, idT, `${a.entidades} entidad${a.entidades === 1 ? "" : "es"}`].filter(Boolean);
        if (!filtro) sub.unshift(nomInt[a.integracion] || a.integracion);
        const t = el("div"); t.append(el("div", "", "<b>" + esc(a.nombre) + "</b>"), el("div", "d", esc(sub.join(" · "))));
        const est = a.nube ? "nube" : a.conectado === false ? "no contesta" : "";
        r.append(el("div", "ico", mdi("devices")), t, el("span", "d", est), el("span", "valor", "›"));
        if (a.conectado === false && !a.nube) r.classList.add("apagada");
        r.onclick = () => ir("dispositivos", {ap: a.id}); tabla.append(r);
      };
      const ponFamilia = (a, dentro) => {
        const antes = tabla; tabla = dentro; pintaFila(a, false);
        for (const h of sirve.filter(x => x.via === a.nombre)) pintaFila(h, true);
        tabla = antes;
      };
      if (q || filtro) {                    // buscando o con filtro: la lista directa
        for (const a of padres) ponFamilia(a, tabla);
      } else {                              // sin buscar: en bloques plegados, para no tener una página sin fin
        const porHab = padres.some(a => a.area_id);     // por habitación solo si ya hay habitaciones de IALABHOME
        const sinDato = a => /^Sin integraci/.test(nomInt[a.integracion] || "");
        const grupo = a => sinDato(a) ? "~2" : porHab ? (a.area || "~1") : (nomInt[a.integracion] || a.integracion || "~1");
        const nombreGrupo = g => g === "~2" ? trH("Aparatos que ya no contestan (último dato guardado)") : g === "~1" ? trH(porHab ? "Sin habitación" : "Otros") : g;
        const grupos = new Map();         // cada aparato en el bloque de su integración (o habitación), también los que cuelgan de otro
        for (const a of sirve) { const g = grupo(a); if (!grupos.has(g)) grupos.set(g, []); grupos.get(g).push(a); }
        const abiertos = pintaDispositivos_abiertos;
        for (const g of [...grupos.keys()].sort((x, y) => (x[0] === "~") - (y[0] === "~") || x.localeCompare(y, "es"))) {
          const d = el("details", "disp-grupo"); d.open = abiertos.has(g);
          d.ontoggle = () => { if (d.open) abiertos.add(g); else abiertos.delete(g); };
          const n = grupos.get(g).length;
          d.append(el("summary", "", `<b>${esc(nombreGrupo(g))}</b> <span class="d">${n}</span>`));
          const dentro = el("div", "disp-grupo-filas"), suyos = grupos.get(g), nomG = new Set(suyos.map(a => a.nombre));
          const antes = tabla; tabla = dentro;
          for (const a of suyos.filter(a => !a.via || !nomG.has(a.via))) {
            pintaFila(a, false);
            for (const h of suyos.filter(x => x.via === a.nombre)) pintaFila(h, true);
          }
          tabla = antes;
          d.append(dentro); tabla.append(d);
        }
      }
      if (!sirve.length) tabla.append(el("p", "d", "Nada con ese nombre."));
      lista.append(tabla);
    };
    busca.oninput = pinta; pinta(); return;
  }
  let ents; try { ents = await (await fetch("/api/entidades")).json(); } catch { return; }
  const pinta = () => {
    const q = busca.value.toLowerCase(); lista.textContent = "";
    const tabla = el("div", "disp-tabla");
    tabla.append(fil(["Entidad", "ID de la entidad", "Dispositivo", "Estado"], true));
    let n = 0;
    for (const e of ents) {
      if (filtro && e.integracion !== (nomInt[filtro] || filtro)) continue;
      if (q && !(e.nombre + " " + e.id + " " + e.aparato).toLowerCase().includes(q)) continue;
      if (++n > 400) break;
      const r = fil([e.nombre, e.id, e.aparato, txtFicha(e)]); r.dataset.ficha = e.id; tabla.append(r);
    }
    lista.append(tabla);
    if (n > 400) lista.append(el("p", "d", "Hay más: escribe en Buscar para encontrarlas."));
  };
  busca.oninput = pinta; pinta();
  function fil(celdas, cabecera) {
    const r = el("div", "disp-fila" + (cabecera ? " cab" : ""));
    for (const c of celdas) r.append(el("span", "", esc(c)));
    return r;
  }
}
const trH = (s) => (window.tr ? window.tr(s) : s);   // traductor de idioma.js, si la página lo tiene
async function leerHabitaciones() {
  try { return (await (await fetch("/api/areas")).json()).areas || []; } catch { return []; }
}
async function postHab(url, datos) {
  const r = await (await fetch(url, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(datos)})).json();
  if (!r.ok) alert(trH(r.error || "No se pudo"));
  return r;
}
// La habitación de un aparato: va por su id fijo, así que renombrar el aparato no lo saca de ella.
async function selectorHabitacion(a, despues) {
  const fila = el("div", "fila disp-habitacion");
  const s = el("select"); s.setAttribute("aria-label", "Habitación");
  const habs = await leerHabitaciones();
  s.append(new Option("— Sin habitación —", ""));
  for (const h of habs) s.append(new Option(h.nombre, h.id));
  s.append(new Option("+ Nueva habitación…", "__nueva"));
  s.value = a.area_id || "";
  s.onchange = async () => {
    let area = s.value;
    if (area === "__nueva") {
      const n = prompt(trH("Nombre de la habitación:"));
      if (!n) { s.value = a.area_id || ""; return; }
      const r = await postHab("/api/areas", {accion: "crear", nombre: n});
      if (!r.ok) { s.value = a.area_id || ""; return; }
      area = r.id;
    }
    const r = await postHab("/api/dispositivo/area", {id: a.id, area});
    if (r.ok) despues();
  };
  fila.append(el("div", "nombre", "Habitación"), s);
  return fila;
}
async function gestionarHabitaciones(caja, volver) {
  caja.textContent = "";
  const atras = el("button", "btn", "← Dispositivos"); atras.onclick = volver;
  caja.append(atras, el("h2", "disp-titulo", "Habitaciones"));
  const sec = el("div", "disp-sec");
  const habs = await leerHabitaciones();
  if (!habs.length) sec.append(el("p", "d", "Todavía no hay habitaciones."));
  for (const h of habs) {
    const f = el("div", "fila");
    const ren = el("button", "btn", "✎"); ren.title = "Cambiar el nombre";
    ren.onclick = async () => {
      const n = prompt(trH("Nombre de la habitación:"), h.nombre);
      if (n && n !== h.nombre && (await postHab("/api/areas", {accion: "renombrar", id: h.id, nombre: n})).ok) gestionarHabitaciones(caja, volver);
    };
    const bor = el("button", "btn", "✕"); bor.title = "Borrar la habitación";
    bor.onclick = async () => {
      if (confirm(trH(`¿Borrar «${h.nombre}»? Sus aparatos no se borran: se quedan sin habitación.`))
          && (await postHab("/api/areas", {accion: "borrar", id: h.id})).ok) gestionarHabitaciones(caja, volver);
    };
    f.append(el("div", "nombre", esc(h.nombre) + `<small class="hora">${h.aparatos} dispositivo${h.aparatos === 1 ? "" : "s"}</small>`), ren, bor);
    sec.append(f);
  }
  const nueva = el("button", "btn", "+ Nueva habitación");
  nueva.onclick = async () => {
    const n = prompt(trH("Nombre de la habitación:"));
    if (n && (await postHab("/api/areas", {accion: "crear", nombre: n})).ok) gestionarHabitaciones(caja, volver);
  };
  caja.append(sec, nueva);
}
async function pintarUnAparato(caja, apId, ir) {
  let a; try { a = await (await fetch(`/api/dispositivo?id=${encodeURIComponent(apId)}`)).json(); } catch { return; }
  if (a.error) { caja.append(el("p", "d", "Ese dispositivo ya no existe.")); return; }
  const volver = el("button", "btn", "← " + esc(a.integracion_nombre)); volver.onclick = () => ir("dispositivos", {int: a.integracion});
  const tit = el("h2", "disp-titulo", esc(a.nombre) + ' <button class="btn" title="Cambiar el nombre del dispositivo">✎</button>');
  tit.querySelector("button").onclick = async () => {
    const n = prompt("Nombre del dispositivo (vacío = el de siempre):", a.nombre);
    if (n === null) return;
    await fetch("/api/dispositivo/nombre", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({id: a.id, nombre: n})});
    ir("dispositivos", {ap: a.id});
  };
  caja.append(volver, tit);
  caja.append(await selectorHabitacion(a, () => ir("dispositivos", {ap: a.id})));
  const rej = el("div", "disp-col");
  // 1. Información del dispositivo
  const c1 = el("div"), info = el("div", "disp-sec");
  info.append(el("h3", "", "Información del dispositivo"));
  info.append(el("div", "d", [a.modelo, a.fabricante ? "por " + a.fabricante : ""].filter(Boolean).map(esc).join("<br>") || "—"));
  const integ = el("div", "fila"); integ.style.cursor = "pointer"; integ.onclick = () => ir("dispositivos", {int: a.integracion});
  integ.append(el("div", "nombre", esc(a.integracion_nombre)), el("span", "valor", "›")); info.append(integ);
  const idTuya = String(a.id_origen || a.id || "").startsWith("tuya:") ? String(a.id_origen || a.id).slice(5) : "";
  for (const [k, v] of [["ID de Tuya", idTuya], ["Conectado vía", a.via], ["Firmware", a.firmware], ["Dirección", a.ip],
    ["Estado", a.nube ? "por la nube" : a.conectado === true ? "conectado" : a.conectado === false ? "no contesta" : ""]])
    if (v) info.append(el("div", "d", `${k}: <b>${esc(v)}</b>`));
  c1.append(info);
  // 2. Controles · Sensores · Configuración · Diagnóstico
  const c2 = el("div");
  const ocultas = a.lineas.filter(e => e.grupo === "oculta");
  for (const [g, t] of GRUPOS_AP) {
    if (g === "oculta") continue;
    const es = a.lineas.filter(e => e.grupo === g);
    if (!es.length) continue;
    const s = el("div", "disp-sec"); s.append(el("h3", "", t));
    for (const e of es) s.append(filaEntidad(e));
    c2.append(s);
  }
  if (ocultas.length) {
    const s = el("div", "disp-sec"); const l = el("a", "", `+${ocultas.length} entidad${ocultas.length === 1 ? "" : "es"} deshabilitada${ocultas.length === 1 ? "" : "s"}`);
    l.href = "javascript:void 0"; l.onclick = () => { l.remove(); for (const e of ocultas) s.append(filaEntidad(e)); };
    s.append(l); c2.append(s);
  }
  // 3. Actividad
  const c3 = el("div"), act = el("div", "disp-sec"); act.append(el("h3", "", "Actividad"));
  if (!a.actividad.length) act.append(el("p", "d", "No se encontró actividad."));
  for (const x of a.actividad) {
    const f = el("div", "fila"); f.dataset.ficha = x.id;
    f.append(el("div", "nombre", esc(x.nombre) + `<small class="hora">${esc(horaDe(x.t))}</small>`), el("span", "valor", esc(TXT_ESTADO[x.valor] || x.valor)));
    act.append(f);
  }
  c3.append(act);
  rej.append(c1, c2, c3); caja.append(rej);

  function filaEntidad(e) {
    const f = el("div", "fila"); f.dataset.ficha = e.id; f.title = e.id;
    f.append(el("div", "ico", icono(e.id)), el("div", "nombre", esc(e.nombre) + `<small style="display:block;opacity:.6">${esc(e.id)}</small>`));
    const nulo = e.estado === null || e.estado === "unavailable" || e.estado === "unknown";
    if (conmutable(e.id) && !nulo) f.append(interruptor(e.id, e.nombre_largo));
    else if (e.opciones.length && !nulo) {
      const sel = el("select"); for (const o of e.opciones) { const op = el("option", "", esc(o)); op.value = o; op.selected = o === e.estado; sel.append(op); }
      sel.onchange = () => mandar(e.id, "select_option", sel.value); f.append(sel);
    } else if (dominio(e.id) === "number" && e.min != null && e.max != null && !nulo) {
      const r = el("input"); r.type = "range"; r.min = e.min; r.max = e.max; r.step = e.paso || 1; r.value = e.estado; r.style.width = "120px";
      const v = el("span", "valor", esc(txtFicha(e)));
      r.oninput = () => { v.textContent = r.value + (e.unidad ? " " + e.unidad : ""); };
      r.onchange = () => mandar(e.id, "set_value", Number(r.value));
      f.append(r, v);
    } else f.append(el("span", "valor", esc(txtFicha(e))));
    return f;
  }
}

// ---------- vistas
const PAGINAS_FIJAS = {"-1": ["autos", "Autos"], "-2": ["solar", "Solar"], "-3": ["que-pasa", "Qué pasa"], "-4": ["neuronas", "Neuronas"], "-5": ["dispositivos", "Dispositivos"]};
function clavePagina(i = vistaActual) { return i < 0 ? (PAGINAS_FIJAS[i] || [""])[0] : "panel:" + (PANEL.views[i]?.path || i); }
function pintarVista() {
  if (typeof temaPagina === "function") temaPagina(clavePagina());     // cada página puede llevar su color (tema.js)
  document.body.classList.toggle("fuera-del-panel", vistaActual < 0);   // la barra de editar el panel no pinta nada en Autos, Solar…
  document.querySelectorAll("nav button").forEach(b => b.setAttribute("aria-selected", Number(b.dataset.vista) === vistaActual ? "true" : "false"));
  if (vistaActual !== -4) pulso.cerrar();
  if (vistaActual === -4) {          // «Las neuronas de la casa» (pulso.js)
    montadas.length = 0;
    document.querySelectorAll("nav button").forEach(b => b.setAttribute("aria-selected", String(b.dataset.vista === "-4")));
    return pulso.abrir(document.getElementById("tablero"));
  }
  if (vistaActual === -5) return pintarDispositivos();
  if (vistaActual === -6) return pintarHabitaciones();
  if (vistaActual === -1) return pintarAutos();
  if (vistaActual === -2) return pintarSolar();
  if (vistaActual === -3) return pintarSabe();
  const v = PANEL.views[vistaActual] || {cards: []};
  const main = document.getElementById("tablero");
  main.innerHTML = ""; montadas.length = 0;
  main.className = v.panel ? "panel" : ""; main.style.height = "";
  const tarjetas = [...(v.cards || [])];   // copia: no tocar la lista del panel al juntar secciones
  for (const s of v.sections || []) tarjetas.push(...(s.cards || []));
  for (const c of tarjetas) {
    const nodo = pintar(c);
    if (nodo.nodeType !== 1) continue;
    if (c.tamano === "grande") nodo.classList.add("grande");
    main.append(nodo);
    montadas.push({el: nodo, cfg: c, ids: idsDe(c)});
  }
  const esCamaras = /^c[aá]maras?$/i.test(String(v.title || v.path || "").trim());
  if (esCamaras) pintarCamaras(main);            // la pestaña Cámaras: todo lo de cámaras aquí
  else if (!tarjetas.length && /^plano$/i.test(String(v.path || v.title || "").trim()) && !document.body.classList.contains("editando")) {
    // la página del plano, todavía sin plano: el botón para hacerlo, aquí mismo
    const t = el("div", "tarjeta no-hay", "Todavía no hay plano. Hazlo con una foto o un dibujo de la planta de tu casa.<br><br>");
    const b = el("button", "primario", "📷 Hacer el plano"); b.onclick = abrirPlanoDesdeAjustes; t.append(b); main.append(t);
  } else if (!tarjetas.length) main.append(el("div", "tarjeta no-hay", "Vista vacía"));
  if (typeof editorDecorar === "function") editorDecorar();   // modo editar (editor.js)
  document.querySelectorAll("nav button").forEach(b => b.setAttribute("aria-selected", Number(b.dataset.vista) === vistaActual ? "true" : "false"));
}

function repintar(id) {
  if (typeof EDITOR !== "undefined" && EDITOR.on) return;   // editando: no se mueve nada bajo el dedo
  for (const m of montadas) {
    if (!m.ids.has(id)) continue;
    if (m.el.contains(document.activeElement) && document.activeElement.type === "range") continue;
    const nuevo = pintar(m.cfg);
    const foco = m.el.contains(document.activeElement) ? [...m.el.querySelectorAll("button")].indexOf(document.activeElement) : -1;
    m.el.replaceWith(nuevo); m.el = nuevo;
    if (foco >= 0) nuevo.querySelectorAll("button")[foco]?.focus();
  }
}

function pintarPestanas() {
  const nav = document.getElementById("vistas"); nav.innerHTML = "";
  PANEL.views.forEach((v, i) => {
    const b = el("button", "", esc(v.title || v.path || `Vista ${i + 1}`));
    b.setAttribute("role", "tab"); b.dataset.vista = i;
    b.onclick = () => { vistaActual = i; location.hash = v.path || i; pintarVista(); };
    nav.append(b);
  });
  const b = el("button", "propia", "Autos");
  b.setAttribute("role", "tab"); b.dataset.vista = -1;
  b.onclick = () => { vistaActual = -1; location.hash = "autos-ialabhome"; pintarVista(); };
  nav.append(b);
  const sb = el("button", "propia", "Solar");
  sb.id = "pestana-solar";
  sb.setAttribute("role", "tab"); sb.dataset.vista = -2;
  sb.onclick = () => { vistaActual = -2; location.hash = "solar-ialabhome"; pintarVista(); };
  nav.append(sb);
  // no todas las casas tienen placas: sin nada de energía puesto, la pestaña Solar no sale
  fetch("/api/solar").then(r => r.json()).then(s => { if (s && s.configurado === false && !s.con_solar) { sb.hidden = true; if (vistaActual === -2) { vistaActual = 0; pintarVista(); } } }).catch(() => {});
  const qb = el("button", "propia", "Qué pasa");
  qb.setAttribute("role", "tab"); qb.dataset.vista = -3;
  qb.onclick = () => { vistaActual = -3; location.hash = "que-pasa"; pintarVista(); };
  nav.append(qb);
  const hb = el("button", "propia", "Habitaciones");
  hb.setAttribute("role", "tab"); hb.dataset.vista = -6; hb.hidden = true;
  hb.onclick = () => { vistaActual = -6; location.hash = "habitaciones"; pintarVista(); };
  nav.append(hb);
  // sin habitaciones con aparatos, la pestaña no sale
  fetch("/api/habitaciones").then(r => r.json()).then(j => { hb.hidden = !(j.habitaciones || []).length; }).catch(() => {});
  const pb = el("button", "propia pulso-tab", "Neuronas");
  pb.setAttribute("role", "tab"); pb.dataset.vista = -4;
  pb.onclick = () => { vistaActual = -4; location.hash = "neuronas"; pintarVista(); };
  nav.append(pb);
  const h = decodeURIComponent(location.hash.slice(1));
  const i = PANEL.views.findIndex((v, k) => (v.path || String(k)) === h);
  if (i >= 0) vistaActual = i;
  if (h === "autos-ialabhome") vistaActual = -1;
  if (h === "solar-ialabhome") vistaActual = -2;
  if (h === "que-pasa") vistaActual = -3;
  if (h.startsWith("dispositivos")) vistaActual = -5;
  if (h === "neuronas" || h === "pulso") vistaActual = -4;
  if (h === "habitaciones") vistaActual = -6;
}

// ---------- Habitaciones: una tarjeta por habitación con sus aparatos (sale de las habitaciones, no del panel)
async function pintarHabitaciones() {
  const main = document.getElementById("tablero");
  main.innerHTML = ""; montadas.length = 0; main.className = ""; main.style.height = "";
  let j; try { j = await (await fetch("/api/habitaciones")).json(); } catch { main.append(el("div", "tarjeta", "Sin conexión con IALABHOME")); return; }
  if (vistaActual !== -6) return;
  if (!(j.habitaciones || []).length) {
    main.append(el("div", "tarjeta no-hay", "Todavía no hay aparatos en ninguna habitación. Ponlos desde Dispositivos."));
    return;
  }
  for (const h of j.habitaciones) {
    const c = {type: "entities", title: h.nombre, entities: h.entidades};
    const nodo = pintar(c);
    if (nodo.nodeType !== 1) continue;
    main.append(nodo);
    montadas.push({el: nodo, cfg: c, ids: idsDe(c), programa: true});   // del programa: «todo.js» no la toma por una tarjeta de la casa
  }
}

// ---------- cámaras: las que hay (con su foto) y buscar las nuevas de la red
async function pintarCamaras(main) {
  main.className = "camaras";          // la pestaña entera para las cámaras: sin columnas del panel
  const caja = el("div", "camaras-ialabhome"); main.append(caja);
  const fotos = el("div", "camaras-fotos"); const barra = el("div", "fila"); const halladas = el("div", "camaras-halladas");
  const busca = el("button", "btn primario", "🔍 Buscar cámaras en la red");
  const amano = el("a", "btn", "＋ Añadir a mano"); amano.href = "/ajustes#camaras";
  barra.append(busca, amano); caja.append(barra, halladas, fotos);
  async function lista() {
    const d = await (await fetch("/api/camaras")).json().catch(() => ({}));
    fotos.innerHTML = "";
    if (!d.activo) { fotos.append(el("div", "tarjeta no-hay", "Las cámaras no están activadas: Ajustes → Cámaras, márcala y guarda.")); busca.disabled = true; return; }
    if (!d.camaras.length) fotos.append(el("div", "tarjeta no-hay", "Todavía no hay cámaras. Pulsa «Buscar cámaras en la red»."));
    for (const c of d.camaras) {
      const t = el("div", "tarjeta camara");
      const cab = el("h2", "", esc(c.nombre)); cab.style.cssText = "display:flex;align-items:center;gap:8px";
      const bo = el("button", "btn", "🗑 Borrar");
      bo.onclick = async () => {
        if (!confirm(`¿Borrar la cámara «${c.nombre}»?`)) return;
        const j = await postJ("/api/camaras/borrar", { id: c.id }).catch(e => ({ ok: false, error: e.message }));
        if (j.ok === false) { alert(j.error || "No se ha podido borrar"); return; }
        lista();
      };
      // tamaño de cada cámara, ajustable con la barra (25-100 % del ancho): se guarda en el panel de la casa
      const vista = PANEL.views[vistaActual] || {};
      let pc = Number((vista.tamanos_camaras || {})[c.id]) || 0;
      const aplicar = () => { t.style.flex = pc ? `0 0 calc(${pc}% - 14px)` : ""; };
      aplicar();
      // tamaño: cuatro botones (solo se ven con EDITAR); se guarda en el panel de la casa
      const barra = el("span", "cam-tam"); barra.title = "Tamaño de la cámara";
      for (const v of [25, 50, 70, 100]) {
        const b = el("button", "btn" + ((pc || 50) === v ? " primario" : ""), v + " %");
        b.onclick = async () => {
          pc = v; aplicar();
          for (const x of barra.children) x.classList.toggle("primario", x === b);
          vista.tamanos_camaras = Object.assign({}, vista.tamanos_camaras || {}, {[c.id]: pc});
          const j = await (await fetch("/api/panel/guardar", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({panel: PANEL})})).json().catch(e => ({ok: false, error: e.message}));
          if (j.ok === false) alert(j.error || "No se ha podido guardar");
        };
        barra.append(b);
      }
      cab.append(barra, bo); t.append(cab);
      const img = el("img"); img.alt = "Cámara " + esc(c.nombre); t.append(img);
      img.style.cursor = "zoom-in"; img.title = "Abrir la cámara en una ventana nueva";
      img.onclick = () => window.open(`/camara.html?id=${encodeURIComponent(c.id)}&nombre=${encodeURIComponent(c.nombre || c.id)}`, "_blank");
      const poner = () => img.src = `/api/camara?id=${encodeURIComponent(c.id)}&t=${Date.now()}`;
      poner(); const iv = setInterval(() => document.body.contains(img) ? poner() : clearInterval(iv), 10000);
      fotos.append(t);
    }
  }
  busca.onclick = async () => {
    busca.disabled = true; halladas.innerHTML = ""; halladas.append(el("p", "no-hay", "Buscando cámaras y grabadores en la red… unos 10 segundos"));
    const j = await postJ("/api/camaras/buscar", {}).catch(e => ({ ok: false, error: e.message }));
    busca.disabled = false; halladas.innerHTML = "";
    if (!j.ok) { halladas.append(el("p", "msg mal", esc(j.error || "No se ha podido buscar"))); return; }
    if (!j.camaras.length) { halladas.append(el("p", "no-hay", j.ya ? "No hay cámaras nuevas: las que contestan ya están añadidas." :
      "No ha contestado ninguna cámara. Mira en su app que tenga ONVIF activado, o añádela a mano.")); return; }
    for (const c of j.camaras) halladas.append(fichaCamara(c));
  };
  function fichaCamara(c) {
    const b = el("div", "tarjeta");
    const quien = [c.marca, c.modelo].filter(Boolean).join(" ") || c.nombre || "Cámara";
    const extras = [c.ptz ? "se mueve" : "", c.dia_noche ? "día/noche" : ""].filter(Boolean).join(" · ");
    b.append(el("h2", "", `${esc(c.ip)} · ${esc(quien)}${extras ? ` <small>${esc(extras)}</small>` : ""}`));
    const f = el("div", "fila");
    const nom = el("input", "nombre-aparato"); nom.placeholder = "Nombre (p. ej. Patio)";
    const usu = el("input", "nombre-aparato"); usu.placeholder = "usuario de la cámara";
    const cla = el("input", "nombre-aparato"); cla.type = "password"; cla.placeholder = "clave";
    if (!c.pide_clave) { usu.hidden = true; cla.hidden = true; }
    const pr = el("button", "btn", "Probar"); const ad = el("button", "btn primario", "Añadir"); const m = el("span", "msg");
    if (c.pide_clave) m.textContent = "Pide el usuario y la clave de la cámara";
    const img = el("img"); img.style.cssText = "width:100%;border-radius:12px;display:none;margin-top:8px";
    const pedir = async (guardar) => {
      if (guardar && !nom.value.trim()) { m.textContent = "Ponle un nombre"; return; }
      pr.disabled = ad.disabled = true; m.textContent = "Preguntando a la cámara…";
      const j = await postJ("/api/camaras/onvif", { onvif: c.onvif, usuario: usu.value.trim(), clave: cla.value, nombre: nom.value.trim(), guardar })
        .catch(e => ({ ok: false, error: e.message }));
      pr.disabled = ad.disabled = false;
      if (!j.ok) { m.textContent = j.error || "No contesta"; if (/clave|permiso/.test(j.error || "")) { usu.hidden = false; cla.hidden = false; } return; }
      img.src = j.foto; img.style.display = "block";
      if (guardar) { b.remove(); lista(); } else m.textContent = "¡Contesta! Ponle nombre y pulsa Añadir.";
    };
    pr.onclick = () => pedir(false); ad.onclick = () => pedir(true);
    f.append(nom, usu, cla, pr, ad, m); b.append(f, img);
    return b;
  }
  lista();
}

// ---------- solar: lo producido cada día frente a lo esperado
const SOL_PROD = "#0ea5e9", SOL_ESP = "#d97706";   // validados contra el fondo de las tarjetas (modo oscuro)
const fmt = (x, d = 1) => x == null ? "—" : Number(x).toLocaleString(IDIOMA_LOCALE, {maximumFractionDigits: d, minimumFractionDigits: d});

let solarParte = "datos", relojSolar = null;

function barraSolar(main) {
  const b = el("div", "solar-partes");
  for (const [k, t] of [["datos", "Datos"], ["autos", "Autos de solar"], ["ajustar", "Ajustar placas, inversores y consumo"]]) {
    const x = el("button", solarParte === k ? "activo" : "", t);
    x.onclick = () => { solarParte = k; pintarSolar(); };
    b.append(x);
  }
  main.append(b);
}

// Cambiar una tarjeta de Solar: su título, qué aparatos lleva y en qué orden, o quitarla
function editarTarjetaSolar(tarjetas, i, guardar) {
  const lista = JSON.parse(JSON.stringify(tarjetas)), cfg = lista[i];
  cfg.entities = (cfg.entities || []).map(x => typeof x === "string" ? {entity: x} : x);
  const d = el("dialog", "ed-bruto"); d.setAttribute("aria-label", "Cambiar tarjeta");
  const pintarForm = () => {
    d.innerHTML = `<h3>${cfg.title || cfg.entities.length ? "Cambiar tarjeta" : "Tarjeta nueva"}</h3>`;
    const ct = el("label", "campo-conf", "<small>Título</small>"); const it = el("input"); it.value = cfg.title || "";
    it.oninput = () => { cfg.title = it.value; }; ct.append(it); d.append(ct);
    d.append(el("p", "", "<small>Aparatos (en este orden)</small>"));
    cfg.entities.forEach((x, k) => {
      const f = el("div", "fila");
      const n = el("input"); n.value = x.name || ""; n.placeholder = nombreDe(x.entity); n.title = x.entity; n.style.flex = "1";
      n.oninput = () => { if (n.value.trim()) x.name = n.value; else delete x.name; };
      f.append(el("div", "ico", icono(x.entity)), n);
      for (const [txt, tit, fn] of [["▲", "Subir", () => { if (k > 0) [cfg.entities[k - 1], cfg.entities[k]] = [cfg.entities[k], cfg.entities[k - 1]]; }],
                                    ["▼", "Bajar", () => { if (k < cfg.entities.length - 1) [cfg.entities[k + 1], cfg.entities[k]] = [cfg.entities[k], cfg.entities[k + 1]]; }],
                                    ["✕", "Quitar", () => cfg.entities.splice(k, 1)]]) {
        const b = el("button", "btn mini", txt); b.title = tit; b.type = "button"; b.setAttribute("aria-label", tit + " " + nombreDe(x.entity));
        b.onclick = () => { fn(); pintarForm(); }; f.append(b);
      }
      const ref = el("div", "ed-ref"); ref.append(f);       // qué aparato es, y cambiarlo por otro
      ref.append(selectorAparato(x.entity || "", null, id => { x.entity = id; pintarForm(); }, "Cambiar por otro aparato: escribe su nombre"));
      d.append(ref);
    });
    d.append(el("p", "", "<small>Añadir un aparato</small>"));
    d.append(selectorAparato("", null, id => { cfg.entities.push({entity: id}); pintarForm(); }, "Escribe aquí su nombre y elígelo de la lista"));
    const pie = el("div", "ed-bruto-pie");
    const quitar = el("button", "btn", "Quitar tarjeta"); quitar.onclick = () => { if (confirm("¿Quitar esta tarjeta de Solar?")) { lista.splice(i, 1); d.close(); d.remove(); guardar(lista); } };
    const no = el("button", "btn", "Cancelar"); no.onclick = () => { d.close(); d.remove(); };
    const si = el("button", "btn primario", "Guardar"); si.onclick = () => { d.close(); d.remove(); guardar(lista); };
    pie.append(quitar, no, si); d.append(pie);
  };
  pintarForm(); document.body.append(d); d.showModal();
}

// Las autos que miran o mandan algo del sol (placas, inversor, batería, radiación), juntas en Solar
async function pintarAutosSolar(main) {
  const t = el("div", "tarjeta");
  t.innerHTML = "<h2>Autos de solar</h2>";
  main.append(t);
  let lista, modos, tarjetas;
  try { const j = await (await fetch("/api/solar/autos")).json(); lista = j.autos || []; modos = j.modos || []; tarjetas = j.tarjetas || []; }
  catch (_) { t.append(el("p", "", "Sin conexión con IALABHOME")); return; }
  // las tarjetas de Solar: normales, como las del panel, y cada una con su lápiz (título, aparatos, quitar)
  const guardarTarjetas = async lista2 => {
    try { const r = await postJ("/api/solar/tarjetas", {tarjetas: lista2}); if (!r.ok) aviso(r.error || "No se pudo guardar"); }
    catch (_) { aviso("Sin conexión con IALABHOME"); }
    pintarSolar();
  };
  tarjetas.forEach((cfg, i) => {
    const c = el("div", "tarjeta");
    c.innerHTML = `<h2>${esc(cfg.title || "")}</h2>`;
    const lap = el("button", "btn ico-btn", mdi("pencil")); lap.title = "Cambiar esta tarjeta"; lap.setAttribute("aria-label", "Cambiar la tarjeta " + (cfg.title || i + 1));
    lap.style.cssText = "float:right;margin:-4px -4px 4px 8px";
    lap.onclick = () => editarTarjetaSolar(tarjetas, i, guardarTarjetas);
    c.prepend(lap);
    for (const x of (cfg.entities || []).map(x => typeof x === "string" ? {entity: x} : x)) {
      const m = modos.find(m => m.id === x.entity), e = est(x.entity);
      const nombre = x.name || (m ? m.nombre : nombreDe(x.entity));
      if (m) {                                          // el modo del inversor: desplegable con su nombre en claro
        const campo = el("label", "campo-conf", `<small>${esc(nombre)}</small>`);
        const s = el("select");
        if (!m.opciones.some(o => o.valor === m.estado)) s.append(new Option("Sin dato", ""));
        for (const o of m.opciones) s.append(new Option(o.texto === o.valor ? o.valor : `${o.valor} · ${o.texto}`, o.valor));
        s.value = m.opciones.some(o => o.valor === m.estado) ? m.estado : "";
        s.onchange = async () => {
          if (!s.value) return;
          s.disabled = true;
          await mandar(m.id, "select_option", s.value);
          setTimeout(() => { if (vistaActual === -2 && solarParte === "autos") pintarSolar(); }, 1500);
        };
        campo.append(s); c.append(campo);
        c.append(el("p", "", `<small>${m.confirmado ? "Es lo que tiene puesto el inversor ahora" : "Orden enviada: falta que el inversor lo confirme"}</small>`));
      } else if (e && dominio(x.entity) === "sensor") {  // un valor: su nombre y lo que marca
        const u = (e.attrs || {}).unit_of_measurement;
        c.append(el("p", "", `<small>${esc(nombre)}</small><br><b>${esc(TXT_ESTADO[e.estado] || e.estado)}${u ? " " + esc(u) : ""}</b>`));
      } else {                                          // cualquier otro aparato: su fila de siempre
        const sub = pintar({type: "entities", entities: [x]});
        if (sub.nodeType === 1) c.append(...sub.querySelectorAll(".fila"));
      }
    }
    t.before(c);
  });
  const mas = el("button", "btn", "+ Tarjeta"); mas.title = "Poner otra tarjeta en Solar";
  mas.onclick = () => { const l = [...tarjetas, {type: "entities", title: "Nueva tarjeta", entities: []}]; editarTarjetaSolar(l, l.length - 1, guardarTarjetas); };
  t.before(mas);
  if (!lista.length) {
    t.append(el("p", "", "<small>Ninguna auto usa todavía las placas, el inversor, la batería o la radiación. Las que hagas en «Autos» con esos aparatos salen aquí solas.</small>"));
    return;
  }
  for (const a of lista) {
    const f = el("div", "fila auto");
    f.append(el("div", "ico" + (a.activa ? " on" : ""), a.entiende ? mdi(a.activa ? "robot" : "robot-off-outline") : mdi("alert")));
    f.append(el("div", "nombre" + (a.faltas.length ? " falta" : ""),
      `${esc(a.nombre)}<small>${esc(a.resumen)}</small><small>Usa: ${esc(a.usa.join(", "))}</small>`));
    const g = el("div", "grupo");
    if (a.entiende) {
      const b = el("button", "btn ico-btn", mdi(a.activa ? "power" : "power-off"));
      b.title = a.activa ? "Apagar la auto" : "Encender la auto"; b.setAttribute("aria-label", b.title + ": " + a.nombre);
      b.onclick = async () => {
        b.disabled = true;
        try {
          const j = await (await fetch("/api/autos/activar", {method: "POST", headers: {"Content-Type": "application/json"},
            body: JSON.stringify({id: a.id, activa: !a.activa})})).json();
          if (!j.ok) aviso(j.error || "No se pudo");
        } catch (_) { aviso("Sin conexión con IALABHOME"); }
        pintarSolar();
      };
      g.append(b);
    }
    // se abre igual que en «Autos»: con el lápiz o pulsando encima
    const abrir = async () => {
      try { const rr = await (await fetch(`/api/autos/texto?id=${encodeURIComponent(a.id)}`)).json(); editarAuto(a.id, rr.texto || ""); }
      catch (_) { aviso("Sin conexión con IALABHOME"); }
    };
    const e = el("button", "btn ico-btn", mdi("pencil")); e.title = "Editar"; e.setAttribute("aria-label", "Editar " + a.nombre);
    e.onclick = abrir; g.append(e);
    const nom = f.querySelector(".nombre");
    nom.style.cursor = "pointer"; nom.tabIndex = 0; nom.setAttribute("role", "button"); nom.title = "Abrir para cambiarla";
    nom.onkeydown = ev => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); abrir(); } };
    // toda la fila abre la auto; sus botones (encender, lápiz) siguen haciendo lo suyo
    f.style.cursor = "pointer";
    f.onclick = ev => { if (!ev.target.closest("button, input, select, a")) abrir(); };
    f.append(g); t.append(f);
  }
}

function tarjetaSemaforo(x) {
  if (!x || !x.color) return null;
  const sem = el("div", "tarjeta semaforo " + x.color);
  const cuanto = x.sobra_w > 0
    ? "Sobran unos " + Math.round(x.sobra_w) + " W (lo que podrían dar las placas con la radiación de ahora, menos lo que gasta la casa)"
    : x.sobra_w < 0 ? "Faltan unos " + Math.round(-x.sobra_w) + " W: salen de la red" + (x.modo === "solar_red_bateria" ? "" : " o de la batería") : "No sobra sol";
  sem.innerHTML = `<h2>${x.aires_mas != null ? "¿Enciendo un aire?" : "¿Pongo la lavadora?"}</h2><p><span class="luz" aria-hidden="true"></span><b>${esc(x.texto)}</b></p>
    <small>${cuanto}. Está también como sensor «Sol que sobra» para las autos, p. ej. «si sobran más de 1000 W durante 5 minutos, enciende el aire del salón».</small>`;
  return sem;
}

// El sol de mañana: lo que pueden dar las placas, hora a hora
function tarjetaManana(m) {
  const t = el("div", "tarjeta manana");
  t.innerHTML = `<h2>${m && (m.es_hoy || m.dia === m.hoy) ? "El sol de hoy" : "El sol de mañana"}</h2>`;
  if (!m.ok) { t.append(el("p", "", `<small>${esc(m.error || "Aún no hay previsión.")}</small>`)); return t; }
  t.append(el("p", "", esc(m.texto)));
  const horas = Object.entries(m.horas_w || {}).filter(([, w]) => w > 0);
  if (horas.length) {
    const pico = Math.max(...horas.map(([, w]) => w)), b = el("div", "barras-manana");
    b.setAttribute("role", "img");
    b.setAttribute("aria-label", "Producción prevista por horas: " + horas.map(([h, w]) => `${h} h ${w} W`).join(", "));
    for (const [h, w] of horas) {
      const c = el("div", "col"); c.title = `${h}:00 · unos ${w} W`;
      const barra = el("div", "barra" + (m.mejores && h >= m.mejores[0] && h < m.mejores[1] ? " buena" : ""));
      barra.style.height = Math.max(3, Math.round(w / pico * 100)) + "%";
      c.append(barra, el("small", "", h)); b.append(c);
    }
    t.append(b);
  }
  t.append(el("p", "", `<small>Previsión de Open-Meteo${m.dias_correccion >= 3 ? `, afinada con ${m.dias_correccion} días medidos en tu casa` : ""}${m.rendimiento ? ` y con el rendimiento real de tus placas (${Math.round(m.rendimiento * 100)} %)` : ""}. Es lo que pueden dar: con la batería llena y poco consumo, el inversor dará menos.${m.actualizada ? ` Actualizada a las ${esc(m.actualizada)}.` : ""}</small>`));
  return t;
}

// Modo apagón: cuánto aguanta la batería si se va la luz
function tarjetaApagon(a) {
  const t = el("div", "tarjeta");
  t.innerHTML = a.apagon ? `<h2>⚡ Apagón</h2>` : `<h2>Si se va la luz</h2>`;
  const v = a.tension != null ? `${Math.round(a.tension)} V` : "sin dato";
  t.append(el("p", a.apagon ? "falta" : "", a.apagon
    ? `<b>Se ha ido la luz de la calle</b>${a.desde ? ` desde las ${new Date(a.desde * 1000).toLocaleTimeString(IDIOMA_LOCALE, {hour: "2-digit", minute: "2-digit"})}` : ""}. La casa va con la batería.`
    : `Red: <b>${v}</b> (apagón por debajo de ${Math.round(a.voltios_min)} V).`));
  t.append(el("p", "", esc(a.texto)));
  if (a.apagados && a.apagados.length) t.append(el("p", "", `<small>Apagado por el apagón: ${a.apagados.map(e => esc(E[e]?.nombre || e)).join(", ")}. Se encenderá al volver la luz.</small>`));
  t.append(el("p", "", `<small>${a.apagar ? `En un apagón apaga: ${a.prescindibles.map(e => esc(E[e]?.nombre || e)).join(", ") || "nada (no hay nada marcado)"}.` : "En un apagón solo avisa; si quieres que apague lo prescindible, ponlo en Ajustes → Modo apagón."}</small>`));
  return t;
}

async function pintarSolar() {
  const main = document.getElementById("tablero");
  main.innerHTML = ""; montadas.length = 0; main.className = ""; main.style.height = "";
  if (relojSolar) { clearInterval(relojSolar); relojSolar = null; }
  barraSolar(main);
  if (solarParte === "ajustar") {
    const f = el("iframe", "solar-ajustar"); f.src = "/ajustes?solo=energia"; f.title = "Ajustar placas, inversores y consumo";
    main.className = "autos"; main.append(f); ajustarAlto(main); return;
  }
  if (solarParte === "autos") return pintarAutosSolar(main);
  let s;
  try { s = await (await fetch("/api/solar")).json(); } catch (e) { main.append(el("div", "tarjeta", "Sin conexión")); return; }
  if (!s.configurado) {
    const t = el("div", "tarjeta");
    t.innerHTML = `<h2>Solar</h2><p>Pon tus placas en «Ajustar» (aquí arriba) y desde ese momento IALABHOME cuenta lo que producen cada día. ` +
      `Si IALABHOME ya lee tu inversor o tu medidor, «Rellenar solo» lo hace por ti.</p>`;
    main.append(t); return;
  }
  if (window.panelEnergia) main.append(panelEnergia());
  let fl = flujoSolar(s.ahora || {});
  if (fl) {
    main.append(fl);
    relojSolar = setInterval(async () => {
      if (vistaActual !== -2 || solarParte !== "datos" || !document.body.contains(fl)) { clearInterval(relojSolar); relojSolar = null; return; }
      try {
        const n = await (await fetch("/api/solar")).json(); const nuevo = flujoSolar(n.ahora || {}); if (nuevo) { fl.replaceWith(nuevo); fl = nuevo; }
        // el consejo y el sol también: si no, se quedan con el dato de cuando se abrió la pestaña
        const viejoSem = main.querySelector(".semaforo"), nuevoSem = tarjetaSemaforo(n.semaforo);
        if (viejoSem && nuevoSem) viejoSem.replaceWith(nuevoSem);
        const viejoSol = main.querySelector(".solar-sol");
        if (viejoSol && n.sol) viejoSol.replaceWith(tarjetaSol(n.sol));
      } catch (_) {}
    }, 10000);
  }
  // cifras sueltas: lo que se lee de un vistazo
  const cif = el("div", "tarjeta solar-cifras");
  const auto = s.mes.autoconsumo == null ? "—" : Math.round(s.mes.autoconsumo * 100) + " %";
  cif.innerHTML = `<h2>Solar</h2><div class="cifras">
    <div data-origen="placas" tabindex="0"><span>Ahora</span><b>${s.ahora_w == null ? "—" : fmt(s.ahora_w / 1000, 2) + " kW"}</b></div>
    <div data-origen="kwh" tabindex="0"><span>Hoy</span><b>${fmt(s.hoy.prod_kwh)} kWh</b></div>
    <div data-origen="kwh" tabindex="0"><span>Este mes</span><b>${fmt(s.mes.prod_kwh)} kWh</b></div>
    <div data-origen="kwh" tabindex="0"><span>Este año</span><b>${fmt(s.anio.prod_kwh, 0)} kWh</b></div>
    <div data-origen="autoconsumo" tabindex="0"><span>Autoconsumo (mes)</span><b>${auto}</b></div>
    ${s.mes.ahorro != null ? `<div data-origen="ahorro" tabindex="0"><span>Ahorro (mes)</span><b>${fmt(s.mes.ahorro, 2)} ${MONEDA}</b></div>` : ""}
  </div><small>Contando desde ${s.desde || "hoy"} · ${fmt(s.kwp, 2)} kWp</small>`;
  const sem = tarjetaSemaforo(s.semaforo);
  if (sem) main.append(sem);
  if (s.sol) main.append(tarjetaSol(s.sol));
  if (s.manana) main.append(tarjetaManana(s.manana));
  fetch("/api/apagon").then(r => r.json()).then(a => { if (a.activo) cif.before(tarjetaApagon(a)); }).catch(() => {});
  main.append(cif);
  main.append(graficaSolar(s));
  // rendimiento: solo se puede juzgar con sensor de radiación
  const r = el("div", "tarjeta");
  if (!s.con_radiacion) {
    r.innerHTML = `<h2>¿Rinden bien?</h2><p>Para saberlo hace falta un sensor de radiación (por ejemplo, el de una estación meteorológica). Ponlo en Solar → Ajustar. Mientras tanto, lo «esperado» es el máximo con cielo despejado: solo orienta.</p>`;
  } else if (!s.rendimiento_ultimos.length) {
    r.innerHTML = `<h2>¿Rinden bien?</h2><p>Aún no hay días con sol suficiente para juzgar. En cuanto los haya, aquí sale qué parte de lo esperado han dado.</p>`;
  } else {
    // la misma regla que el aviso: los últimos días con sol, uno a uno (una media taparía los malos)
    const ult = s.rendimiento_ultimos.slice(-(s.dias_para_avisar || 3));
    const bien = !ult.every(x => x.rendimiento < (s.umbral || 0.7)) || ult.length < (s.dias_para_avisar || 3);
    const lista = ult.map(x => `${x.dia.slice(8)}/${x.dia.slice(5, 7)}: <b>${Math.round(x.rendimiento * 100)} %</b>`).join(" · ");
    r.innerHTML = `<h2>¿Rinden bien?</h2><p class="${bien ? "ok" : "mal"}">${bien ? "✅ Normal." : "⚠️ Rinden poco: puede ser suciedad, una sombra nueva o una avería."}</p>
      <p>Lo que han dado los últimos días con sol, frente a lo esperado con la luz que hubo:<br>${lista}</p>`;
  }
  main.append(r);
  main.append(tarjetaComparar(s.comparar || {}));
  // tres columnas que llegan juntas abajo: sin huecos negros
  const tarj = [...main.children].filter(x => x.classList.contains("tarjeta"));
  const c1 = el("div", "solar-col"), c2 = el("div", "solar-col"), c3 = el("div", "solar-col");
  for (const t of tarj) {
    if (t === fl || t.classList.contains("semaforo")) c1.append(t);
    else if (t.classList.contains("solar-sol") || t.classList.contains("manana")) c2.append(t);
    else c3.append(t);
  }
  const rej = el("div", "solar-columnas");
  rej.append(c1, c2, c3);
  main.append(rej);
  main.classList.add("solar-datos");
}

// el sol de ahora, con la regla de su panel SolarLab (radiación) y el riesgo de descarga (voltios)
function tarjetaSol(x) {
  const t = el("div", "tarjeta solar-sol");
  const est = {bueno: ["🟢", "Bueno"], variable: ["🟡", "Variable"], malo: ["🔴", "Malo"]}[x.estado] || ["", x.estado];
  const rie = {bajo: ["✅", "Bajo"], medio: ["⚠️", "Medio"], alto: ["🔥", "Alto"]}[x.riesgo] || null;
  t.innerHTML = `<h2>Sol ahora</h2><div class="cifras">
    <div><span>Radiación</span><b>${Math.round(x.radiacion)} W/m²</b></div>
    <div><span>Sol</span><b>${est[0]} ${est[1]}</b></div>
    <div><span>Máximo hoy</span><b>${x.max_hoy == null ? "—" : Math.round(x.max_hoy) + " W/m²"}</b></div>
    ${rie ? `<div><span>Riesgo de descarga</span><b>${rie[0]} ${rie[1]}</b></div><div><span>Batería</span><b>${fmt(x.voltios, 1)} V</b></div>` : ""}
  </div><small>Sol bueno: más de ${Math.round(x.umbral)} W/m² cinco minutos seguidos y placas por encima de ${Math.round(x.umbral)} W.</small>`;
  return t;
}

// ¿más batería o más paneles? Cifras, no gráfica: son cinco números que se leen de un vistazo
function tarjetaComparar(c) {
  const t = el("div", "tarjeta solar-comparar");
  let h = `<h2>¿Más batería o más paneles?</h2>`;
  if (c.sin_red) h += `<p>Para calcularlo hace falta el sensor de la red (lo que compras y vendes). Ponlo en Solar → Ajustar.</p>`;
  else if (!c.listo) h += `<p>${c.por_que ? "Para calcularlo " + esc(c.por_que) + "." : `Necesito ${c.faltan} día${c.faltan === 1 ? "" : "s"} más medidos hora a hora (llevo ${c.dias}). Lo calculo con lo que pasa de verdad en tu casa.`}</p>`;
  else {
    const fila = (que, x) => `<tr><td>${que}</td><td><b>${fmt(x.kwh_anio, 0)} kWh</b></td><td>${x.euros_anio == null ? "—" : "<b>" + fmt(x.euros_anio, 0) + " " + MONEDA + "</b>"}</td>` +
      `<td>${fmt(x.coste, 0)} ${MONEDA}</td><td>${x.anios == null ? (c.con_precio ? "no se paga" : "—") : "<b>" + fmt(x.anios, 1) + " años</b>"}</td></tr>`;
    h += `<p>Lo que dejarías de comprar en un año, calculado con tus ${c.dias} días medidos hora a hora:</p>
      <table class="solar-tabla"><tr><th>Si añades…</th><th>Compras de menos</th><th>Ahorro/año</th><th>Cuesta</th><th>Se paga en</th></tr>
      ${c.baterias.map(b => fila(`${fmt(b.kwh, b.kwh % 1 ? 1 : 0)} kWh de batería`, b)).join("")}
      ${c.paneles.map(p => fila(`${p.kwp} kWp de paneles`, p)).join("")}</table>
      <small>Estimación con tus datos reales${c.dias < 60 ? "; con pocos días puede cambiar con la estación" : ""}. Batería de litio (80 % útil, 95 % de rendimiento).
      ${c.con_precio ? (c.con_precio_venta ? "Incluye lo que dejarías de vender o venderías de más." : "Sin precio de venta: no cuenta lo que te pagan por vender.") : "Pon el precio de la luz en Ajustes para verlo en euros."}
      Lo que cuestan: ${c.precios_propios ? "tus precios de Ajustes" : "precios orientativos de SolarLab (280 ${MONEDA}/kWh la batería, 720 ${MONEDA}/kWp los paneles); pon los tuyos en Ajustes"}. Sin instalación ni inversor.</small>`;
  }
  t.innerHTML = h;
  return t;
}

// ---------- de dónde sale cada cifra de Solar (tocar una cifra)
const ORIGEN_TITULO = {placas: "Placas", casa: "Casa", red: "Red", bateria: "Batería", bateria_pct: "Carga de la batería",
  kwh: "kWh producidos", autoconsumo: "Autoconsumo", ahorro: "Ahorro"};
async function verOrigenSolar(clave) {
  let o = {};
  try { o = await (await fetch("/api/solar/origen")).json(); } catch (_) {}
  const x = o[clave] || {};
  const filas = [];
  if (x.sensor) filas.push(["Sensor", `${esc(x.nombre || x.sensor)}<br><small>${esc(x.sensor)}${x.fuente ? " · " + esc(x.fuente) : ""}</small>`]);
  else filas.push(["Sensor", "Sin sensor puesto (Ajustes → Solar)"]);
  if (x.crudo != null) filas.push(["Valor del sensor", `${esc(String(x.crudo))} ${esc(x.unidad || "")}`]);
  if (x.hace_s != null) filas.push(["Actualizado", x.hace_s < 90 ? `hace ${x.hace_s} s` : `hace ${Math.round(x.hace_s / 60)} min`]);
  if (x.viejo) filas.push(["Ojo", "Es un valor viejo (de antes de reiniciar): no cuenta hasta que llegue uno nuevo."]);
  filas.push(["Tipo", x.tipo === "calculada" ? "Calculada" : "Medida (tal cual la da el sensor)"]);
  if (x.como) filas.push(["Cómo se calcula", esc(x.como)]);
  if (x.signo) filas.push(["Signo", esc(x.signo)]);
  const d = el("dialog", "detalle-aparato origen-solar");
  d.innerHTML = `<div class="detalle-cab"><span class="detalle-icono">${mdi("information-outline")}</span><h2>${esc(ORIGEN_TITULO[clave] || clave)}: de dónde sale</h2>`
    + `<button class="btn detalle-cerrar" type="button">Cerrar</button></div><div class="detalle-cuerpo"><dl class="detalle-datos origen-datos">`
    + filas.map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join("") + "</dl></div>";
  d.querySelector(".detalle-cerrar").onclick = () => d.close();
  d.onclick = ev => { if (ev.target === d) d.close(); };
  d.onclose = () => d.remove();
  document.body.append(d); d.showModal();
}
document.addEventListener("click", ev => {
  const o = ev.target.closest?.("[data-origen]");
  if (o) verOrigenSolar(o.dataset.origen);
});
document.addEventListener("keydown", ev => {
  if ((ev.key === "Enter" || ev.key === " ") && ev.target.dataset?.origen) { ev.preventDefault(); verOrigenSolar(ev.target.dataset.origen); }
});

// ---------- flujo de energía en directo: placas, casa, red y batería (dibujo propio, en SVG)
const FL = { placas: "#fbbf24", casa: "#34d399", red: "#60a5fa", bat: "#c084fc" };
function kw(w) { return w == null ? "—" : Math.abs(w) >= 1000 ? fmt(Math.abs(w) / 1000, 2) + " kW" : Math.round(Math.abs(w)) + " W"; }

function repartoSolar(a) {
  const P = Math.max(a.placas_w || 0, 0), r = a.red_w, b = a.bateria_w;
  let C = a.casa_w;
  if (C == null && r != null) C = Math.max(P + r - (b || 0), 0);     // lo que falta lo pone la cuenta
  const carga = Math.max(b || 0, 0), descarga = Math.max(-(b || 0), 0);
  const compra = Math.max(r || 0, 0), vende = Math.max(-(r || 0), 0);
  const pc = Math.min(P, C || 0); let resto = P - pc;
  const pb = Math.min(resto, carga); resto -= pb;
  const pr = Math.min(resto, vende);
  const rb = Math.max(carga - pb, 0);
  const rc = Math.max(compra - rb, 0);
  const bc = descarga;
  return { C, flujos: { pc, pb, pr, rc, bc, rb } };
}

function flujoSolar(a) {
  if (a.placas_w == null && a.red_w == null && a.bateria_w == null && a.bateria_pct == null) return null;
  const { C, flujos } = repartoSolar(a);
  const hayBat = a.bateria_w != null || a.bateria_pct != null, hayRed = a.red_w != null;
  const N = { placas: [180, 50], red: [56, 166], casa: [304, 166], bat: [180, 276] };
  const R = 38;
  const caminos = {
    pc: ["placas", "casa", FL.placas], pb: ["placas", "bat", FL.placas], pr: ["placas", "red", FL.placas],
    rc: ["red", "casa", FL.red], bc: ["bat", "casa", FL.bat], rb: ["red", "bat", FL.red],
  };
  const quieto = matchMedia("(prefers-reduced-motion: reduce)").matches;
  let svg = `<svg viewBox="0 0 360 352" role="img" aria-label="Flujo de energía ahora">`;
  for (const [k, [de, a2, color]] of Object.entries(caminos)) {
    if ((de === "bat" || a2 === "bat") && !hayBat) continue;
    if ((de === "red" || a2 === "red") && !hayRed) continue;
    const [x1, y1] = N[de], [x2, y2] = N[a2];
    const cx = (x1 + x2) / 2 + (y1 === y2 ? 0 : (x1 + x2) / 2 - 180) * -0.35, cy = (y1 + y2) / 2 + (x1 === x2 ? 0 : (y1 + y2) / 2 - 170) * -0.35;
    const d = `M${x1} ${y1} Q${cx.toFixed(0)} ${cy.toFixed(0)} ${x2} ${y2}`;
    const w = flujos[k] || 0, vivo = w > 10;
    svg += `<path id="fl-${k}" d="${d}" fill="none" stroke="${vivo ? color : "var(--borde)"}" stroke-width="${vivo ? 2.5 : 1.5}" opacity="${vivo ? .75 : .6}"/>`;
    if (vivo) {
      const dur = Math.max(0.7, Math.min(6, 7 - Math.log10(w) * 1.5)).toFixed(2);
      for (let i = 0; i < 3; i++) {
        const ini = (i * dur / 3).toFixed(2);
        svg += quieto ? "" : `<circle r="4" fill="${color}" visibility="hidden"><set attributeName="visibility" to="visible" begin="${ini}s"/>` +
          `<animateMotion dur="${dur}s" begin="${ini}s" repeatCount="indefinite" path="${d}"/></circle>`;
      }
    }
  }
  const nodo = (k, color, titulo, valor, pie, anillo) => {
    const [x, y] = N[k];
    let g = `<g data-origen="${{placas: "placas", casa: "casa", red: "red", bat: "bateria"}[k]}" tabindex="0" style="cursor:pointer"><circle cx="${x}" cy="${y}" r="${R}" fill="var(--surf2)" stroke="${color}" stroke-width="3"/>`;
    if (anillo != null) {
      const c = 2 * Math.PI * (R + 6);
      g += `<circle cx="${x}" cy="${y}" r="${R + 6}" fill="none" stroke="var(--borde)" stroke-width="4"/>` +
        `<circle cx="${x}" cy="${y}" r="${R + 6}" fill="none" stroke="${color}" stroke-width="4" stroke-linecap="round"
          stroke-dasharray="${(c * Math.max(0, Math.min(100, anillo)) / 100).toFixed(1)} ${c.toFixed(1)}" transform="rotate(-90 ${x} ${y})"/>`;
    }
    g += `<text x="${x}" y="${y - 6}" text-anchor="middle" class="fl-t">${titulo}</text>` +
      `<text x="${x}" y="${y + 13}" text-anchor="middle" class="fl-v">${valor}</text>`;
    if (pie) g += `<text x="${x}" y="${y + R + (anillo != null ? 22 : 16)}" text-anchor="middle" class="fl-p">${pie}</text>`;
    return g + "</g>";
  };
  svg += nodo("placas", FL.placas, "Placas", kw(a.placas_w), "");
  svg += nodo("casa", FL.casa, "Casa", kw(C), "");
  if (hayRed) svg += nodo("red", FL.red, "Red", kw(a.red_w), a.red_w > 10 ? "comprando" : a.red_w < -10 ? "vendiendo" : "");
  if (hayBat) svg += nodo("bat", FL.bat, a.bateria_pct != null ? Math.round(a.bateria_pct) + " %" : "Batería", kw(a.bateria_w),
    a.bateria_w > 10 ? "cargando" : a.bateria_w < -10 ? "descargando" : "", a.bateria_pct);
  svg += "</svg>";
  const t = el("div", "tarjeta solar-flujo");
  t.innerHTML = `<h2>Ahora</h2>${svg}`;
  return t;
}

function graficaSolar(s) {
  const t = el("div", "tarjeta solar-grafica");
  const dias = s.dias.slice(-30);
  const conEsp = dias.some(d => d.esperado_kwh != null);
  const clave = conEsp ? "esperado_kwh" : "despejado_kwh";
  const nomEsp = conEsp ? "Esperado con la luz que hubo" : "Máximo con cielo despejado (aprox.)";
  t.innerHTML = `<h2>Producción de los últimos 30 días (kWh)</h2>
    <div class="leyenda"><span><i style="background:${SOL_PROD}"></i>Producido</span><span><i class="raya" style="background:${SOL_ESP}"></i>${nomEsp}</span></div>`;
  // dibujada al tamaño de la pantalla: en el móvil las letras no se encogen
  const tab = document.getElementById("tablero").clientWidth || 720;   // media pantalla en el PC, entera en el móvil
  const W = Math.max(260, Math.min(520, (tab > 700 ? tab / 2 : tab) - 70)), H = 150, iz = 34, ab = 22, ar = 8;
  const max = Math.max(1, ...dias.map(d => Math.max(d.prod_kwh || 0, d[clave] || 0)));
  const paso = Math.pow(10, Math.floor(Math.log10(max))); const tope = Math.ceil(max / paso) * paso;
  const y = v => ar + (H - ar - ab) * (1 - v / tope);
  const ancho = (W - iz) / dias.length, barra = Math.max(3, ancho - 2);   // 2 px de hueco entre barras
  let svg = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Producción diaria y lo esperado, últimos 30 días">`;
  for (let k = 0; k <= 4; k++) {   // rejilla discreta
    const v = tope * k / 4, yy = y(v);
    svg += `<line x1="${iz}" x2="${W}" y1="${yy}" y2="${yy}" class="rejilla"/><text x="${iz - 6}" y="${yy + 4}" class="eje" text-anchor="end">${fmt(v, v < 10 ? 1 : 0)}</text>`;
  }
  dias.forEach((d, i) => {
    const x = iz + i * ancho + (ancho - barra) / 2, v = d.prod_kwh || 0, alto = Math.max(0, y(0) - y(v));
    const r = Math.min(4, barra / 2, alto);
    // barra con las esquinas de arriba redondeadas, pegada a la base
    if (alto > 0) svg += `<path d="M${x} ${y(0)} V${y(v) + r} Q${x} ${y(v)} ${x + r} ${y(v)} H${x + barra - r} Q${x + barra} ${y(v)} ${x + barra} ${y(v) + r} V${y(0)} Z" fill="${SOL_PROD}"/>`;
    if (d[clave] != null) svg += `<line x1="${x - 1}" x2="${x + barra + 1}" y1="${y(d[clave])}" y2="${y(d[clave])}" stroke="${SOL_ESP}" stroke-width="2" stroke-linecap="round"/>`;
    svg += `<rect x="${iz + i * ancho}" y="${ar}" width="${ancho}" height="${H - ar - ab}" fill="transparent" class="toque" data-i="${i}"/>`;
    const cada = W < 500 ? 10 : 5, ultimo = i === dias.length - 1;
    if ((i % cada === 0 && dias.length - 1 - i >= cada / 2) || ultimo)
      svg += `<text x="${ultimo ? W : x + barra / 2}" y="${H - 6}" class="eje" text-anchor="${ultimo ? "end" : "middle"}">${d.dia.slice(8)}/${d.dia.slice(5, 7)}</text>`;
  });
  svg += `<line x1="${iz}" x2="${W}" y1="${y(0)}" y2="${y(0)}" class="base"/></svg>`;
  const caja = el("div", "solar-svg"); caja.innerHTML = svg;
  const tip = el("div", "solar-tip"); tip.hidden = true; caja.append(tip);
  caja.addEventListener("pointermove", (ev) => {
    const r = ev.target.closest(".toque"); if (!r) { tip.hidden = true; return; }
    const d = dias[+r.dataset.i];
    tip.innerHTML = `<b>${d.dia.slice(8)}/${d.dia.slice(5, 7)}</b><br>Producido: ${fmt(d.prod_kwh)} kWh` +
      (d[clave] != null ? `<br>${conEsp ? "Esperado" : "Despejado"}: ${fmt(d[clave])} kWh` : "") +
      (d.pico_w ? `<br>Pico: ${fmt(d.pico_w / 1000, 2)} kW` : "");
    const caj = caja.getBoundingClientRect();
    tip.style.left = Math.min(ev.clientX - caj.left + 12, caj.width - 170) + "px"; tip.style.top = (ev.clientY - caj.top - 10) + "px"; tip.hidden = false;
  });
  caja.addEventListener("pointerleave", () => { tip.hidden = true; });
  t.append(caja);
  // la misma información en tabla (para quien no ve bien la gráfica)
  const det = el("details"); det.append(el("summary", "", "Ver en tabla"));
  const tb = el("table", "solar-tabla");
  tb.innerHTML = `<tr><th>Día</th><th>Producido</th><th>${conEsp ? "Esperado" : "Despejado"}</th><th>Consumo</th></tr>` +
    dias.slice().reverse().map(d => `<tr><td>${d.dia}</td><td>${fmt(d.prod_kwh)}</td><td>${fmt(d[clave])}</td><td>${fmt(d.cons_kwh)}</td></tr>`).join("");
  det.append(tb); t.append(det);
  return t;
}

// ---------- autos de IALABHOME
let autosPestana = "encendidas", autosFiltro = "";
async function pintarAutos() {
  if (vistaActual === -2) return pintarSolar();   // una auto abierta desde Solar vuelve a Solar
  const main = document.getElementById("tablero");
  main.innerHTML = ""; montadas.length = 0; main.className = "autos";
  const {autos} = await (await fetch("/api/autos")).json();
  const encendidas = autos.filter(a => a.activa), apagadas = autos.filter(a => a.entiende && !a.activa), no = autos.filter(a => !a.entiende);
  // cabecera: título, pestañas y buscador, todo en una línea
  const cab = el("div", "tarjeta autos-cab");
  cab.append(el("h2", "", "Autos"));
  const pest = el("div", "autos-pestanas"); pest.setAttribute("role", "tablist");
  const PEST = [["encendidas", "Encendidas", encendidas.length], ["apagadas", "Apagadas", apagadas.length],
    ...(no.length ? [["corregir", "Corregir", no.length]] : []), ["scripts", "Scripts", null],
    ["diagnostico", "Diagnóstico", null], ["nueva", "＋ Nueva", null]];
  if (!PEST.some(p => p[0] === autosPestana)) autosPestana = "encendidas";
  for (const [id, txt, n] of PEST) {
    const b = el("button", "", `${esc(txt)}${n != null ? `<span class="n">${n}</span>` : ""}`);
    b.setAttribute("role", "tab"); b.setAttribute("aria-selected", id === autosPestana ? "true" : "false");
    b.onclick = () => { autosPestana = id; pintarAutos(); };
    pest.append(b);
  }
  cab.append(pest);
  const lista = {encendidas, apagadas, corregir: no}[autosPestana];
  if (lista) {
    const bus = el("input", "autos-buscar"); bus.type = "search"; bus.placeholder = "Buscar…"; bus.value = autosFiltro;
    bus.setAttribute("aria-label", "Buscar auto");
    bus.oninput = () => { autosFiltro = bus.value; pintarRejilla(); };
    cab.append(bus);
  }
  main.append(cab);
  const cuerpo = el("div", "tarjeta autos-cuerpo");
  main.append(cuerpo);
  const pintarRejilla = () => {
    cuerpo.innerHTML = "";
    const q = autosFiltro.trim().toLowerCase();
    const vistas = q ? lista.filter(a => (a.nombre + " " + a.resumen).toLowerCase().includes(q)) : lista;
    if (!vistas.length) { cuerpo.append(el("p", "", "<small>Ninguna.</small>")); return; }
    const r = el("div", "autos-rejilla");
    for (const a of vistas) {
      const f = el("div", "fila auto");
      f.title = a.resumen + (a.faltas.length ? "\nNo entiende: " + a.faltas.join("; ") : "");
      f.append(el("div", "ico" + (a.activa ? " on" : ""), a.entiende ? mdi(a.activa ? "robot" : "robot-off-outline") : mdi("alert")));
      f.append(el("div", "nombre" + (a.faltas.length ? " falta" : ""), esc(a.nombre)));
      const g = el("div", "grupo");
      if (a.entiende) {
        const b = el("button", "btn ico-btn", mdi(a.activa ? "power" : "power-off"));
        b.title = a.activa ? "Apagar la auto" : "Encender la auto"; b.setAttribute("aria-label", b.title);
        b.onclick = async () => {
          b.disabled = true;
          const j = await (await fetch("/api/autos/activar", {method: "POST", headers: {"Content-Type": "application/json"},
            body: JSON.stringify({id: a.id, activa: !a.activa})})).json();
          if (!j.ok) aviso(j.error || "No se pudo");
          pintarAutos();
        };
        g.append(b);
      }
      const e = el("button", "btn ico-btn", mdi("pencil")); e.title = "Editar"; e.setAttribute("aria-label", "Editar " + a.nombre);
      e.onclick = async () => { const rr = await (await fetch(`/api/autos/texto?id=${encodeURIComponent(a.id)}`)).json(); editarAuto(a.id, rr.texto || ""); };
      g.append(e);
      f.append(g);
      r.append(f);
    }
    cuerpo.append(r);
  };
  if (lista) pintarRejilla();
  else if (autosPestana === "scripts") {
    const t = await tarjetaScripts(); const r = el("div", "autos-rejilla");
    for (const f of [...t.querySelectorAll(":scope > .fila")]) {
      f.classList.add("auto");
      for (const b of f.querySelectorAll("button")) {
        const txt = b.textContent.trim(), ic = {Lanzar: "play", Editar: "pencil"}[txt];
        if (ic) { b.title = txt; b.setAttribute("aria-label", txt); b.innerHTML = mdi(ic); b.classList.add("ico-btn"); }
      }
      const n = f.querySelector(".nombre"); if (n) { const sm = n.querySelector("small"); if (sm) { f.title = sm.textContent; sm.remove(); if (/No entiende/.test(f.title)) n.classList.add("falta"); } }
      r.append(f);
    }
    t.querySelector(":scope > h2")?.remove();
    const d = t.querySelector(":scope > .nombre"); if (d) d.remove();
    cuerpo.append(...t.childNodes, r);
  }
  else if (autosPestana === "diagnostico") cuerpo.append(...(await tarjetaDiagnostico()).childNodes);
  else {
    // nueva: escrita en castellano o desde cero
    const escr = el("div", "escrita");
    escr.innerHTML = `<label for="frase-auto"><b>✍ Escríbela como la dirías</b> <small>p. ej. «cuando se abra la puerta de la entrada y sea de noche, enciende la luz del salón 5 minutos»</small></label>`;
    const fr = el("textarea", "frase"); fr.id = "frase-auto"; fr.rows = 2;
    const conv = el("button", "btn", "Convertir en auto"); const ferr = el("div", "falta"); ferr.setAttribute("role", "alert");
    conv.onclick = async () => {
      conv.disabled = true; ferr.textContent = ""; conv.textContent = "Pensando…";
      try {
        const j = await (await fetch("/api/autos/escrita", {method: "POST", headers: {"Content-Type": "application/json"},
          body: JSON.stringify({frase: fr.value, idioma: {"pt-BR": "pt"}[IDIOMA] || IDIOMA})})).json();
        if (!j.ok) ferr.textContent = j.error || "No la he entendido";
        else if (j.orden_directa && /^\s*-/m.test(j.yaml)) editarScript(null, `alias: ${JSON.stringify(fr.value.trim())}\nsequence:\n${j.yaml}`, j);
        else editarAuto(null, j.yaml, j);
      } catch (e) { ferr.textContent = "Sin conexión con IALABHOME"; }
      conv.disabled = false; conv.textContent = "Convertir en auto";
    };
    fr.onkeydown = (ev) => { if (ev.key === "Enter" && !ev.shiftKey) { ev.preventDefault(); conv.click(); } };
    escr.append(fr, conv, ferr);
    const nueva = el("button", "btn", "O escribirla desde cero");
    nueva.onclick = () => editarAuto(null, "alias: Nueva auto\ndescription: \"\"\ntriggers:\n  - trigger: state\n    entity_id: binary_sensor.xxx\n    to: \"on\"\nconditions: []\nactions:\n  - action: light.turn_on\n    target:\n      entity_id: light.xxx\nmode: single\n");
    cuerpo.append(escr, nueva);
  }
  document.querySelectorAll("nav button").forEach(b => b.setAttribute("aria-selected", b.dataset.vista === "-1" ? "true" : "false"));
  ajustarAlto(main);
}
// editar una auto o un script: a la izquierda lo entendido y los botones, a la derecha el texto; sin bajar
function encajarEditor(main, t, area) {
  const lado = el("div", "ed-lado");
  for (const n of [...t.childNodes]) if (n !== area) lado.append(n);
  t.append(lado, area);
  main.className = "autos";
  ajustarAlto(main);
}
// la página ocupa justo lo que queda de pantalla: lo largo se mueve dentro de su recuadro, la página no baja
function ajustarAlto(main) {
  const poner = () => { if (main.className === "autos") main.style.height = Math.max(300, innerHeight - main.getBoundingClientRect().top - 4) + "px"; else main.style.height = ""; };
  poner();
  if (!ajustarAlto.puesto) { ajustarAlto.puesto = true; addEventListener("resize", () => poner()); }
}

// Scripts: una lista de cosas que hacer, sin «cuándo». Se lanzan con un botón, desde una tarjeta o desde una auto.
// Grabadora de rutinas: graba lo que haces en la casa y lo guarda como script (sin ejecutarlo)
async function grabadora(boton) {
  const post = async (que, datos) => (await fetch("/api/grabadora/" + que, {method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify(datos || {})})).json();
  const caja = el("div", "tarjeta grabando");
  caja.innerHTML = `<h2>⏺ Grabando</h2><p>Maneja la casa como siempre: desde aquí, el móvil, los interruptores o la voz. Cuando acabes, ponle nombre y guarda.</p>`;
  const lista = el("div", "nombre", "<small>Aún no has cambiado nada.</small>");
  const nombre = el("input"); nombre.placeholder = "Nombre de la rutina (p. ej. Cine)"; nombre.setAttribute("aria-label", "Nombre de la rutina");
  const esperas = el("label", "", `<input type="checkbox"> Con las esperas de verdad entre un paso y otro`);
  const guardar = el("button", "btn", "Guardar"), cancelar = el("button", "btn", "Cancelar");
  caja.append(lista, nombre, esperas, el("div", "grupo"));
  caja.lastChild.append(guardar, cancelar);
  const r = await post("empezar");
  if (!r.ok) { aviso(r.error || "No se pudo empezar"); return; }
  boton.after(caja); boton.disabled = true;
  const t = setInterval(async () => {
    try {
      const e = await (await fetch("/api/grabadora")).json();
      if (!e.grabando) { clearInterval(t); caja.remove(); boton.disabled = false; return; }
      lista.innerHTML = e.pasos.length ? e.pasos.map(p => `• ${esc(p.texto)}`).join("<br>") : "<small>Aún no has cambiado nada.</small>";
    } catch (err) { /* sin conexión: se reintenta */ }
  }, 1500);
  cancelar.onclick = async () => { clearInterval(t); await post("cancelar"); caja.remove(); boton.disabled = false; };
  guardar.onclick = async () => {
    const j = await post("guardar", {nombre: nombre.value.trim(), esperas: esperas.querySelector("input").checked});
    if (!j.ok) { aviso(j.error || "No se pudo guardar"); return; }
    clearInterval(t); aviso("Rutina guardada en Scripts. No se ha ejecutado: lánzala cuando quieras.", true);
    pintarAutos();
  };
}

async function tarjetaScripts() {
  const t = el("div", "tarjeta");
  let lista = [];
  try { lista = (await (await fetch("/api/scripts")).json()).scripts || []; } catch (e) { /* sin conexión: tarjeta vacía */ }
  t.innerHTML = `<h2>Scripts</h2><div class="nombre"><small>Varias cosas de una vez, sin «cuándo»: los lanzas tú, desde una tarjeta o desde una auto. Escribe arriba la frase sin «cuándo» («baja todas las persianas y apaga las luces») y sale un script.</small></div>`;
  const nuevo = el("button", "btn", "＋ Nuevo script");
  nuevo.onclick = () => editarScript(null, "alias: Nuevo script\nsequence:\n  - action: light.turn_off\n    target:\n      entity_id: light.xxx\n");
  const grabar = el("button", "btn", "⏺ Grabar una rutina");
  grabar.title = "Pulsas grabar, manejas la casa como siempre y guardas: sale un script";
  grabar.onclick = () => grabadora(grabar);
  t.append(nuevo, grabar);
  if (!lista.length) t.append(el("div", "nombre", "<small>Aún no hay ninguno.</small>"));
  for (const s of lista) {
    const f = el("div", "fila auto");
    f.append(el("div", "ico" + (s.corriendo ? " on" : ""), mdi(s.entiende ? "script-text-play-outline" : "alert")));
    f.append(el("div", "nombre", esc(s.nombre) + (s.faltas.length ? `<small class="falta">No entiende: ${esc(s.faltas.join("; "))}</small>` : "")));
    const g = el("div", "grupo");
    if (s.entiende) {
      const b = el("button", "btn", "Lanzar");
      b.onclick = async () => {
        b.disabled = true;
        const j = await (await fetch("/api/servicio", {method: "POST", headers: {"Content-Type": "application/json"},
          body: JSON.stringify({dominio: "script", servicio: "turn_on", datos: {entity_id: s.id}})})).json();
        aviso(j.ok ? `«${s.nombre}» lanzado` : (j.error || "No se pudo"), j.ok);
        // si falla al hacerlo, que se vea (corre por detrás y el fallo llega un momento después)
        if (j.ok) setTimeout(async () => {
          try {
            const x = ((await (await fetch("/api/scripts")).json()).scripts || []).find(y => y.id === s.id);
            if (x && x.error) aviso(`«${s.nombre}» ha fallado: ${x.error}`);
          } catch (e) { /* sin conexión: no se sabe */ }
        }, 1500);
        b.disabled = false;
      };
      g.append(b);
    }
    const e = el("button", "btn", "Editar"); e.onclick = () => editarScript(s.id, s.texto);
    g.append(e); f.append(g); t.append(f);
  }
  return t;
}

function editarScriptTexto(id, texto, escrita) {
  const main = document.getElementById("tablero");
  main.innerHTML = ""; montadas.length = 0; main.className = ""; main.style.height = "";
  const t = el("div", "tarjeta editor");
  t.innerHTML = `<h2>${id ? "Editar script" : "Nuevo script"}</h2>
    <div class="nombre"><small>Formato YAML: <code>alias</code> (el nombre) y <code>sequence</code> (lo que hace, en orden). Al guardar, IALABHOME comprueba que lo entiende; si algo está mal, te dice qué y no guarda nada.</small></div>`;
  if (escrita) {
    const ent = el("div", "entendido");
    ent.append(el("h3", "", "No lleva «cuándo»: lo guardo como script, que lanzas tú"));
    ent.append(el("pre", "", escrita.explicacion || ""));
    for (const a of [...(escrita.avisos || []), ...(escrita.no_usados || []).map(x => `No he usado: «${x}»`)]) ent.append(el("div", "falta", a));
    ent.append(el("small", "", "Si querías una auto, vuelve y di cuándo («cuando…», «si…», «a las…»)."));
    t.append(ent);
  }
  const area = el("textarea", "yaml"); area.value = texto; area.spellcheck = false; area.setAttribute("aria-label", "Texto del script");
  const err = el("div", "falta"); err.setAttribute("role", "alert");
  const g = el("div", "grupo");
  const guardar = el("button", "btn", "Guardar"), volver = el("button", "btn", "Volver");
  guardar.onclick = async () => {
    guardar.disabled = true; err.textContent = "";
    const j = await (await fetch("/api/scripts/guardar", {method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({id, texto: area.value})})).json();
    guardar.disabled = false;
    if (j.ok) { aviso("Guardado", true); pintarAutos(); } else err.textContent = j.error || "No se pudo guardar";
  };
  volver.onclick = () => pintarAutos();
  const menus = el("button", "btn", "Con menús");
  menus.onclick = async () => {
    const j = await postJ("/api/autos/a_cfg", {texto: area.value});
    if (j.ok) editarScriptMenus(id, j.cfg, escrita); else err.textContent = "El texto tiene un fallo: " + (j.error || "");
  };
  g.append(guardar, menus, volver);
  if (id) {
    const borrar = el("button", "btn peligro", "Borrar");
    borrar.onclick = async () => {
      if (!confirm("¿Borrar este script? No se puede deshacer.")) return;
      const j = await (await fetch("/api/scripts/borrar", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({id})})).json();
      if (j.ok) { aviso("Borrado", true); pintarAutos(); } else err.textContent = j.error || "No se pudo borrar";
    };
    g.append(borrar);
  }
  t.append(area, err, g);
  main.append(t);
  encajarEditor(main, t, area);
  area.focus();
}

// Diagnóstico: IALABHOME revisa sus autos y propone arreglos que él aplica con un botón.
async function tarjetaDiagnostico() {
  const t = el("div", "tarjeta compacta diag");
  let d;
  try { d = await (await fetch("/api/autos/diagnostico")).json(); } catch (e) { t.textContent = "No pude revisar las autos"; return t; }
  const r = d.resumen;
  t.innerHTML = `<h2>Diagnóstico</h2><div class="nombre"><small>IALABHOME revisa sola sus autos (y cada mañana a las 9 te avisa por Telegram si hay fallos nuevos).</small></div>` +
    (r.autos_con_problemas ? `<div><b class="mal">${r.error}</b> fallos, <b>${r.aviso}</b> avisos, ${r.info} notas, en ${r.autos_con_problemas} autos.</div>` : `<div>✅ Todas las autos están bien.</div>`);
  const revisar = el("button", "btn", "Revisar ahora"); revisar.onclick = () => pintarAutos(); t.append(revisar);
  const icono = {error: "alert-circle", aviso: "alert", info: "information-outline"};
  for (const a of d.autos.filter(x => x.problemas.length)) {
    for (const p of a.problemas) {
      const f = el("div", "fila auto");
      f.append(el("div", "ico " + (p.nivel === "error" ? "alerta" : ""), mdi(icono[p.nivel])));
      f.append(el("div", "nombre", `${esc(a.nombre)}${a.activa ? "" : " <small>(apagada)</small>"}<small class="${p.nivel === "error" ? "falta" : ""}">${esc(p.texto)}</small>${p.como ? `<small class="como">🔧 ${esc(p.como)}</small>` : ""}`));
      const g = el("div", "grupo");
      if (p.arreglo) {
        const b = el("button", "btn", "Arreglar");
        b.title = `Cambiar por ${p.arreglo.por}`;
        b.onclick = async () => {
          b.disabled = true;
          const j = await (await fetch("/api/autos/arreglar", {method: "POST", headers: {"Content-Type": "application/json"},
            body: JSON.stringify({id: a.id, ...p.arreglo})})).json();
          if (j.ok) { aviso("Arreglada", true); pintarAutos(); } else { b.disabled = false; aviso(j.error || "No se pudo"); }
        };
        g.append(b);
      }
      if (!a.aparatos) {
        const e = el("button", "btn", "Editar");
        e.onclick = async () => { const x = await (await fetch(`/api/autos/texto?id=${encodeURIComponent(a.id)}`)).json(); editarAuto(a.id, x.texto || ""); };
        g.append(e);
      }
      f.append(g); t.append(f);
    }
  }
  return t;
}

// Editor de una auto en YAML. IALABHOME lo comprueba antes de guardar.
function editarAutoTexto(id, texto, escrita) {
  const main = document.getElementById("tablero");
  main.innerHTML = ""; montadas.length = 0; main.className = ""; main.style.height = "";
  const t = el("div", "tarjeta editor");
  t.innerHTML = `<h2>${id ? "Editar auto" : "Nueva auto"}</h2>
    <div class="nombre"><small>Formato YAML, el habitual en domótica. Al guardar, IALABHOME comprueba que la entiende; si algo está mal, te dice qué y no guarda nada.</small></div>`;
  if (escrita) {   // viene de una frase: primero lo entendido, en palabras; el YAML debajo, para revisar
    const ent = el("div", "entendido");
    ent.append(el("h3", "", escrita.completa ? "Esto es lo que he entendido" : "La he entendido a medias: revísala"));
    ent.append(el("pre", "", escrita.explicacion || ""));
    for (const a of [...(escrita.avisos || []), ...(escrita.no_usados || []).map(x => `No he usado: «${x}»`)]) ent.append(el("div", "falta", a));
    ent.append(el("small", "", "Si está bien, pulsa Guardar (se guarda apagada; enciéndela en la lista). Si no, cámbiala abajo o vuelve y escríbela de otra forma."));
    t.append(ent);
  }
  const area = el("textarea", "yaml"); area.value = texto; area.spellcheck = false; area.setAttribute("aria-label", "Texto de la auto");
  const err = el("div", "falta"); err.setAttribute("role", "alert");
  const g = el("div", "grupo");
  const guardar = el("button", "btn", "Guardar"), volver = el("button", "btn", "Volver");
  guardar.onclick = async () => {
    guardar.disabled = true; err.textContent = "";
    const j = await (await fetch("/api/autos/guardar", {method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({id, texto: area.value, ...(escrita && !id ? {activa: false} : {})})})).json();
    guardar.disabled = false;
    if (j.ok) { aviso("Guardada", true); pintarAutos(); } else err.textContent = j.error || "No se pudo guardar";
  };
  volver.onclick = () => pintarAutos();
  const sim = el("button", "btn", "¿Cuándo habría saltado?");
  const res = el("div", "simulada");
  sim.onclick = () => simularAuto({texto: area.value}, res, sim);
  const menus = el("button", "btn", "Con menús");
  menus.title = "Volver a los desplegables";
  menus.onclick = async () => {
    const j = await postJ("/api/autos/a_cfg", {texto: area.value});
    if (j.ok) editarAutoMenus(id, j.cfg, escrita); else err.textContent = "El texto tiene un fallo: " + (j.error || "");
  };
  g.append(guardar, menus, sim, volver);
  if (id) {
    const borrar = el("button", "btn peligro", "Borrar");
    borrar.onclick = async () => {
      if (!confirm("¿Borrar esta auto? No se puede deshacer.")) return;
      const j = await (await fetch("/api/autos/borrar", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({id})})).json();
      if (j.ok) { aviso("Borrada", true); pintarAutos(); } else err.textContent = j.error || "No se pudo borrar";
    };
    g.append(borrar);
  }
  t.append(area, err, g, res);
  main.append(t);
  encajarEditor(main, t, area);
  area.focus();
}

// «¿Cuándo habría saltado?»: la auto repasada sobre lo que pasó de verdad en casa los últimos días
async function simularAuto(que, caja, boton) {
  boton.disabled = true; caja.innerHTML = "<small>Repasando los últimos 7 días…</small>";
  try {
    const j = await (await fetch("/api/sabe/simular", {method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({...que, dias: 7})})).json();
    if (!j.ok) { caja.innerHTML = `<div class="falta">${esc(j.error || "No se pudo")}</div>`; return; }
    if (j.sin_datos) { caja.innerHTML = "<p>Aún no hay historia de la casa: IALABHOME la apunta desde hoy. Vuelve mañana.</p>"; return; }
    let h = `<h3>Los últimos ${j.dias} días habría saltado <b>${j.veces}</b> ${j.veces === 1 ? "vez" : "veces"}` +
      (j.bloqueadas ? ` (y ${j.bloqueadas} más que paró el «si»)` : "") + `</h3>`;
    if (j.desde_dia) h += `<small>Hay historia desde el ${esc(j.desde_dia)}.</small>`;
    for (const a of j.avisos || []) h += `<div class="falta">${esc(a)}</div>`;
    h += "<ul>" + j.saltos.slice(-30).reverse().map(s => `<li class="${s.si ? "" : "no"}">${esc(s.cuando)}: ${esc(s.motivo)}${s.si ? "" : " — <i>no, por el «si»</i>"}</li>`).join("") + "</ul>";
    caja.innerHTML = h;
  } catch (e) { caja.innerHTML = '<div class="falta">Sin conexión con IALABHOME</div>'; }
  finally { boton.disabled = false; }
}

// ---------- «Qué pasa»: lo que IALABHOME sabe de la casa por su historia
const postJ = async (url, datos) => (await fetch(url, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(datos)})).json();

let sabePestana = 0;

// Caja negra: cada avería contada como una historia (qué falló, cuándo, a qué afecta y si se recuperó)
async function pintarCajaNegra(cn, boton) {
  cn.innerHTML = `<h2>Caja negra</h2><p><small>Cada avería en una ficha: qué falló, a qué hora, a qué afecta y si se ha recuperado de verdad. Pulsa una para ver sus pasos.</small></p>`;
  let r;
  try { r = await (await fetch("/api/caja_negra")).json(); } catch (e) { cn.append(el("p", "falta", "Sin conexión con IALABHOME")); return; }
  const lista = r.incidentes || [];
  const abiertos = lista.filter(i => !i.fin && i.tipo !== "arranque").length;
  boton.innerHTML = `Caja negra${abiertos ? `<span class="n">${abiertos}</span>` : ""}`;
  if (!lista.length) { cn.append(el("p", "", "<small>Nada apuntado todavía: la caja negra apunta desde ahora.</small>")); return; }
  const hora = ts => new Date(ts * 1000).toLocaleString(IDIOMA_LOCALE, {day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", second: "2-digit"});
  const dura = s => s < 90 ? `${Math.round(s)} s` : s < 5400 ? `${Math.round(s / 60)} min` : s < 172800 ? `${Math.round(s / 3600)} h` : `${Math.round(s / 86400)} días`;
  const ICO = {mal: "✗", bien: "✓", info: "·"};
  const TIPO = {orden: "Orden sin respuesta", itv: "Aparato", grupo: "Caída a la vez", apagon: "Apagón", arranque: "Arranque"};
  for (const x of lista) {
    const d = el("details", "caja-incidente " + (x.retirado ? "retirado" : x.fin ? "cerrado" : "abierto") + (x.tipo === "arranque" ? " arranque" : ""));
    const estado = x.tipo === "arranque" || x.tipo === "apagon" && !x.fin
      ? (x.fin ? `<span>terminado</span>` : `<span>comprobando qué ha vuelto…</span>`)
      : x.retirado ? `<span>retirado (no es una avería)</span>`
      : x.fin ? `<span class="caja-ok">✓ recuperado tras ${dura(x.fin - (x.perdido || x.inicio))}</span>` : `<span class="caja-mal">● sigue abierto</span>`;
    const GRAV = {alta: "Gravedad alta", media: "Gravedad media", baja: "Gravedad baja"};
    const grav = x.gravedad && !x.fin ? `<span class="caja-grav ${x.gravedad}">${GRAV[x.gravedad]}</span> ` : "";
    const fechas = x.perdido ? `Sin comunicación desde: ${hora(x.perdido)} · Detectado: ${hora(x.inicio)}` : hora(x.inicio);
    d.append(el("summary", "", `${grav}<b>${esc(x.titulo)}</b><br><small>${esc(TIPO[x.tipo] || x.tipo)} · ${fechas} · ${estado}</small>`));
    if (x.afecta?.length) d.append(el("p", "", `<small><b>Afecta a:</b> ${x.afecta.map(esc).join(", ")}</small>`));
    const ol = el("ol", "caja-pasos");
    for (const p of x.pasos) ol.append(el("li", "caja-" + p.estado, `<span class="caja-h">${hora(p.ts)}</span> ${ICO[p.estado] || "·"} ${esc(p.texto)}`));
    d.append(ol);
    if (x.eids?.length) {
      const b = el("button", "btn", "Abrir el aparato");
      b.onclick = () => abrirDetalle(x.eids[0]);
      d.append(b);
    }
    // aparato Zigbee que lleva más de un día sin comunicación: se puede borrar
    if (x.tipo === "itv" && !x.fin && x.clave?.startsWith("itv:zigbee:") && Date.now() / 1000 - (x.perdido || x.inicio) > 86400) {
      const nombre = x.clave.slice("itv:zigbee:".length);
      const b = el("button", "btn", "Borrar");
      b.onclick = async () => {
        b.disabled = true;
        try {
          const v = await (await fetch("/api/zigbee/borrar", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({nombre})})).json();
          if (!v.ok) { alert(v.error || "No se ha podido"); return; }
          const usa = v.afecta?.length ? `\n\nOjo, lo usan: ${v.afecta.join(", ")}.` : "";
          if (!confirm(`¿Borrar «${nombre}»? Se quita de Zigbee y de IALABHOME. Si vuelve a aparecer, habrá que emparejarlo otra vez.${usa}`)) return;
          const r2 = await (await fetch("/api/zigbee/borrar", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({nombre, confirmar: true})})).json();
          if (!r2.ok) { alert(r2.error || "No se ha podido"); return; }
          pintarCajaNegra(cn, boton);
        } finally { b.disabled = false; }
      };
      d.append(b);
    }
    cn.append(d);
  }
}

// ITV de la casa: lo que puede estar fallando sin que nadie lo vea, con cómo arreglarlo
async function pintarITV(it, boton) {
  it.innerHTML = `<h2>ITV de la casa</h2><p><small>Aparatos desconectados o callados, pilas, aparatos que no hacen caso, autos que fallan y servicios que dejan de mandar datos.</small></p>`;
  let r;
  try { r = await (await fetch("/api/itv")).json(); } catch (e) { it.append(el("p", "falta", "Sin conexión con IALABHOME")); return; }
  const malos = r.puntos.filter(x => x.nivel !== "info").length;
  boton.innerHTML = `ITV de la casa${malos ? `<span class="n">${malos}</span>` : ""}`;
  const cab = el("p", malos ? "falta" : "", malos ? `<b>${malos} ${malos === 1 ? "cosa" : "cosas"} por mirar</b>` : "<b>✅ Todo en orden.</b>");
  it.append(cab);
  if (r.nota) it.append(el("p", "", `<small>${esc(r.nota)}</small>`));
  it.append(el("p", "", `<small>${r.aviso_diario ? "Cada día te manda lo que encuentre por Telegram." : "Si quieres que te avise cada día por Telegram, actívala en Ajustes → ITV de la casa."}</small>`));
  let grupo = "";
  for (const x of r.puntos) {
    if (x.grupo !== grupo) { grupo = x.grupo; it.append(el("h3", "", esc(grupo))); }
    const f = el("div", "fila larga");
    const ico = x.nivel === "mal" ? "alert-circle" : x.nivel === "aviso" ? "alert" : "information-outline";
    f.append(el("div", "ico" + (x.nivel === "info" ? "" : " alerta"), mdi(ico)));
    f.append(el("div", "nombre", `${esc(x.texto)}${x.como ? `<small>${esc(x.como)}</small>` : ""}`));
    if (x.arreglo) f.querySelector(".nombre").innerHTML += `<small>Solución que propone IALABHOME: ${esc(x.arreglo)}</small>`;
    const g = el("div", "grupo"), no = el("button", "btn", "No revisar");
    if (x.arreglo) {
      const fix = el("button", "btn primario", "Arreglar"); fix.title = x.arreglo;
      fix.onclick = async () => {
        if (!confirm(`IALABHOME ha encontrado esta solución:\n\n${x.arreglo}\n\n¿Lo hago?`)) return;
        fix.disabled = true;
        const j = await postJ("/api/itv/arreglar", {clave: x.clave});
        aviso(j?.ok ? j.hecho : (j?.error || "No se pudo"), !!j?.ok);
        if (j?.ok) { try { PANEL = await (await fetch("/api/panel")).json(); } catch (_) {} }
        pintarITV(it, boton);
      };
      g.append(fix);
    }
    no.title = "Que la ITV no vuelva a mirar esto";
    no.onclick = async () => { await postJ("/api/itv/ignorar", {clave: x.clave}); pintarITV(it, boton); };
    if (x.nivel !== "info") {
      const vis = el("button", "btn", "Visto");
      vis.title = "Lo sé: que no salga más hasta que se arregle (si vuelve a pasar, saldrá otra vez)";
      vis.onclick = async () => { await postJ("/api/itv/visto", {clave: x.clave}); pintarITV(it, boton); };
      const pos = el("button", "btn", "Recuérdamelo mañana");
      pos.title = "Que no salga en 24 h; si sigue igual, vuelve a avisar";
      pos.onclick = async () => { await postJ("/api/itv/posponer", {clave: x.clave, horas: 24}); pintarITV(it, boton); };
      g.append(vis, pos);
    }
    g.append(no); f.append(g); it.append(f);
  }
  if (r.apartados?.length) {
    const ap = el("details", "itv-apartados");
    ap.append(el("summary", "", `${r.apartados.length} ${r.apartados.length === 1 ? "aviso visto o pospuesto" : "avisos vistos o pospuestos"}`));
    for (const x of r.apartados) {
      const hasta = x.hasta ? new Date(x.hasta * 1000).toLocaleString(IDIOMA_LOCALE, {weekday: "short", hour: "2-digit", minute: "2-digit"}) : "";
      ap.append(el("p", "", `<small>${esc(x.texto)} — ${x.apartado === "visto" ? "visto: vuelve si se arregla y pasa otra vez" : "pospuesto hasta " + esc(hasta)}</small>`));
    }
    it.append(ap);
  }
  if (r.ignorados) {
    const b = el("button", "btn", `Volver a revisar lo que marqué como «No revisar» (${r.ignorados})`);
    b.onclick = async () => { await postJ("/api/itv/ignorar_nada", {}); pintarITV(it, boton); };
    it.append(b);
  }
}

// Me voy de casa: lo que se queda abierto o encendido, con su botón para dejarlo bien
async function pintarMeVoy(t, boton) {
  t.innerHTML = "<h2>Me voy de casa</h2><p><small>Mirando la casa…</small></p>";
  let r;
  try { r = await (await fetch("/api/mevoy")).json(); } catch (e) { t.innerHTML = "<h2>Me voy de casa</h2><p>Sin conexión.</p>"; return; }
  const n = (r.puntos || []).length;
  if (boton) boton.textContent = n ? `Me voy de casa (${n})` : "Me voy de casa";
  t.innerHTML = `<h2>Me voy de casa</h2><p class="${n ? "falta" : "ok"}">${n ? `<b>Hay ${n} ${n === 1 ? "cosa" : "cosas"} por mirar antes de salir.</b>` : "✅ Todo en orden: puedes irte tranquilo."}</p>`;
  const arreglables = (r.puntos || []).filter(p => p.todo);
  if (arreglables.length) {
    const todo = el("button", "btn", `Arreglarlo todo (${arreglables.length})`);
    todo.onclick = async () => {
      todo.disabled = true;
      const j = await postJ("/api/mevoy/arreglar", {});
      const mal = (j.hecho || []).filter(x => !x.ok);
      aviso(mal.length ? `No se pudo con ${mal.length}` : "Hecho", !mal.length);
      setTimeout(() => pintarMeVoy(t, boton), 1500);
    };
    t.append(todo);
  }
  let grupo = null;
  for (const p of r.puntos || []) {
    if (p.grupo !== grupo) { grupo = p.grupo; t.append(el("h3", "", esc(grupo))); }
    const f = el("div", "fila");
    f.append(el("div", "nombre", esc(p.texto) + (p.a_mano ? "<small>Hay que hacerlo a mano</small>" : "")));
    const g = el("div", "grupo");
    if (p.accion) {
      const b = el("button", "btn", esc(p.boton || "Arreglar"));
      b.onclick = async () => {
        b.disabled = true;
        const j = await postJ("/api/mevoy/arreglar", {ids: [p.id]});
        const x = (j.hecho || [])[0];
        aviso(x && !x.ok ? (x.error || "No se pudo") : "Hecho", !(x && !x.ok));
        setTimeout(() => pintarMeVoy(t, boton), 1200);
      };
      g.append(b);
    }
    const no = el("button", "btn", "No revisar");
    no.title = "No volver a mirar esto al salir";
    no.onclick = async () => { await postJ("/api/mevoy/ignorar", {id: p.id, ignorar: true}); pintarMeVoy(t, boton); };
    g.append(no); f.append(g); t.append(f);
  }
  if ((r.nombres_ignorados || []).length) {
    const v = el("button", "btn", "Volver a revisarlos");
    v.onclick = async () => { for (const id of r.ignorados || []) await postJ("/api/mevoy/ignorar", {id, ignorar: false}); pintarMeVoy(t, boton); };
    t.append(el("p", "", `<small>No se revisan: ${r.nombres_ignorados.map(esc).join(", ")}.</small>`), v);
  }
}

// De qué tipo puede ser un aparato, dicho en llano
const TIPOS_DE_APARATO = {
  sensor: [["temperature", "Temperatura"], ["humidity", "Humedad"], ["power", "Potencia (W)"], ["energy", "Energía (kWh)"],
    ["voltage", "Tensión (V)"], ["current", "Corriente (A)"], ["battery", "Batería"], ["illuminance", "Luz que hay"],
    ["pressure", "Presión"], ["carbon_dioxide", "CO₂"], ["wind_speed", "Viento"], ["precipitation", "Lluvia"]],
  binary_sensor: [["door", "Puerta"], ["window", "Ventana"], ["motion", "Movimiento"], ["occupancy", "Hay alguien"],
    ["moisture", "Fuga de agua"], ["smoke", "Humo"], ["gas", "Gas"], ["plug", "Enchufado"], ["lock", "Cerradura"],
    ["battery", "Pila baja"], ["problem", "Avería"], ["connectivity", "Conexión"]],
  cover: [["shutter", "Persiana"], ["curtain", "Cortina"], ["blind", "Estor"], ["awning", "Toldo"], ["garage", "Garaje"], ["gate", "Portón"]],
  switch: [["outlet", "Enchufe"], ["switch", "Interruptor"]],
};

async function pintarSabe() {
  const main = document.getElementById("tablero");
  main.innerHTML = ""; montadas.length = 0; main.className = ""; main.style.height = "";
  document.querySelectorAll("nav button").forEach(b => b.setAttribute("aria-selected", b.dataset.vista === "-3" ? "true" : "false"));
  // ¿por qué?
  const p = el("div", "tarjeta");
  p.innerHTML = `<h2>¿Por qué ha pasado?</h2><label for="pregunta-porque"><small>Pregunta como lo dirías: «¿por qué se encendió la luz del recibidor a las 3?». También por Telegram.</small></label>`;
  const inp = el("input", "frase"); inp.id = "pregunta-porque"; inp.placeholder = "¿Por qué se ha encendido…?";
  const bp = el("button", "btn", "Preguntar"); const resp = el("p", "respuesta"); resp.setAttribute("aria-live", "polite");
  bp.onclick = async () => {
    if (!inp.value.trim()) return;
    resp.textContent = "Mirando…";
    try { const j = await postJ("/api/sabe/pregunta", {texto: inp.value}); resp.textContent = j.texto || j.error; }
    catch (e) { resp.textContent = "Sin conexión con IALABHOME"; }
  };
  inp.onkeydown = ev => { if (ev.key === "Enter") bp.click(); };
  p.append(inp, bp, resp);
  const u = el("div", "tarjeta"), pr = el("div", "tarjeta"), co = el("div", "tarjeta"), pi = el("div", "tarjeta"), cs = el("div", "tarjeta");
  const it = el("div", "tarjeta"), mv = el("div", "tarjeta"), cn = el("div", "tarjeta");
  u.innerHTML = "<h2>Lo último que ha pasado</h2>";
  // todo en una pantalla: pestañas arriba y una sola cosa a la vez, como en Autos
  main.className = "autos";
  const pest = el("div", "autos-pestanas"); pest.setAttribute("role", "tablist");
  const cuerpo = el("div", "tarjeta autos-cuerpo");
  const partes = [["ITV de la casa", it], ["Caja negra", cn], ["Me voy de casa", mv], ["¿Por qué?", p], ["Lo último", u], ["Costumbres", co], ["Pilas", pi], ["Qué gasta", cs], ["Simular que hay alguien", pr]];
  const ver = i => {
    sabePestana = i;
    partes.forEach(([, c], j) => { c.hidden = j !== i; pest.children[j].setAttribute("aria-selected", String(j === i)); });
  };
  partes.forEach(([t, c], i) => {
    const b = el("button", "", esc(t)); b.setAttribute("role", "tab"); b.onclick = () => ver(i); pest.append(b);
    c.className = ""; cuerpo.append(c);
  });
  main.append(pest, cuerpo);
  ver(sabePestana);
  ajustarAlto(main);
  pintarITV(it, pest.children[0]);
  pintarCajaNegra(cn, pest.children[1]);
  pintarMeVoy(mv, pest.children[2]);
  const [ul, pres, pil, cos, con] = await Promise.all(["ultimos", "presencia", "pilas", "costumbres", "consumo"].map(
    x => fetch("/api/sabe/" + x).then(r => r.json()).catch(() => ({}))));
  // lo último, con quién lo mandó
  const lista = ul.ultimos || [];
  if (!lista.length) u.append(el("p", "", "<small>Aún nada: IALABHOME apunta lo que pasa desde que arranca.</small>"));
  for (const x of lista.slice(0, 25)) {
    const f = el("div", "fila");
    f.append(el("div", "nombre", `${esc(x.nombre)} <b>${esc(x.estado)}</b><small>${esc(x.cuando)}${x.quien ? " · " + esc(x.quien) : ""}</small>`));
    u.append(f);
  }
  // simular que hay alguien
  pr.innerHTML = `<h2>Simular que hay alguien</h2><p><small>Cuando no hay nadie, IALABHOME repite cada día lo que hicieron las luces hace una semana, movido unos minutos al azar. También se enciende desde una auto o por Telegram («presencia sí»): es el interruptor «Simular que hay alguien».</small></p>`;
  const lab = (txt, chk) => { const l = el("label", "casilla"); l.append(chk, document.createTextNode(" " + txt)); return l; };
  const ca = el("input"); ca.type = "checkbox"; ca.checked = !!pres.activa;
  const cp = el("input"); cp.type = "checkbox"; cp.checked = !!pres.persianas;
  const guardaPres = async () => {
    const j = await postJ("/api/sabe/presencia", {activa: ca.checked, persianas: cp.checked});
    if (!j.ok) aviso(j.error || "No se pudo"); else aviso(ca.checked ? "Simulando que hay alguien" : "Ya no simula", true);
  };
  ca.onchange = cp.onchange = guardaPres;
  pr.append(lab("Activado", ca), lab("También las persianas", cp));
  if (!(pres.dias || []).length) pr.append(el("p", "falta", "Aún no hay una semana de historia: hasta entonces no tiene nada que repetir."));
  // costumbres
  co.innerHTML = `<h2>Costumbres</h2><p><small>Lo que haces a mano casi cada día a la misma hora. Si quieres, IALABHOME lo convierte en una auto (se guarda apagada).</small></p>`;
  const lc = cos.costumbres || [];
  if (!lc.length) co.append(el("p", "", "<small>Nada todavía: hacen falta al menos 4 días parecidos en las dos últimas semanas.</small>"));
  for (const c of lc) {
    const f = el("div", "fila larga");
    f.append(el("div", "nombre", esc(c.frase)));
    const g = el("div", "grupo"), cr = el("button", "btn", "Crear auto"), de = el("button", "btn", "No, gracias");
    cr.onclick = async () => { const j = await postJ("/api/sabe/costumbre/crear", {clave: c.clave}); if (j.ok) { aviso("Auto creada (apagada): enciéndela en Autos", true); pintarSabe(); } else aviso(j.error || "No se pudo"); };
    de.onclick = async () => { await postJ("/api/sabe/costumbre/descartar", {clave: c.clave}); pintarSabe(); };
    g.append(cr, de); f.append(g); co.append(f);
  }
  // pilas
  pi.innerHTML = `<h2>Pilas</h2><p><small>Lo que le queda a cada una, por lo que baja cada día (hasta el ${pil.muerta || 10} %, cuando muchos sensores ya fallan). Si a alguna le quedan menos de 2 semanas, avisa por Telegram a las 9.</small></p>`;
  const lp = pil.pilas || [];
  if (!lp.length) pi.append(el("p", "", "<small>No hay aparatos con pila.</small>"));
  for (const x of lp) {
    const f = el("div", "fila");
    const pronto = x.quedan_dias != null && x.quedan_dias <= 14;
    f.append(el("div", "ico" + (pronto ? " alerta" : ""), mdi(x.pila > 60 ? "battery-high" : x.pila > 25 ? "battery-medium" : "battery-low")));
    f.append(el("div", "nombre", `${esc(x.nombre)}<small>${x.quedan_dias != null ? `quedan unos <b>${x.quedan_dias} días</b> (baja ${fmt(x.baja_dia, 1)} % al día)` : "aún no se sabe cuánto baja"}</small>`));
    f.append(el("div", "valor", `${Math.round(x.pila)} %`));
    pi.append(f);
  }
  // qué aparato gasta
  cs.innerHTML = `<h2>Qué aparato gasta</h2>`;
  if (con.sin_sensor) cs.append(el("p", "", `<small>Pon el medidor de consumo de la casa en Solar → Ajustar → Qué aparato gasta (o el de consumo en Placas solares).</small>`));
  else if (!con.listo) cs.append(el("p", "", `<small>Aprendiendo con <b>${esc(con.sensor_nombre || con.sensor)}</b>: hacen falta unos días de medidas (${con.puntos || 0} hasta ahora).</small>`));
  else {
    cs.append(el("p", "", `<small>Los últimos ${con.dias} días: <b>${fmt(con.total_kwh)} kWh</b> en total. Lo que tiene su propio sensor de potencia sale medido; lo demás lo reconoce por los saltos de potencia (aproximado). Ponle nombre a los que no sepa.</small>`));
    // lo que la casa ya mide aparato por aparato (enchufes y pinzas con sensor de potencia): eso es exacto
    for (const m of con.medidos || []) {
      const f = el("div", "fila");
      const d = el("div", "nombre"); d.append(botonDetalle(m.eid, m.nombre || m.eid));
      d.append(el("small", "", m.general ? "medidor general: mide casi toda la casa (no se resta)" : `medido por su sensor${m.w == null ? "" : " · ahora " + fmt(m.w) + " W"}`));
      f.append(d, el("div", "valor", `${fmt(m.kwh)} kWh<small> ${fmt(m.parte)} %</small>`));
      cs.append(f);
    }
    for (const a of con.aparatos || []) {
      const f = el("div", "fila");
      const n = el("input", "nombre-aparato"); n.value = a.nombre || ""; n.placeholder = `Aparato de ~${a.w} W`;
      n.setAttribute("aria-label", `Nombre del aparato de ${a.w} W`);
      n.onchange = async () => { await postJ("/api/sabe/consumo/nombre", {clave: a.clave, nombre: n.value}); aviso("Nombre guardado", true); };
      const d = el("div", "nombre"); d.append(n);
      d.append(el("small", "", `~${a.w} W · ${a.veces} veces · unos ${a.minutos} min cada vez · suele ser hacia las ${esc(a.hora_tipica)}`));
      f.append(d, el("div", "valor", `${fmt(a.kwh)} kWh<small> ${fmt(a.parte)} %</small>`));
      cs.append(f);
    }
    cs.append(el("p", "", `<small>El resto (lo que está siempre encendido y lo que no se distingue): ${fmt(con.resto_kwh)} kWh.</small>`));
  }
}

// ---------- estado del sistema y actividad
async function sistema() {
  try {
    const s = await (await fetch("/api/sistema")).json();
    if (s.moneda) MONEDA = s.moneda;
    const z = document.getElementById("p-zigbee");
    z.className = "pastilla boton " + (s.zigbee ? "si" : "no"); z.textContent = `Directo · ${s.directas}`;
    if (!z.onclick) {   // pulsar = abrir Dispositivos (aparatos, habitaciones e integraciones)
      z.title = "Aparatos de la casa: pulsa para abrir Dispositivos"; z.setAttribute("role", "button"); z.tabIndex = 0;
      z.onclick = () => { location.hash = "dispositivos?p=dispositivos"; vistaActual = -5; pintarVista(); };
      z.onkeydown = ev => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); z.onclick(); } };
    }
    const lz = document.getElementById("l-zigbee");
    if (lz) {   // como Alexa: verde si Zigbee va, rojo si se ha caído. Pulsar = abrir Zigbee2MQTT.
      lz.hidden = !s.zigbee_activo;
      lz.className = "pastilla boton " + (s.zigbee ? "si" : "no");
      lz.title = (s.zigbee ? "Zigbee funciona" : "Zigbee no contesta") + ". Pulsa para abrir Zigbee2MQTT: emparejar aparatos, actualizarlos, mapa de la red";
    }
    const a = document.getElementById("l-alexa");
    if (a) {   // siempre a la vista: verde si va, rojo si Amazon cerró la sesión. Pulsar = volver a configurar.
      a.hidden = !s.alexa;      // solo si Alexa está puesta en Ajustes
      a.className = "pastilla boton " + (s.alexa_caida ? "no" : "si");
      a.title = s.alexa_caida ? `Alexa sin sesión: ${s.alexa_caida}. Pulsa para volver a entrar` : "Alexa funciona. Pulsa para volver a configurar la cuenta de Amazon";
    }
    if (!document.getElementById("actividad").hidden) document.getElementById("traza").textContent = s.traza.join("\n");
  } catch (e) {}
}

document.getElementById("b-actividad").onclick = () => {
  const a = document.getElementById("actividad"), b = document.getElementById("b-actividad");
  a.hidden = !a.hidden; b.setAttribute("aria-expanded", String(!a.hidden)); sistema();
};

function escuchar() {
  const es = new EventSource("/eventos");
  es.onmessage = ev => {
    const m = JSON.parse(ev.data);
    pulso.recibir(m, m.tipo === "estado" ? E[m.id] : null);
    if (m.tipo === "estado") {
      E[m.id] = m; repintar(m.id);
      const f = fichaAbierta;
      if (f?.estado && (f.id === m.id || f.lineas.some(x => x.id === m.id))) refrescarDetalle(f);
    }
    else if (m.tipo === "traza") {
      const p = document.getElementById("traza");
      if (!document.getElementById("actividad").hidden) { p.textContent += "\n" + m.linea; p.scrollTop = p.scrollHeight; }
    }
  };
  es.onerror = () => { document.getElementById("p-zigbee").className = "pastilla no"; pulso.conexion("Reconectando"); };
  es.onopen = async () => {
    pulso.conexion("En directo");
    // si IALABHOME se ha puesto al día mientras la página estaba abierta, la página también
    try {
      const mia = (document.querySelector('script[src*="app.js"]')?.getAttribute("src") || "").split("v=")[1];
      const nueva = ((await (await fetch("/", {cache: "no-store"})).text()).match(/app\.js\?v=([a-z0-9]+)/) || [])[1];
      if (mia && nueva && mia !== nueva) {
        if (document.querySelector(".ed-cols, textarea.yaml, dialog[open]")) aviso("Hay una versión nueva de IALABHOME: recarga la página cuando acabes", true);
        else { location.reload(); return; }
      }
    } catch (_) {}
    Object.assign(E, await (await fetch("/api/estados")).json());
    if (vistaActual !== -4) pintarVista();      // Pulso no se repinta: perdería su historial
  };
}

(async function inicio() {
  PANEL = await (await fetch("/api/panel")).json();
  Object.assign(E, await (await fetch("/api/estados")).json());
  pintarPestanas(); pintarVista(); if (!location.search.includes("captura")) escuchar(); sistema();
  setInterval(sistema, 5000);
  if (location.hash === "#plano-nuevo") abrirPlanoDesdeAjustes();
})();

// Ajustes → «Plano de la casa»: si ya hay plano, se abre para dibujar sus habitaciones; si no, se hace en una página «Plano» nueva
function abrirPlanoDesdeAjustes() {
  history.replaceState(null, "", location.pathname + location.search);
  if (typeof entrarEdicion !== "function") return;
  const i = PANEL.views.findIndex(v => (v.cards || []).some(c => c.type === "picture-elements"));
  if (i >= 0) {
    vistaActual = i; pintarPestanas(); pintarVista(); entrarEdicion();
    abrirPanel(PANEL.views[i].cards.findIndex(c => c.type === "picture-elements"));
    return;
  }
  entrarEdicion();
  const ya = PANEL.views.findIndex(v => /^plano$/i.test(String(v.path || v.title || "").trim()));   // la página «Plano» vacía se aprovecha
  if (ya < 0) PANEL.views.push({title: "Plano", path: "plano", cards: []});
  vistaActual = ya >= 0 ? ya : PANEL.views.length - 1; cambiado(); pintarPestanas();
  if (typeof nuevoPlano === "function" && typeof abrirCreadorPlano === "function") nuevoPlano();
  else { PANEL.views[vistaActual].cards.push({type: "picture-elements", title: "Plano", image: "", elements: []}); cambiado(); abrirPanel(0); }
}

// Zigbee2MQTT (8099) vive en el mismo PC: dentro de casa se abre directo (emparejar, actualizar…).
(() => {
  const z = document.getElementById("l-zigbee");
  if (z) z.href = `http://${location.hostname}:8099/`;
})();


// ---------- editor de autos con menús: cada cosa con su desplegable, sin escribir textos raros
async function editarAuto(id, texto, escrita) {
  let j = null;
  try { j = await postJ("/api/autos/a_cfg", {texto}); } catch (_) {}
  if (j?.ok) editarAutoMenus(id, j.cfg, escrita); else editarAutoTexto(id, texto, escrita);
}

const ED_SERV = {turn_on: "Encender", turn_off: "Apagar", toggle: "Cambiar (si está encendido lo apaga)", open_cover: "Abrir",
  close_cover: "Cerrar", stop_cover: "Parar", set_cover_position: "Poner en una posición", set_temperature: "Poner temperatura",
  set_hvac_mode: "Poner modo", set_fan_mode: "Poner ventilador", select_option: "Elegir opción", set_value: "Poner valor", press: "Pulsar"};
const ED_SERV_DOM = {light: ["turn_on", "turn_off", "toggle"], switch: ["turn_on", "turn_off", "toggle"], fan: ["turn_on", "turn_off", "toggle"],
  input_boolean: ["turn_on", "turn_off", "toggle"], cover: ["open_cover", "close_cover", "stop_cover", "set_cover_position"],
  climate: ["turn_on", "turn_off", "set_hvac_mode", "set_temperature", "set_fan_mode"], select: ["select_option"],
  input_select: ["select_option"], number: ["set_value"], input_number: ["set_value"], button: ["press"], script: ["turn_on"],
  scene: ["turn_on"], media_player: ["turn_on", "turn_off"], automation: ["turn_on", "turn_off", "toggle"]};
const ED_CAMPO = {set_cover_position: ["position", "Posición (0 cerrada, 100 abierta)", "number"], set_temperature: ["temperature", "Grados", "number"],
  set_hvac_mode: ["hvac_mode", "Modo", "modo"], set_fan_mode: ["fan_mode", "Ventilador", "ventilador"], select_option: ["option", "Opción", "opcion"],
  set_value: ["value", "Valor", "number"]};
const ED_MODOS = [["cool", "Frío"], ["heat", "Calor"], ["auto", "Automático"], ["dry", "Deshumidificar"], ["fan_only", "Solo ventilador"], ["off", "Apagado"]];
const ED_VENT = [["auto", "Automático"], ["low", "Bajo"], ["medium", "Medio"], ["high", "Alto"]];
const ED_DIAS = [["mon", "L"], ["tue", "M"], ["wed", "X"], ["thu", "J"], ["fri", "V"], ["sat", "S"], ["sun", "D"]];

const edLista = v => v == null || v === "" ? [] : Array.isArray(v) ? v : [v];
const edTxt = v => v === true ? "on" : v === false ? "off" : v == null ? "" : String(v);
function edDur(v) {
  if (v == null || v === "") return [0, 0, 0];
  if (typeof v === "number") return [Math.floor(v / 3600), Math.floor(v % 3600 / 60), v % 60];
  if (typeof v === "object") return [+v.hours || 0, +v.minutes || 0, +v.seconds || 0];
  const p = String(v).split(":").map(Number); while (p.length < 3) p.unshift(0); return p.map(x => x || 0);
}
const edHora = v => typeof v === "number" ? `${String(Math.floor(v / 3600)).padStart(2, "0")}:${String(Math.floor(v % 3600 / 60)).padStart(2, "0")}` : String(v || "").slice(0, 5);
const edSin = (o, ...k) => { const c = {...(o || {})}; for (const x of k) delete c[x]; return c; };

function edInp(valor, tipo = "text", ph = "") { const i = el("input"); i.type = tipo; i.value = valor ?? ""; if (ph) i.placeholder = ph; return i; }
function edSel(opciones, valor) {
  const s = el("select");
  const ops = [...opciones];
  if (valor != null && valor !== "" && !ops.some(o => o[0] === valor)) ops.push([valor, valor]);
  for (const [v, t] of ops) { const o = document.createElement("option"); o.value = v; o.textContent = t; s.append(o); }
  s.value = valor ?? ops[0]?.[0] ?? ""; return s;
}
function edCampo(etq, ...nodos) { const c = el("div", "ed-campo"); c.append(el("span", "", esc(etq)), ...nodos); return c; }
// el aparato se ve por su nombre; si dos se llaman igual, con su ID detrás para distinguirlos
const ED_TXT = {}, ED_ID = {};
// Cambiar un aparato averiado por otro: el nuevo ocupa su sitio en panel, autos, scripts y ajustes.
function cambiarAparato(viejo) {
  const caja = el("div", "cambiar-aparato");
  const dom = viejo.split(".")[0];
  caja.append(el("h3", "", "Cambiar por otro aparato"),
    el("p", "d", "Elige el aparato nuevo. Antes de cambiar nada verás dónde se usa el viejo."));
  // Se puede elegir CUALQUIER aparato de la casa, del tipo que sea; se busca por nombre o por ID
  let nuevo = "";
  const sel = typeof selectorAparato === "function"
    ? selectorAparato("", null, id => { nuevo = id; if (id) ver.click(); }, "Escribe el nombre o el ID del aparato nuevo y elígelo")
    : null;
  const inp = sel ? sel.querySelector("input") : el("input");
  if (!sel) { inp.placeholder = "Escribe el ID del aparato nuevo"; inp.style.cssText = "width:100%;margin:6px 0"; }
  const ver = el("button", "btn", "Ver qué cambia");
  const res = el("div");
  caja.append(sel || inp, ver, res);
  ver.onclick = async () => {
    const v = inp.value.trim();
    if (/^[a-z_]+\.[a-z0-9_]+$/.test(v)) nuevo = v;
    if (!nuevo) { res.textContent = ""; res.append(el("p", "msg mal", "Elige el aparato nuevo de la lista (escribe su nombre)")); return; }
    res.textContent = "Mirando…";
    const j = await postJ("/api/cambiar/ver", {viejo, nuevo});
    res.textContent = "";
    if (!j?.ok) { res.append(el("p", "msg mal", esc(j?.error || "No se pudo"))); return; }
    const ul = el("ul");
    for (const p of j.pares) {
      const donde = [p.panel ? `panel (${p.panel})` : "", p.autos.length ? "autos: " + p.autos.map(esc).join(", ") : "",
        p.scripts.length ? "scripts: " + p.scripts.map(esc).join(", ") : "", p.ajustes.length ? "ajustes: " + p.ajustes.map(esc).join(", ") : ""]
        .filter(Boolean).join(" · ") || "no se usa en ningún sitio";
      ul.append(el("li", "", `<b>${esc(p.nombre_viejo)}</b> → <b>${esc(p.nombre_nuevo)}</b><br><small>${donde}</small>`));
    }
    if (nuevo.split(".")[0] !== dom) res.append(el("p", "msg mal", "Ojo: no son del mismo tipo. Lo que le mande órdenes al viejo (encender, abrir…) puede no valer para el nuevo."));
    res.append(el("p", "", "Esto pasará al nuevo:"), ul);
    if (j.sin_pareja.length) res.append(el("p", "d", "Sin pareja en el nuevo (se quedan como están): " + j.sin_pareja.map(x => esc(x.nombre)).join(", ")));
    res.append(el("p", "d", `El nuevo se quedará el nombre «${esc(j.pares[0].nombre_viejo)}» y el viejo pasará a «${esc(j.pares[0].nombre_viejo)} (viejo)». Antes se hace una copia de seguridad.`));
    const ok = el("button", "btn primario", "Guardar el cambio");
    ok.onclick = async () => {
      if (!confirm(`¿Cambiar «${j.pares[0].nombre_viejo}» por «${j.pares[0].nombre_nuevo}» en todos esos sitios?`)) return;
      ok.disabled = true;
      const h = await postJ("/api/cambiar/hacer", {viejo, nuevo});
      if (!h?.ok) { ok.disabled = false; aviso(h?.error || "No se pudo"); return; }
      res.textContent = "";
      const ul2 = el("ul"); for (const t of h.hecho) ul2.append(el("li", "", esc(t)));
      res.append(el("p", "msg bien", "Hecho:"), ul2);
      try { PANEL = await (await fetch("/api/panel")).json(); Object.assign(E, await (await fetch("/api/estados")).json()); } catch (_) {}
      pintarVista();
    };
    res.append(ok);
  };
  return caja;
}

function edListaEntidades() {
  document.getElementById("dl-entidades")?.remove();
  const d = document.createElement("datalist"); d.id = "dl-entidades";
  const cuenta = {};
  for (const [, e] of Object.entries(E)) { const k = (e.nombre || "").toLowerCase(); cuenta[k] = (cuenta[k] || 0) + 1; }
  for (const k in ED_TXT) delete ED_TXT[k]; for (const k in ED_ID) delete ED_ID[k];
  for (const [id, e] of Object.entries(E).sort((a, b) => (a[1].nombre || a[0]).localeCompare(b[1].nombre || b[0]))) {
    const n = e.nombre || id, t = cuenta[n.toLowerCase()] > 1 || !e.nombre ? `${n} (${id})` : n;
    ED_TXT[id] = t; ED_ID[t.toLowerCase()] = id;
    const o = document.createElement("option"); o.value = t; d.append(o);
  }
  document.body.append(d);
}
const edAId = v => { v = String(v || "").trim(); return ED_ID[v.toLowerCase()] || (v.match(/\(([a-z_]+\.[^)]+)\)$/) || [])[1] || v; };
function edEstados(eid) {   // lo que puede valer un aparato, para el desplegable de «pasa a»
  const e = E[eid]; const dom = (eid || "").split(".")[0]; const a = e?.attrs || {};
  let v = a.options || a.hvac_modes ||
    (dom === "cover" ? ["open", "closed", "opening", "closing"] : ["light", "switch", "binary_sensor", "fan", "input_boolean", "automation"].includes(dom) ? ["on", "off"] : []);
  const cl = a.device_class || "";
  const bin = {door: ["abierta", "cerrada"], window: ["abierta", "cerrada"], garage_door: ["abierta", "cerrada"], opening: ["abierto", "cerrado"],
    motion: ["detecta movimiento", "sin movimiento"], occupancy: ["hay alguien", "no hay nadie"], presence: ["hay alguien", "no hay nadie"],
    moisture: ["detecta agua", "seco"], smoke: ["detecta humo", "sin humo"], gas: ["detecta gas", "sin gas"], vibration: ["vibra", "quieto"]}[cl]
    || (dom === "binary_sensor" ? ["sí (activo)", "no"] : ["encendido", "apagado"]);
  const nombres = {on: bin[0], off: bin[1],
    open: "abierta", closed: "cerrada", opening: "abriéndose", closing: "cerrándose"};
  return v.map(x => [String(x), nombres[x] || String(x)]);
}
function edAparato(valor, alCambiar) {
  const i = edInp(valor ? (ED_TXT[valor] || valor) : "", "text", "Escribe el nombre del aparato y elígelo"); i.setAttribute("list", "dl-entidades"); i.className = "ed-ent";
  const n = el("small", "ed-nom");
  const pon = () => {
    const id = edAId(i.value), e = E[id];
    n.textContent = e ? `Ahora: ${(edEstados(id).find(x => x[0] === String(e.estado)) || [0, e.estado])[1]}${e.attrs?.unit_of_measurement ? " " + e.attrs.unit_of_measurement : ""}` : i.value ? "No lo encuentro: elige uno de la lista" : "";
    n.classList.toggle("falta", !!i.value && !e);
  };
  i.oninput = () => { pon(); alCambiar && alCambiar(); };
  pon();
  const w = el("div", "ed-entw"); w.append(i, n); w.input = i; return w;
}
function edAparatos(valores, alCambiar) {
  const w = el("div", "ed-multi"), filas = [];
  const mas = el("button", "btn ed-mas", "＋ otro aparato"); mas.type = "button";
  const add = v => {
    const a = edAparato(v, alCambiar), q = el("button", "btn ico-btn", mdi("close")), f = el("div", "ed-multi-fila");
    q.type = "button"; q.title = "Quitar este aparato";
    q.onclick = () => { if (filas.length > 1) { filas.splice(filas.indexOf(a), 1); f.remove(); alCambiar && alCambiar(); } };
    f.append(a, q); filas.push(a); w.insertBefore(f, mas);
  };
  w.append(mas); mas.onclick = () => add("");
  for (const v of (valores.length ? valores : [""])) add(v);
  w.valor = () => filas.map(f => edAId(f.input.value)).filter(Boolean);
  return w;
}
function edDuracion(v, etq = "Durante (si no, déjalo a 0)") {
  const [h, m, s] = edDur(v);
  const ih = edInp(h, "number"), im = edInp(m, "number"), is = edInp(s, "number");
  for (const x of [ih, im, is]) { x.min = 0; x.className = "ed-num"; }
  const fila = el("div", "ed-dur"); fila.append(ih, el("span", "", "h"), im, el("span", "", "min"), is, el("span", "", "s"));
  const c = edCampo(etq, fila);
  c.valor = () => { const d = [+ih.value || 0, +im.value || 0, +is.value || 0]; return d.some(Boolean) ? {hours: d[0], minutes: d[1], seconds: d[2]} : undefined; };
  return c;
}
function edEstadoInput(eidDe, valor, ph) {   // desplegable con lo que puede valer el aparato (o texto si no se sabe)
  const w = el("span", "ed-estado"); let actual = edTxt(valor), campo = null;
  w.refrescar = () => {
    if (campo) actual = campo.value;
    const ops = edEstados(eidDe());
    campo = ops.length ? edSel([["", ph], ...ops], actual) : edInp(actual, "text", ph);
    w.innerHTML = ""; w.append(campo);
  };
  w.valor = () => (campo?.value || "").trim();
  w.refrescar(); return w;
}
const edPon = (o, k, v) => { if (v === undefined || v === "" || (Array.isArray(v) && !v.length)) delete o[k]; else o[k] = v; return o; };
const edNumero = v => v === "" || v == null ? undefined : (isNaN(+v) ? v : +v);

function edOtro(item) {
  const a = el("textarea", "ed-otro"); a.value = JSON.stringify(item ?? {}, null, 1); a.spellcheck = false;
  const err = el("small", "falta"), n = el("div");
  n.append(el("small", "", "Esto aún no tiene menús: está escrito tal cual. Puedes dejarlo así."), a, err);
  return {nodo: n, valor: () => {
    try { err.textContent = ""; return JSON.parse(a.value); }
    catch (e) { err.textContent = "Mal escrito: " + e.message; throw new Error("Hay un bloque «Otro» mal escrito"); }
  }};
}

// ---- «Cuándo»
const ED_T = {state: "Un aparato cambia", numeric_state: "Un valor sube o baja de un número", time: "A una hora", sun: "Sale o se pone el sol"};
function edCuerpoCuando(tipo, t) {
  const n = el("div", "ed-cuerpo"), base = edSin(t, "platform", "trigger", "entity_id", "from", "to", "for", "above", "below", "at", "event", "offset");
  if (tipo === "state" || tipo === "numeric_state") {
    let desde, hasta, mas, menos;
    const ents = edAparatos(edLista(t.entity_id), () => { desde?.refrescar(); hasta?.refrescar(); });
    n.append(edCampo("Aparato", ents));
    if (tipo === "state") {
      desde = edEstadoInput(() => ents.valor()[0], t.from, "(cualquiera)"); hasta = edEstadoInput(() => ents.valor()[0], t.to, "(cualquiera)");
      n.append(edCampo("Pasa de (opcional)", desde), edCampo("A", hasta));
    } else {
      mas = edInp(t.above, "number", "—"); menos = edInp(t.below, "number", "—");
      n.append(edCampo("Sube de", mas), edCampo("Baja de", menos));
    }
    const dur = edDuracion(t.for, "Durante al menos (si no, déjalo a 0)"); n.append(dur);
    return {nodo: n, valor: () => {
      const e = ents.valor(); if (!e.length) throw new Error("En «Cuándo» falta elegir el aparato");
      const o = {...base, trigger: tipo, entity_id: e.length === 1 ? e[0] : e};
      if (tipo === "state") { edPon(o, "from", desde.valor()); edPon(o, "to", hasta.valor()); }
      else { edPon(o, "above", edNumero(mas.value)); edPon(o, "below", edNumero(menos.value)); }
      return edPon(o, "for", dur.valor());
    }};
  }
  if (tipo === "time") {
    const h = edInp(edHora(t.at), "time"); n.append(edCampo("Hora", h));
    return {nodo: n, valor: () => { if (!h.value) throw new Error("En «Cuándo» falta la hora"); return {...base, trigger: "time", at: h.value + ":00"}; }};
  }
  // sol
  const ev = edSel([["sunset", "Se pone el sol"], ["sunrise", "Sale el sol"]], t.event || "sunset");
  const [oh, om] = edDur(String(t.offset || "0").replace("-", "")), signo = String(t.offset || "").startsWith("-") ? -1 : 1;
  const mins = edInp(signo * (oh * 60 + om) || 0, "number"); mins.className = "ed-num";
  const cm = edCampo("Minutos de margen (negativo = antes, positivo = después)", mins);
  n.append(edCampo("Cuando", ev), cm);
  return {nodo: n, valor: () => {
    const m = +mins.value || 0, a = Math.abs(m);
    const o = {...base, trigger: "sun", event: ev.value};
    return edPon(o, "offset", m ? `${m < 0 ? "-" : ""}${String(Math.floor(a / 60)).padStart(2, "0")}:${String(a % 60).padStart(2, "0")}:00` : undefined);
  }};
}

// ---- «Solo si»
const ED_C = {state: "Un aparato está en…", numeric_state: "Un valor está por encima o debajo de…", time: "Entre unas horas o días"};
function edCuerpoSi(tipo, c) {
  const n = el("div", "ed-cuerpo"), base = edSin(c, "condition", "entity_id", "state", "above", "below", "after", "before", "weekday", "for");
  if (tipo === "state" || tipo === "numeric_state") {
    let est_, mas, menos;
    const ents = edAparatos(edLista(c.entity_id), () => est_?.refrescar());
    n.append(edCampo("Aparato", ents));
    if (tipo === "state") { est_ = edEstadoInput(() => ents.valor()[0], edLista(c.state)[0], "(elige)"); n.append(edCampo("Está en", est_)); }
    else { mas = edInp(c.above, "number", "—"); menos = edInp(c.below, "number", "—"); n.append(edCampo("Por encima de", mas), edCampo("Por debajo de", menos)); }
    return {nodo: n, valor: () => {
      const e = ents.valor(); if (!e.length) throw new Error("En «Solo si» falta elegir el aparato");
      const o = {...base, condition: tipo, entity_id: e.length === 1 ? e[0] : e};
      if (tipo === "state") { if (!est_.valor()) throw new Error("En «Solo si» falta en qué tiene que estar"); o.state = est_.valor(); }
      else { edPon(o, "above", edNumero(mas.value)); edPon(o, "below", edNumero(menos.value)); }
      return o;
    }};
  }
  const tras = edInp(edHora(c.after), "time"), antes = edInp(edHora(c.before), "time");
  const dias = el("div", "ed-dias"), marcados = edLista(c.weekday);
  const cajas = ED_DIAS.map(([v, t]) => { const l = el("label"), x = edInp("", "checkbox"); x.checked = marcados.includes(v); l.append(x, t); dias.append(l); return [v, x]; });
  n.append(edCampo("Desde las (opcional)", tras), edCampo("Hasta las (opcional)", antes), edCampo("Solo estos días (ninguno = todos)", dias));
  return {nodo: n, valor: () => {
    const o = {...base, condition: "time"};
    edPon(o, "after", tras.value ? tras.value + ":00" : ""); edPon(o, "before", antes.value ? antes.value + ":00" : "");
    return edPon(o, "weekday", cajas.filter(([, x]) => x.checked).map(([v]) => v));
  }};
}

// ---- «Entonces»
const ED_A = {servicio: "Manejar un aparato", delay: "Esperar un rato", telegram: "Mandar un mensaje por Telegram", alexa: "Que hable Alexa"};
function edTipoAccion(a) {
  if ("delay" in a) return "delay";
  if (a.target?.device_id || a.target?.area_id || a.device_id) return "otro";   // por número de aparato o zona: tal cual
  const s = a.action || a.service || "";
  if (s === "telegram_bot.send_message") return "telegram";
  if (s.startsWith("notify.alexa_media")) return "alexa";
  if (s.includes(".") && s.split(".")[1] in ED_SERV) return "servicio";
  return Object.keys(a).length ? "otro" : "servicio";
}
function edCuerpoEntonces(tipo, a) {
  const n = el("div", "ed-cuerpo"), datos = a.data || {};
  if (tipo === "delay") {
    const d = edDuracion(a.delay, "Cuánto"); n.append(d);
    return {nodo: n, valor: () => { const v = d.valor(); if (!v) throw new Error("En «Esperar» pon cuánto tiempo"); return {...edSin(a, "delay"), delay: v}; }};
  }
  if (tipo === "telegram") {
    const m = el("textarea", "ed-msg"); m.value = datos.message || ""; const ti = edInp(datos.title || "", "text", "opcional");
    n.append(edCampo("Mensaje", m), edCampo("Título", ti));
    return {nodo: n, valor: () => {
      if (!m.value.trim()) throw new Error("Falta el mensaje de Telegram");
      return {...edSin(a, "service", "action", "data"), action: "telegram_bot.send_message", data: edPon({...datos, message: m.value}, "title", ti.value.trim())};
    }};
  }
  if (tipo === "alexa") {
    const m = el("textarea", "ed-msg"); m.value = datos.message || "";
    const quiere = edLista(datos.target).map(x => String(x).replace(/^media_player\./, "").toLowerCase().replace(/[^a-z0-9]+/g, "_"));
    const ecos = Object.entries(E).filter(([id, e]) => id.startsWith("media_player.") && e.fuente === "alexa" && e.estado !== "unavailable");
    const caja = el("div", "ed-ecos");
    const marcas = ecos.map(([id, e]) => {
      const l = el("label"), x = edInp("", "checkbox");
      x.checked = quiere.includes(id.split(".")[1]) || quiere.includes((e.nombre || "").toLowerCase().replace(/[^a-z0-9]+/g, "_"));
      l.append(x, " " + (e.nombre || id)); caja.append(l); return [id, x];
    });
    const como = edSel([["tts", "Decirlo"], ["announce", "Anuncio (con sonido antes)"]], (datos.data || {}).type || "tts");
    n.append(edCampo("Qué dice", m), edCampo("En qué Echo", caja), edCampo("Cómo", como));
    return {nodo: n, valor: () => {
      const t = marcas.filter(([, x]) => x.checked).map(([id]) => id);
      if (!m.value.trim()) throw new Error("Falta lo que tiene que decir Alexa");
      if (!t.length) throw new Error("Elige al menos un Echo");
      return {...edSin(a, "service", "action", "data"), action: "notify.alexa_media",
        data: {...edSin(datos, "message", "target", "data"), message: m.value, target: t, data: {...(datos.data || {}), type: como.value}}};
    }};
  }
  // manejar un aparato
  const srvViejo = (a.action || a.service || "").split(".")[1] || "turn_on";
  const ents0 = edLista(a.target?.entity_id ?? a.entity_id ?? datos.entity_id);
  let srv, extraW = el("div"), extra = null, brillo = null;
  const pintaExtra = () => {
    extraW.innerHTML = ""; extra = null; brillo = null;
    const c = ED_CAMPO[srv.value], dom = (ents.valor()[0] || "").split(".")[0];
    if (c) {
      const [k, etq, tipoC] = c, v = datos[k];
      if (tipoC === "modo") extra = edSel(ED_MODOS, v || "cool");
      else if (tipoC === "ventilador") extra = edSel(ED_VENT, v || "auto");
      else if (tipoC === "opcion") extra = edSel((E[ents.valor()[0]]?.attrs?.options || []).map(x => [x, x]), v);
      else extra = edInp(v, "number");
      extraW.append(edCampo(etq, extra));
    } else if (srv.value === "turn_on" && dom === "light") {
      brillo = edInp(datos.brightness_pct ?? "", "number", "como estaba"); brillo.min = 1; brillo.max = 100;
      extraW.append(edCampo("Brillo % (opcional)", brillo));
    }
  };
  const pintaSrv = () => {
    const dom = (ents.valor()[0] || "").split(".")[0];
    const ops = (ED_SERV_DOM[dom] || ["turn_on", "turn_off", "toggle"]).map(x => [x, ED_SERV[x]]);
    const nuevo = edSel(ops, ops.some(o => o[0] === (srv?.value || srvViejo)) ? (srv?.value || srvViejo) : ops[0][0]);
    nuevo.onchange = pintaExtra;
    if (srv) srv.replaceWith(nuevo); srv = nuevo; pintaExtra();
  };
  const ents = edAparatos(ents0, pintaSrv);
  n.append(edCampo("Aparato", ents));
  srv = null; const lugar = edCampo("Qué hacer", el("span")); n.append(lugar, extraW);
  pintaSrv(); lugar.lastChild.replaceWith(srv);
  return {nodo: n, valor: () => {
    const e = ents.valor(); if (!e.length) throw new Error("En «Entonces» falta elegir el aparato");
    const dom = e[0].split(".")[0], d = edSin(datos, "entity_id", ...Object.values(ED_CAMPO).map(c => c[0]), "brightness_pct");
    const c = ED_CAMPO[srv.value];
    if (c) { if (extra.value === "") throw new Error(`Falta «${c[1]}»`); d[c[0]] = c[2] === "number" ? +extra.value : extra.value; }
    if (brillo && brillo.value) d.brightness_pct = +brillo.value;
    const o = {...edSin(a, "service", "action", "entity_id", "target", "data"), action: `${dom}.${srv.value}`, target: {entity_id: e.length === 1 ? e[0] : e}};
    return edPon(o, "data", Object.keys(d).length ? d : undefined);
  }};
}

function edSeccion(titulo, ayuda, items, tipos, tipoDe, cuerpoDe, textoNuevo) {
  const sec = el("div", "tarjeta ed-seccion"); sec.append(el("h3", "", esc(titulo)), el("small", "", esc(ayuda)));
  const lista = el("div", "ed-items"), tarjetas = [];
  const add = item => {
    const card = el("div", "ed-item"), cab = el("div", "ed-item-cab");
    let tipo = tipoDe(item); if (!(tipo in tipos)) tipo = "otro";
    const s = edSel([...Object.entries(tipos), ["otro", "Otro (escrito a mano)"]], tipo);
    const q = el("button", "btn ico-btn", mdi("delete-outline")); q.type = "button"; q.title = "Quitar";
    cab.append(s, q); card.append(cab);
    let cuerpo = tipo === "otro" ? edOtro(item) : cuerpoDe(tipo, item); card.append(cuerpo.nodo);
    s.onchange = () => { const nuevo = s.value === "otro" ? edOtro({}) : cuerpoDe(s.value, {}); cuerpo.nodo.replaceWith(nuevo.nodo); cuerpo = nuevo; };
    q.onclick = () => { tarjetas.splice(tarjetas.indexOf(card), 1); card.remove(); };
    card.valor = () => cuerpo.valor();
    tarjetas.push(card); lista.append(card);
  };
  for (const it of items) add(it);
  const mas = el("button", "btn ed-mas", esc(textoNuevo)); mas.type = "button"; mas.onclick = () => add({});
  sec.append(lista, mas);
  sec.valor = () => tarjetas.map(c => c.valor());
  return sec;
}

function editarAutoMenus(id, cfg, escrita) {
  edListaEntidades();
  const main = document.getElementById("tablero");
  main.innerHTML = ""; montadas.length = 0; main.className = "autos-menus"; main.style.height = "";
  const cab = el("div", "tarjeta ed-cab");
  cab.append(el("h2", "", id ? "Editar auto" : "Nueva auto"));
  if (escrita) {
    const ent = el("div", "entendido");
    ent.append(el("h3", "", escrita.completa ? "Esto es lo que he entendido" : "La he entendido a medias: revísala"));
    ent.append(el("pre", "", esc(escrita.explicacion || "")));
    for (const x of [...(escrita.avisos || []), ...(escrita.no_usados || []).map(y => `No he usado: «${y}»`)]) ent.append(el("div", "falta", esc(x)));
    cab.append(ent);
  }
  const nom = edInp(cfg.alias || "", "text", "Por ejemplo: Luz del recibidor por la noche");
  const desc = edInp(cfg.description || "", "text", "opcional");
  const modo = edSel([["single", "Si ya está en marcha, no vuelve a empezar"], ["restart", "Si ya está en marcha, vuelve a empezar"],
    ["queued", "Si ya está en marcha, espera y lo hace después"], ["parallel", "Puede ir varias veces a la vez"]], cfg.mode || "single");
  const fila = el("div", "ed-fila"); fila.append(edCampo("Nombre", nom), edCampo("Para qué es", desc), edCampo("Si salta dos veces seguidas", modo));
  cab.append(fila);
  const cuando = edSeccion("Cuándo", "Lo que hace que salte. Con uno basta.", edLista(cfg.triggers ?? cfg.trigger), ED_T,
    t => t.trigger || t.platform || "state", edCuerpoCuando, "＋ Añadir otro «cuándo»");
  const si = edSeccion("Solo si", "Opcional: tiene que cumplirse todo para que actúe.", edLista(cfg.conditions ?? cfg.condition), ED_C,
    c => c.condition || "state", edCuerpoSi, "＋ Añadir condición");
  const entonces = edSeccion("Entonces", "Lo que hace, por orden.", edLista(cfg.actions ?? cfg.action), ED_A, edTipoAccion, edCuerpoEntonces, "＋ Añadir acción");
  const cols = el("div", "ed-cols"); cols.append(cuando, si, entonces);
  const err = el("div", "falta"); err.setAttribute("role", "alert");
  const res = el("div", "simulada");
  const leer = () => {
    const c = edSin(cfg, "trigger", "condition", "action", "triggers", "conditions", "actions", "alias", "description", "mode");
    if (!nom.value.trim()) throw new Error("Ponle un nombre");
    const o = {...(cfg.id ? {id: cfg.id} : {}), alias: nom.value.trim(), description: desc.value.trim(), ...edSin(c, "id"),
      triggers: cuando.valor(), conditions: si.valor(), actions: entonces.valor(), mode: modo.value};
    if (!o.triggers.length) throw new Error("Falta al menos un «Cuándo»");
    if (!o.actions.length) throw new Error("Falta al menos una acción en «Entonces»");
    return o;
  };
  const g = el("div", "grupo");
  const guardar = el("button", "btn primario", "Guardar"), volver = el("button", "btn", "Volver");
  guardar.onclick = async () => {
    err.textContent = "";
    let o; try { o = leer(); } catch (e) { err.textContent = e.message; return; }
    guardar.disabled = true;
    const j = await postJ("/api/autos/guardar", {id, cfg: o, ...(escrita && !id ? {activa: false} : {})}).catch(e => ({error: e.message}));
    guardar.disabled = false;
    if (j.ok) { aviso("Guardada", true); pintarAutos(); } else err.textContent = j.error || "No se pudo guardar";
  };
  volver.onclick = () => pintarAutos();
  const sim = el("button", "btn", "¿Cuándo habría saltado?");
  sim.onclick = async () => {
    err.textContent = ""; let o; try { o = leer(); } catch (e) { err.textContent = e.message; return; }
    const j = await postJ("/api/autos/a_texto", {cfg: o}); simularAuto({texto: j.texto}, res, sim);
  };
  const texto = el("button", "btn", "Ver como texto");
  texto.title = "Para quien sabe: la misma auto escrita en texto";
  texto.onclick = async () => {
    err.textContent = ""; let o; try { o = leer(); } catch (e) { err.textContent = e.message; return; }
    const j = await postJ("/api/autos/a_texto", {cfg: o}); editarAutoTexto(id, j.texto, escrita);
  };
  g.append(guardar, sim, texto, volver);
  if (id) {
    const borrar = el("button", "btn peligro", "Borrar");
    borrar.onclick = async () => {
      if (!confirm("¿Borrar esta auto? No se puede deshacer.")) return;
      const j = await postJ("/api/autos/borrar", {id});
      if (j.ok) { aviso("Borrada", true); pintarAutos(); } else err.textContent = j.error || "No se pudo borrar";
    };
    g.append(borrar);
  }
  cab.append(g, err);
  main.append(cab, cols, res);
}


// ---------- editor de scripts con menús (lo mismo que «Entonces» de las autos)
async function editarScript(id, texto, escrita) {
  let j = null;
  try { j = await postJ("/api/autos/a_cfg", {texto}); } catch (_) {}
  if (j?.ok) editarScriptMenus(id, j.cfg, escrita); else editarScriptTexto(id, texto, escrita);
}
function editarScriptMenus(id, cfg, escrita) {
  edListaEntidades();
  const main = document.getElementById("tablero");
  main.innerHTML = ""; montadas.length = 0; main.className = "autos-menus"; main.style.height = "";
  const cab = el("div", "tarjeta ed-cab");
  cab.append(el("h2", "", id ? "Editar script" : "Nuevo script"));
  if (escrita) {
    const ent = el("div", "entendido");
    ent.append(el("h3", "", "No lleva «cuándo»: lo guardo como script, que lanzas tú"));
    ent.append(el("pre", "", esc(escrita.explicacion || "")));
    for (const x of [...(escrita.avisos || []), ...(escrita.no_usados || []).map(y => `No he usado: «${y}»`)]) ent.append(el("div", "falta", esc(x)));
    cab.append(ent);
  }
  const nom = edInp(cfg.alias || "", "text", "Por ejemplo: Modo cine");
  const desc = edInp(cfg.description || "", "text", "opcional");
  const modo = edSel([["single", "Si ya está en marcha, no vuelve a empezar"], ["restart", "Si ya está en marcha, vuelve a empezar"],
    ["queued", "Si ya está en marcha, espera y lo hace después"], ["parallel", "Puede ir varias veces a la vez"]], cfg.mode || "single");
  const fila = el("div", "ed-fila"); fila.append(edCampo("Nombre", nom), edCampo("Para qué es", desc), edCampo("Si lo lanzas dos veces seguidas", modo));
  cab.append(fila);
  const pasos = edSeccion("Qué hace", "Los pasos, por orden. Se lanza a mano, desde una auto o por voz.", edLista(cfg.sequence), ED_A,
    edTipoAccion, edCuerpoEntonces, "＋ Añadir paso");
  pasos.classList.add("ed-ancho");
  const err = el("div", "falta"); err.setAttribute("role", "alert");
  const leer = () => {
    if (!nom.value.trim()) throw new Error("Ponle un nombre");
    const o = {...edSin(cfg, "alias", "description", "sequence", "mode"), alias: nom.value.trim(), description: desc.value.trim(),
      sequence: pasos.valor(), mode: modo.value};
    if (!o.sequence.length) throw new Error("Falta al menos un paso");
    return o;
  };
  const g = el("div", "grupo");
  const guardar = el("button", "btn primario", "Guardar"), volver = el("button", "btn", "Volver");
  guardar.onclick = async () => {
    err.textContent = ""; let o; try { o = leer(); } catch (e) { err.textContent = e.message; return; }
    guardar.disabled = true;
    const j = await postJ("/api/scripts/guardar", {id, cfg: o}).catch(e => ({error: e.message}));
    guardar.disabled = false;
    if (j.ok) { aviso("Guardado", true); pintarAutos(); } else err.textContent = j.error || "No se pudo guardar";
  };
  volver.onclick = () => pintarAutos();
  const texto = el("button", "btn", "Ver como texto");
  texto.onclick = async () => {
    err.textContent = ""; let o; try { o = leer(); } catch (e) { err.textContent = e.message; return; }
    const j = await postJ("/api/autos/a_texto", {cfg: o}); editarScriptTexto(id, j.texto, escrita);
  };
  g.append(guardar, texto, volver);
  if (id) {
    const borrar = el("button", "btn peligro", "Borrar");
    borrar.onclick = async () => {
      if (!confirm("¿Borrar este script? No se puede deshacer.")) return;
      const j = await postJ("/api/scripts/borrar", {id});
      if (j.ok) { aviso("Borrado", true); pintarAutos(); } else err.textContent = j.error || "No se pudo borrar";
    };
    g.append(borrar);
  }
  cab.append(g, err);
  main.append(cab, pasos);
}
