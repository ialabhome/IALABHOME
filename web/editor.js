"use strict";
// Editor del panel de IALABHOME: lo que ves es lo que queda.
// Botón EDITAR → cada tarjeta lleva sus botones (editar, mover, duplicar, borrar); el panel lateral
// cambia la tarjeta EN VIVO en la página; en el plano las etiquetas se arrastran con el ratón o el dedo.
// Nada se guarda hasta pulsar «Guardar» (y cada guardado deja copia para «Deshacer»).
// Usa las piezas de app.js: PANEL, vistaActual, montadas, pintarVista, pintarPestanas, el, esc, est, E, aviso, mdi, icono.

const EDITOR = {on: false, original: null, sucio: false, abierta: -1, vistaPanel: -1};
const TIPOS = {
  entities: "Lista de aparatos", entity: "Un aparato", thermostat: "Aire / termostato", gauge: "Medidor",
  "custom:mini-graph-card": "Gráfica", "weather-forecast": "Tiempo", "media-control": "Echo / altavoz", markdown: "Texto",
};
// qué aparatos tienen sentido en cada tipo (vacío = todos)
const DOMINIOS = {thermostat: ["climate"], "weather-forecast": ["weather"], "media-control": ["media_player"],
  gauge: ["sensor"], "custom:mini-graph-card": ["sensor"]};
let antesDeAbrir = null;   // la tarjeta como estaba al abrir el panel (para «Cancelar»)
const TITULO_NUEVA = "Nueva tarjeta";
const copia = x => JSON.parse(JSON.stringify(x));
const vistaEd = () => vistaActual >= 0 ? PANEL.views[vistaActual] : vistaPropia();      // las páginas propias también llevan tarjetas (todo.js)
const vistaDelPanel = () => EDITOR.vistaPanel >= 0 ? PANEL.views[EDITOR.vistaPanel] : vistaPropia(false, EDITOR.clavePanel);
const repintaVista = () => (vistaActual < 0 && typeof todoAplicar === "function") ? todoAplicar(true) : pintarVista();
const nombreDe = id => est(id)?.nombre || id;
const tituloDe = c => c.title || c.name || TIPOS[c.type] || c.type;
const LISTA = new Set(["entities", "custom:mini-graph-card"]);
const UNO = new Set(["entity", "thermostat", "gauge", "weather-forecast", "media-control"]);

// ---------- entrar / salir
function entrarEdicion() {
  EDITOR.on = true; EDITOR.original = copia(PANEL); EDITOR.sucio = false;
  document.body.classList.add("editando");
  pintarBarra(); pintarVista();
}
async function irA3D(c) {
  const url = ajustes3D(c);
  if (EDITOR.on) { await salirEdicion(); if (EDITOR.on) return; }                 // con cambios sin guardar, primero pregunta
  location.href = url;
}
async function salirEdicion() {
  // con cambios sin guardar se pregunta si guardarlos: salir nunca los tira sin decirlo
  if (EDITOR.sucio) {
    if (confirm("Hay cambios sin guardar.\n\nAceptar: guardarlos y salir.\nCancelar: salir sin guardarlos.")) {
      await guardar();
      if (EDITOR.sucio) return;                  // no se pudo guardar: se queda en el editor, con sus cambios
    } else PANEL = copia(EDITOR.original);
  }
  EDITOR.on = false; EDITOR.sucio = false; EDITOR.abierta = -1; antesDeAbrir = null;
  document.getElementById("ed-panel")?.remove(); document.body.classList.remove("ed-con-panel");
  document.getElementById("ed-pestanas")?.remove();
  if (vistaActual >= 0 && !PANEL.views[vistaActual]) vistaActual = 0;
  document.body.classList.remove("editando");
  document.getElementById("ed-barra")?.remove();
  pintarPestanas(); pintarVista();
}
function cambiado(repintar = true) {
  EDITOR.sucio = true;
  pintarBarra();
  if (repintar) repintaVista();
}

// ---------- barra de arriba
function pintarBarra() {
  let b = document.getElementById("ed-barra");
  if (!b) { b = el("div", "ed-barra"); b.id = "ed-barra"; document.querySelector("header").after(b); }
  b.innerHTML = "";
  b.append(el("b", "", "✏️ Editando"),
    el("span", "ed-estado" + (EDITOR.sucio ? " sucio" : ""), EDITOR.sucio ? "cambios sin guardar" : "sin cambios"));
  const boton = (txt, tit, fn, cls = "") => { const x = el("button", "btn " + cls, txt); x.title = tit; x.onclick = fn; b.append(x); return x; };
  boton("+ Tarjeta", "Añadir una tarjeta a esta pestaña", nuevaTarjeta);
  if (typeof abrirCreadorPlano === "function") boton("+ Plano", "Crear el plano de la casa a partir de una foto", nuevoPlano);
  boton("Pestañas", "Añadir, renombrar, mover o borrar pestañas", editarPestanas);
  boton("🎨 Colores", "Colores, redondeo y tamaño de toda la web", editarAspecto);
  if (typeof editarDistribucion === "function") boton("▦ Distribución", "Dónde va el menú y cómo se colocan las tarjetas", editarDistribucion);
  if (typeof editarMedidores === "function") boton("◔ Medidores", "Cómo se ven los relojes de los aires y de los consumos", editarMedidores);
  boton("Modo bruto", "Ver y cambiar el panel entero como texto", editarEnBruto);
  boton("Deshacer guardado", "Volver al panel de antes del último «Guardar»", deshacerGuardado);
  boton("Salir", "Salir del modo editar", salirEdicion);
  const g = boton("Guardar", "Guardar el panel (queda copia del anterior)", guardar, "primario");
  g.disabled = !EDITOR.sucio;
}

async function guardar() {
  try {
    const j = await (await fetch("/api/panel/guardar", {method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({panel: PANEL})})).json();
    if (!j.ok) return aviso(j.error || "No se pudo guardar");
    EDITOR.original = copia(PANEL); EDITOR.sucio = false; pintarBarra();
    aviso("Guardado ✔", true);
  } catch (e) { aviso("Sin conexión con IALABHOME: no se ha guardado"); }
}
// El panel entero como texto, para quien quiere copiar, pegar o retocar a mano.
// «Aplicar» lo deja en pantalla sin guardar: se guarda con «Guardar», que deja copia del anterior.
function editarEnBruto() {
  cerrarPanel(true);
  const d = el("dialog", "ed-bruto"); d.setAttribute("aria-label", "El panel entero como texto");
  const cab = el("div", "ed-cab", "<b>Modo bruto</b> <small>el panel entero como texto</small>");
  const ta = el("textarea"); ta.spellcheck = false; ta.value = JSON.stringify(PANEL, null, 1);
  const error = el("p", "ed-bruto-error"); error.setAttribute("aria-live", "polite");
  const pie = el("div", "ed-bruto-pie");
  const cancelar = el("button", "btn", "Cancelar"), aplicar = el("button", "btn primario", "Aplicar");
  cancelar.onclick = () => d.close();
  aplicar.onclick = () => {
    let nuevo;
    try { nuevo = JSON.parse(ta.value); }
    catch (e) { error.textContent = "El texto no vale: " + e.message; return; }
    const falla = panelMalHecho(nuevo);
    if (falla) { error.textContent = "El texto no vale: " + falla; return; }
    PANEL = nuevo;
    if (vistaActual >= 0 && !PANEL.views[vistaActual]) vistaActual = 0;
    d.close(); cambiado(false); pintarPestanas(); pintarVista();
    aviso("Aplicado: mira cómo queda y pulsa «Guardar»", true);
  };
  pie.append(error, cancelar, aplicar);
  d.append(cab, ta, pie);
  d.onclose = () => d.remove();
  document.body.append(d); d.showModal(); ta.focus(); ta.setSelectionRange(0, 0); ta.scrollTop = 0;
}
function panelMalHecho(p) {
  if (!p || typeof p !== "object" || !Array.isArray(p.views) || !p.views.length) return "falta la lista de pestañas («views»)";
  for (const [i, v] of p.views.entries()) {
    if (!v || typeof v !== "object") return `la pestaña ${i + 1} no es una pestaña`;
    if (v.cards !== undefined && !Array.isArray(v.cards)) return `en la pestaña ${i + 1}, «cards» debe ser una lista`;
    for (const [j, c] of (v.cards || []).entries())
      if (!c || typeof c.type !== "string") return `en la pestaña ${i + 1}, a la tarjeta ${j + 1} le falta «type»`;
  }
  return "";
}

async function deshacerGuardado() {
  if (EDITOR.sucio && !confirm("Se perderán los cambios sin guardar. ¿Seguir?")) return;
  if (!confirm("¿Volver al panel de antes del último guardado?")) return;
  const j = await (await fetch("/api/panel/deshacer", {method: "POST", headers: {"Content-Type": "application/json"}, body: "{}"})).json();
  if (!j.ok) return aviso(j.error || "No se pudo");
  PANEL = await (await fetch("/api/panel")).json();
  EDITOR.original = copia(PANEL); EDITOR.sucio = false;
  if (vistaActual >= 0 && !PANEL.views[vistaActual]) vistaActual = 0;
  cerrarPanel(false); pintarBarra(); pintarPestanas(); pintarVista();
  aviso(`Deshecho ✔ (quedan ${j.copias} copias)`, true);
}
window.addEventListener("beforeunload", ev => { if (EDITOR.on && EDITOR.sucio) { ev.preventDefault(); ev.returnValue = ""; } });

// ---------- botones sobre cada tarjeta (los pone pintarVista al acabar)
function editorDecorar() {
  if (!EDITOR.on || vistaActual < 0) return;
  const v = vistaEd(); if (!v) return;
  if (EDITOR.abierta >= 0 && EDITOR.vistaPanel !== vistaActual) { EDITOR.abierta = -1; antesDeAbrir = null; document.getElementById("ed-panel")?.remove(); document.body.classList.remove("ed-con-panel"); }
  v.cards = v.cards || [];
  montadas.slice(0, v.cards.length).forEach((m, i) => {
    const nodo = m.el;
    nodo.classList.add("ed-tarjeta");
    if (i === EDITOR.abierta) nodo.classList.add("ed-abierta");
    const bar = el("div", "ed-botones");
    bar.append(el("span", "ed-tipo", esc(TIPOS[m.cfg.type] || (m.cfg.type === "picture-elements" ? "Plano" : m.cfg.type))));
    for (const [txt, tit, fn] of [["✎", "Editar", () => (ajustes3D(m.cfg) ? irA3D(m.cfg) : abrirPanel(i))], ["▲", "Subir", () => mover(i, -1)], ["▼", "Bajar", () => mover(i, 1)],
                                  ["⧉", "Duplicar", () => duplicar(i)], ["🗑", "Borrar", () => borrar(i)]]) {
      const b = el("button", "btn", txt); b.title = tit; b.setAttribute("aria-label", `${tit} «${tituloDe(m.cfg)}»`);
      b.onclick = ev => { ev.stopPropagation(); fn(); }; bar.append(b);
    }
    nodo.prepend(bar);
    if (ajustes3D(m.cfg)) return;
    if (m.cfg.type === "picture-elements") { planoArrastrable(nodo, m.cfg); if (typeof pvArrastrable === "function") pvArrastrable(nodo, m.cfg); return; }
    // arrastrar la tarjeta entera para cambiarla de sitio (en PC; en la tablet, ▲ ▼)
    nodo.draggable = true;
    nodo.addEventListener("dragstart", ev => { ev.dataTransfer.setData("text/plain", String(i)); nodo.classList.add("arrastrando"); });
    nodo.addEventListener("dragend", () => nodo.classList.remove("arrastrando"));
    nodo.addEventListener("dragover", ev => { ev.preventDefault(); nodo.classList.add("encima"); });
    nodo.addEventListener("dragleave", () => nodo.classList.remove("encima"));
    nodo.addEventListener("drop", ev => {
      ev.preventDefault(); nodo.classList.remove("encima");
      const de = Number(ev.dataTransfer.getData("text/plain"));
      if (Number.isInteger(de) && de !== i) { const c = v.cards.splice(de, 1)[0]; v.cards.splice(i, 0, c); seguirAbierta(de, i); cambiado(); }
    });
  });
  const mas = el("button", "tarjeta ed-nueva", "+ Añadir tarjeta");
  mas.onclick = nuevaTarjeta;
  document.getElementById("tablero").append(mas);
  if (typeof abrirCreadorPlano === "function") {
    const pl = el("button", "tarjeta ed-nueva", "+ Añadir plano desde una foto");
    pl.onclick = nuevoPlano;
    document.getElementById("tablero").append(pl);
  }
}
function seguirAbierta(de, a) { if (EDITOR.abierta === de) EDITOR.abierta = a; }
function mover(i, d) {
  const v = vistaEd(), j = i + d;
  if (j < 0 || j >= v.cards.length) return;
  [v.cards[i], v.cards[j]] = [v.cards[j], v.cards[i]];
  if (EDITOR.abierta === i) EDITOR.abierta = j; else if (EDITOR.abierta === j) EDITOR.abierta = i;
  cambiado();
}
function duplicar(i) { const v = vistaEd(); v.cards.splice(i + 1, 0, copia(v.cards[i])); cambiado(); }
function borrar(i) {
  const v = vistaEd();
  if (!confirm(`¿Borrar la tarjeta «${tituloDe(v.cards[i])}»?`)) return;
  v.cards.splice(i, 1);
  if (EDITOR.abierta === i) cerrarPanel(false);
  cambiado();
}
function nuevoPlano() {
  abrirCreadorPlano(cfg => {
    const v = vistaEd(); if (!v) return;
    v.cards = v.cards || [];
    v.cards.push(cfg);
    cambiado(); abrirPanel(v.cards.length - 1);
  });
}
function nuevaTarjeta() {
  const v = vistaEd(); if (!v) return;
  v.cards = v.cards || [];
  v.cards.push({type: "entities", title: TITULO_NUEVA, entities: []});
  cambiado(); abrirPanel(v.cards.length - 1);
}

// ---------- plano: arrastrar etiquetas
function planoArrastrable(nodo, cfg) {
  const p = nodo.querySelector(".plano"); if (!p) return;
  p.querySelectorAll(".etq[data-i]").forEach(l => {
    l.classList.add("ed-mover");
    l.addEventListener("pointerdown", ev => {
      ev.preventDefault(); l.setPointerCapture(ev.pointerId);
      const x = cfg.elements[Number(l.dataset.i)];
      const mueve = e => {
        const r = p.getBoundingClientRect();
        const izq = Math.max(0, Math.min(100, (e.clientX - r.left) / r.width * 100));
        const arr = Math.max(0, Math.min(100, (e.clientY - r.top) / r.height * 100));
        l.style.left = izq.toFixed(1) + "%"; l.style.top = arr.toFixed(1) + "%";
      };
      const suelta = () => {
        l.removeEventListener("pointermove", mueve); l.removeEventListener("pointerup", suelta);
        x.style = {...(x.style || {}), left: l.style.left, top: l.style.top};
        cambiado(false); pintarBarra();
      };
      l.addEventListener("pointermove", mueve); l.addEventListener("pointerup", suelta);
    });
  });
}

// ---------- panel lateral: editar una tarjeta
function abrirPanel(i) {
  const v = vistaEd();
  if (EDITOR.abierta >= 0 && EDITOR.abierta !== i) cerrarPanel(true);
  EDITOR.abierta = i; EDITOR.vistaPanel = vistaActual; EDITOR.clavePanel = vistaActual < 0 ? clavePropia() : ""; antesDeAbrir = copia(v.cards[i]);
  pintarPanel(); repintaVista();
  montadas.filter(m => !m.programa)[i]?.el.scrollIntoView({behavior: "smooth", block: "nearest"});
}
function cerrarPanel(aplicar) {
  const v = vistaDelPanel();
  if (!aplicar && EDITOR.abierta >= 0 && antesDeAbrir && v?.cards[EDITOR.abierta]) {
    if (JSON.stringify(v.cards[EDITOR.abierta]) !== JSON.stringify(antesDeAbrir)) { v.cards[EDITOR.abierta] = antesDeAbrir; cambiado(); }
  }
  EDITOR.abierta = -1; antesDeAbrir = null;
  document.getElementById("ed-panel")?.remove(); document.body.classList.remove("ed-con-panel");
  if (EDITOR.on) repintaVista();
}
// cada cambio del formulario: a la tarjeta de verdad y se repinta la página (en vivo)
function tocar(cfg, repintarForm = false) {
  vistaDelPanel().cards[EDITOR.abierta] = cfg;
  cambiado();
  if (repintarForm) pintarPanel(); else actualizarJson(cfg);
}

function pintarPanel() {
  const cfg = vistaDelPanel().cards[EDITOR.abierta];
  let pn = document.getElementById("ed-panel");
  document.body.classList.add("ed-con-panel");
  if (!pn) { pn = el("aside", "ed-panel"); pn.id = "ed-panel"; pn.setAttribute("aria-label", "Editar tarjeta"); document.body.append(pn); }
  pn.innerHTML = "";
  const cab = el("div", "ed-cab", "<b>Editar tarjeta</b>");
  const listo = el("button", "btn primario", "Guardar"); listo.title = "Dejar la tarjeta así y guardarla ya (queda copia de la anterior)"; listo.onclick = async () => { cerrarPanel(true); if (EDITOR.sucio) await guardar(); };
  const cancelar = el("button", "btn", "Cancelar"); cancelar.title = "Dejar la tarjeta como estaba"; cancelar.onclick = () => cerrarPanel(false);
  cab.append(cancelar, listo); pn.append(cab);

  // tipo
  const plano = cfg.type === "picture-elements";
  const tipo = el("select");
  const opciones = {...TIPOS};
  if (plano) opciones["picture-elements"] = "Plano";
  if (!opciones[cfg.type]) opciones[cfg.type] = `Otro (${cfg.type})`;
  for (const [k, txt] of Object.entries(opciones)) { const o = el("option", "", esc(txt)); o.value = k; o.selected = k === cfg.type; tipo.append(o); }
  tipo.disabled = plano;
  tipo.onchange = () => tocar(convertir(cfg, tipo.value), true);
  pn.append(campo("Tipo", tipo));

  // título
  if (cfg.type !== "markdown") {
    const clave = cfg.type === "entities" || plano || !(UNO.has(cfg.type) || cfg.type === "custom:mini-graph-card") ? "title" : "name";
    const t = el("input"); t.value = cfg[clave] || ""; t.placeholder = cfg.type === "entities" ? "(sin título)" : nombreDe(cfg.entity || "");
    t.oninput = () => { if (t.value.trim()) cfg[clave] = t.value; else delete cfg[clave]; tocar(cfg); };
    pn.append(campo("Título", t));
  }

  // tamaño: en el panel las tarjetas van en columnas; «Grande» la pone a todo el ancho (una cámara se ve en grande)
  const tam = el("select");
  for (const [k, txt] of [["", "Normal"], ["grande", "Grande (todo el ancho)"]]) { const o = el("option", "", esc(typeof tr === "function" ? tr(txt) : txt)); o.value = k; o.selected = (cfg.tamano || "") === k; tam.append(o); }
  tam.onchange = () => { if (tam.value) cfg.tamano = tam.value; else delete cfg.tamano; tocar(cfg); };
  pn.append(campo("Tamaño", tam));

  if (LISTA.has(cfg.type)) pn.append(formLista(cfg));
  if (UNO.has(cfg.type)) {
    pn.append(campo("Aparato", selectorAparato(cfg.entity || "", DOMINIOS[cfg.type], id => { cfg.entity = id; tocar(cfg); })));
  }
  if (cfg.type === "gauge") pn.append(formMedidor(cfg));
  if (cfg.type === "markdown") {
    const ta = el("textarea"); ta.rows = 6; ta.value = cfg.content || "";
    ta.oninput = () => { cfg.content = ta.value; tocar(cfg); };
    pn.append(campo("Texto", ta));
  }
  if (plano) pn.append(formPlano(cfg));
  // cualquier otra tarjeta (baldosas, pilas, rejillas, las que vengan): todos sus aparatos, uno por fila
  if (!LISTA.has(cfg.type) && !UNO.has(cfg.type) && !plano && cfg.type !== "markdown") pn.append(formCualquiera(cfg));

  // avanzado: la tarjeta tal cual, para lo que el formulario no cubre
  const det = el("details", "ed-avanzado");
  det.append(el("summary", "", "Avanzado (texto de la tarjeta)"));
  const ta = el("textarea"); ta.id = "ed-json"; ta.rows = 10; ta.spellcheck = false;
  const ap = el("button", "btn", "Aplicar texto");
  ap.onclick = () => {
    try { const nuevo = JSON.parse(ta.value); if (!nuevo || typeof nuevo.type !== "string") throw new Error("falta «type»"); tocar(nuevo, true); }
    catch (e) { aviso("El texto no vale: " + e.message); }
  };
  det.append(ta, ap); pn.append(det);
  actualizarJson(cfg);
}
function actualizarJson(cfg) { const ta = document.getElementById("ed-json"); if (ta && document.activeElement !== ta) ta.value = JSON.stringify(cfg, null, 1); }
function campo(txt, control) { const l = el("label", "ed-campo"); l.append(el("span", "", esc(txt)), control); return l; }

// pasar de un tipo a otro sin perder los aparatos ni el título
function convertir(cfg, tipo) {
  const ids = LISTA.has(cfg.type) ? (cfg.entities || []).map(x => typeof x === "string" ? x : x.entity).filter(Boolean)
    : cfg.entity ? [cfg.entity] : [];
  const titulo = cfg.title || cfg.name || "";
  if (LISTA.has(tipo)) return tipo === "entities" ? {type: tipo, ...(titulo ? {title: titulo} : {}), entities: ids.map(id => ({entity: id}))}
    : {type: tipo, ...(titulo ? {name: titulo} : {}), entities: ids.map(id => ({entity: id})), hours_to_show: 24};
  if (UNO.has(tipo)) {
    const id = ids.find(x => !DOMINIOS[tipo] || DOMINIOS[tipo].includes(x.split(".")[0])) || "";
    return {type: tipo, entity: id, ...(titulo ? {name: titulo} : {}), ...(tipo === "gauge" ? {min: 0, max: 100, needle: true} : {})};
  }
  if (tipo === "markdown") return {type: "markdown", content: titulo};
  return {...cfg, type: tipo};
}

// Todos los aparatos que nombra una tarjeta, esté como esté hecha y por dentro que tenga:
// cada uno con el sitio donde está escrito, para poder cambiarlo.
function referencias(o, salida = []) {
  if (Array.isArray(o)) { o.forEach(x => referencias(x, salida)); return salida; }
  if (!o || typeof o !== "object") return salida;
  for (const [k, v] of Object.entries(o)) {
    if (k === "card_mod" || k === "style") continue;
    if ((k === "entity" || k === "entity_id" || k === "camera_image") && typeof v === "string") salida.push({obj: o, clave: k, con: o});
    else if ((k === "entities" || k === "entity_id") && Array.isArray(v)) v.forEach((x, n) => {
      if (typeof x === "string") salida.push({obj: v, clave: n, con: null}); else referencias(x, salida);
    });
    else if (v && typeof v === "object") referencias(v, salida);
  }
  return salida;
}
function formCualquiera(cfg) {
  const caja = el("div", "ed-lista");
  const refs = referencias(cfg);
  caja.append(el("span", "ed-sub", refs.length ? `Aparatos de esta tarjeta (${refs.length})` : "Esta tarjeta no nombra ningún aparato"));
  for (const r of refs) {
    const f = el("div", "ed-ref");
    if (r.con) {
      const t = el("input"); t.value = r.con.name || ""; t.placeholder = "Nombre: " + nombreDe(r.obj[r.clave]);
      t.oninput = () => { if (t.value.trim()) r.con.name = t.value; else delete r.con.name; tocar(cfg); };
      f.append(t);
    }
    f.append(selectorAparato(r.obj[r.clave], null, id => { r.obj[r.clave] = id; tocar(cfg); }, "Busca por nombre o escribe el ID"));
    caja.append(f);
  }
  return caja;
}

// Buscador de aparatos, como estaba: se escribe en la casilla y la lista sale debajo, hasta el
// final de la pantalla. Se busca con las palabras que sea y en el orden que sea, en el nombre y en
// el ID, sin tildes y perdonando una letra («persana» encuentra «persiana»); solo sale lo que casa.
// Un ID escrito entero vale con Intro aunque todavía no exista.
const sinAdornos = t => String(t || "").toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/[._\-]+/g, " ");
function casiIgual(a, b) {
  if (Math.abs(a.length - b.length) > 1) return false;
  let i = 0, k = 0, fallos = 0;
  while (i < a.length && k < b.length) {
    if (a[i] === b[k]) { i++; k++; continue; }
    if (++fallos > 1) return false;
    if (a.length > b.length) i++; else if (a.length < b.length) k++; else { i++; k++; }
  }
  return fallos + (a.length - i) + (b.length - k) <= 1;
}
function lleva(texto, palabras) {
  const trozos = texto.split(" ");
  return palabras.every(p => texto.includes(p) || (p.length >= 5 && trozos.some(t => casiIgual(t, p) || casiIgual(t.slice(0, p.length), p))));
}
function selectorAparato(valor, dominios, alElegir, texto = "Busca por nombre…") {
  const caja = el("div", "ed-buscar");
  const inp = el("input"); inp.placeholder = texto; inp.value = valor ? `${nombreDe(valor)}` : "";
  if (valor) inp.title = valor;
  const lista = el("div", "ed-sugerencias"); lista.hidden = true;
  const idv = el("small", "ed-id", esc(valor || "") + (valor && !est(valor) ? " · no existe" : "")); idv.hidden = !valor;
  let nombre = inp.value;
  const poner = id => {
    nombre = est(id)?.nombre || id; inp.value = nombre; inp.title = id; lista.hidden = true;
    idv.textContent = id + (est(id) ? "" : " · no existe"); idv.hidden = false; alElegir(id);
  };
  const buscar = () => {
    const palabras = (inp.value === nombre ? "" : sinAdornos(inp.value)).split(/\s+/).filter(Boolean);
    const hallados = Object.entries(E).filter(([id, e]) => (!dominios || dominios.includes(id.split(".")[0]))
      && lleva(sinAdornos(id) + " " + sinAdornos(e.nombre), palabras))
      .sort((a, b) => a[0].localeCompare(b[0]));
    lista.innerHTML = "";
    for (const [id, e] of hallados.slice(0, 300)) {
      const o = el("button", "ed-sug", `${icono(id)} <span>${esc(e.nombre || id)}</span><small>${esc(id)}</small>`);
      o.type = "button";
      o.onmousedown = ev => ev.preventDefault();
      o.onclick = () => poner(id);
      lista.append(o);
    }
    if (!hallados.length) lista.append(el("div", "ed-nada", "No encuentro ningún aparato así"));
    // la lista se ve ENTERA: va fija sobre la pantalla (ninguna caja la corta), debajo del campo si cabe y si no encima
    const r = inp.getBoundingClientRect(), abajo = window.innerHeight - r.bottom - 10, arriba = r.top - 10;
    const sube = abajo < 240 && arriba > abajo;
    Object.assign(lista.style, {position: "fixed", left: r.left + "px", right: "auto", width: Math.max(r.width, Math.min(520, window.innerWidth - r.left - 10)) + "px",
      top: sube ? "auto" : r.bottom + 2 + "px", bottom: sube ? window.innerHeight - r.top + 2 + "px" : "auto",
      maxHeight: Math.max(160, sube ? arriba : abajo) + "px", zIndex: 50});
    lista.hidden = false;
  };
  inp.onfocus = () => { inp.select(); buscar(); };
  inp.oninput = buscar;
  inp.onkeydown = ev => {
    if (ev.key !== "Enter") return;
    ev.preventDefault();
    const t = inp.value.trim();
    if (/^[a-z_]+\.[a-z0-9_]+$/.test(t)) poner(t); else lista.querySelector(".ed-sug")?.click();
  };
  inp.onblur = () => setTimeout(() => { lista.hidden = true; }, 150);
  caja.append(inp, lista, idv);
  return caja;
}

function formLista(cfg) {
  const caja = el("div", "ed-lista");
  caja.append(el("span", "ed-sub", "Aparatos (en este orden)"));
  cfg.entities = (cfg.entities || []).map(x => typeof x === "string" ? {entity: x} : x);
  cfg.entities.forEach((x, k) => {
    const f = el("div", "ed-fila");
    if (x.type === "section" || x.type === "divider") {
      const t = el("input"); t.value = x.label || ""; t.placeholder = "— separador —";
      t.oninput = () => { x.label = t.value; tocar(cfg); };
      f.append(el("span", "ico", mdi("minus")), t);
    } else {
      const t = el("input"); t.value = x.name || ""; t.placeholder = nombreDe(x.entity); t.title = x.entity;
      t.oninput = () => { if (t.value.trim()) x.name = t.value; else delete x.name; tocar(cfg); };
      f.append(el("span", "ico", icono(x.entity)), t);
    }
    for (const [txt, tit, fn] of [["▲", "Subir", () => { if (k > 0) [cfg.entities[k - 1], cfg.entities[k]] = [cfg.entities[k], cfg.entities[k - 1]]; }],
                                  ["▼", "Bajar", () => { if (k < cfg.entities.length - 1) [cfg.entities[k + 1], cfg.entities[k]] = [cfg.entities[k], cfg.entities[k + 1]]; }],
                                  ["✕", "Quitar", () => cfg.entities.splice(k, 1)]]) {
      const b = el("button", "btn mini", txt); b.title = tit; b.type = "button"; b.onclick = () => { fn(); tocar(cfg, true); }; f.append(b);
    }
    // cada fila enseña qué aparato es y deja cambiarlo por otro (escribe su nombre y elígelo)
    const ref = el("div", "ed-ref"); ref.append(f);
    if (x.type !== "section" && x.type !== "divider")
      ref.append(selectorAparato(x.entity || "", DOMINIOS[cfg.type], id => { x.entity = id; tocar(cfg, true); }, "Cambiar por otro aparato: escribe su nombre"));
    caja.append(ref);
  });
  caja.append(el("span", "ed-sub", "Añadir un aparato"));
  caja.append(selectorAparato("", DOMINIOS[cfg.type], id => { cfg.entities.push({entity: id}); tocar(cfg, true); }, "Escribe aquí su nombre y elígelo de la lista"));
  if (cfg.type === "entities") {
    const sep = el("button", "btn", "+ Separador"); sep.type = "button";
    sep.onclick = () => { cfg.entities.push({type: "section", label: ""}); tocar(cfg, true); };
    caja.append(sep);
  }
  return caja;
}

function formMedidor(cfg) {
  const caja = el("div", "ed-rejilla");
  const num = (txt, get, set) => { const i = el("input"); i.type = "number"; i.value = get() ?? ""; i.oninput = () => { set(i.value === "" ? undefined : Number(i.value)); tocar(cfg); }; caja.append(campo(txt, i)); };
  num("Mínimo", () => cfg.min, v => { if (v === undefined) delete cfg.min; else cfg.min = v; });
  num("Máximo", () => cfg.max, v => { if (v === undefined) delete cfg.max; else cfg.max = v; });
  num("Amarillo desde", () => cfg.severity?.yellow, v => { cfg.severity = {green: 0, ...(cfg.severity || {}), yellow: v}; if (v === undefined) delete cfg.severity.yellow; });
  num("Rojo desde", () => cfg.severity?.red, v => { cfg.severity = {green: 0, ...(cfg.severity || {}), red: v}; if (v === undefined) delete cfg.severity.red; });
  const ag = el("input"); ag.type = "checkbox"; ag.checked = !!cfg.needle; ag.onchange = () => { cfg.needle = ag.checked; tocar(cfg); };
  caja.append(campo("Aguja", ag));
  return caja;
}

function formPlano(cfg) {
  const caja = el("div", "ed-lista");
  // las habitaciones dibujadas sobre el plano (plano_vivo.js)
  if (typeof pvFormSalas === "function")
    caja.append(pvFormSalas(cfg, tocar, () => montadas.filter(m => !m.programa)[EDITOR.abierta]?.el?.querySelector(".plano")));
  caja.append(el("span", "ed-sub", "Etiquetas del dibujo"), el("small", "ed-nota", "Arrástralas sobre el dibujo para colocarlas."));
  cfg.elements = cfg.elements || [];
  cfg.elements.forEach((x, k) => {
    if (!["state-label", "state-icon", "state-badge"].includes(x.type) || !x.entity) return;
    const f = el("div", "ed-fila");
    f.append(el("span", "ico", icono(x.entity)), el("span", "ed-nombre", esc(nombreDe(x.entity))));
    if (!est(x.entity)) f.append(el("small", "mal", "no existe"));
    const modo = el("select"); modo.title = "Qué enseña";
    for (const [v, t] of [["state-icon", "icono + estado"], ["state-label", "solo el valor"]]) { const o = el("option", "", t); o.value = v; o.selected = x.type === v; modo.append(o); }
    modo.onchange = () => { x.type = modo.value; tocar(cfg, true); };
    const q = el("button", "btn mini", "✕"); q.title = "Quitar del dibujo"; q.type = "button";
    q.onclick = () => { cfg.elements.splice(k, 1); tocar(cfg, true); };
    f.append(modo, q); caja.append(f);
  });
  if (typeof abrirCreadorPlano === "function") {
    const otra = el("button", "btn mini", "📷 Rehacer el plano con otra foto"); otra.type = "button";
    otra.onclick = () => abrirCreadorPlano(nuevo => { nuevo.title = cfg.title || nuevo.title; tocar(nuevo, true); });
    caja.append(otra);
  }
  const capas = cfg.elements.filter(x => x.type === "image").length;
  if (capas) caja.append(el("small", "ed-nota", `${capas} capas de luz del dibujo (se encienden solas con su luz).`));
  caja.append(selectorAparato("", null, id => {
    const fijo = typeof PV !== "undefined" ? PV.fijo[id] : "";   // el id del aparato, que no cambia
    cfg.elements.push({type: "state-icon", entity: id, ...(fijo ? {aparato: fijo} : {}), style: {left: "50%", top: "50%"}});
    tocar(cfg, true); aviso("Añadida en el centro del dibujo: arrástrala a su sitio", true);
  }, "+ Añadir etiqueta (busca por nombre)"));
  return caja;
}

// ---------- pestañas
function editarPestanas() {
  let m = document.getElementById("ed-pestanas");
  if (!m) { m = el("div", "ed-modal"); m.id = "ed-pestanas"; m.setAttribute("role", "dialog"); m.setAttribute("aria-label", "Pestañas"); document.body.append(m); }
  m.innerHTML = "";
  const caja = el("div", "ed-caja");
  caja.append(el("b", "", "Pestañas"));
  PANEL.views.forEach((v, k) => {
    const f = el("div", "ed-fila");
    const t = el("input"); t.value = v.title || ""; t.placeholder = v.path || `Pestaña ${k + 1}`;
    t.oninput = () => { v.title = t.value; cambiado(false); pintarPestanas(); };
    f.append(t, el("small", "", `${(v.cards || []).length} tarjetas`));
    for (const [txt, tit, fn] of [["▲", "Mover a la izquierda", () => { if (k > 0) [PANEL.views[k - 1], PANEL.views[k]] = [PANEL.views[k], PANEL.views[k - 1]]; }],
                                  ["▼", "Mover a la derecha", () => { if (k < PANEL.views.length - 1) [PANEL.views[k + 1], PANEL.views[k]] = [PANEL.views[k], PANEL.views[k + 1]]; }],
                                  ["🗑", "Borrar la pestaña", () => {
                                    if (PANEL.views.length < 2) return aviso("Tiene que quedar al menos una pestaña");
                                    if (confirm(`¿Borrar la pestaña «${v.title || k + 1}» con sus ${(v.cards || []).length} tarjetas?`)) PANEL.views.splice(k, 1);
                                  }]]) {
      const b = el("button", "btn mini", txt); b.title = tit; b.type = "button";
      b.onclick = () => { fn(); cerrarPanel(true); vistaActual = Math.min(vistaActual, PANEL.views.length - 1); cambiado(); pintarPestanas(); editarPestanas(); };
      f.append(b);
    }
    caja.append(f);
  });
  const nueva = el("button", "btn", "+ Nueva pestaña"); nueva.type = "button";
  nueva.onclick = () => {
    PANEL.views.push({title: "Nueva", path: "nueva_" + Date.now().toString(36), cards: []});
    cerrarPanel(true); vistaActual = PANEL.views.length - 1; location.hash = PANEL.views[vistaActual].path;
    cambiado(); pintarPestanas(); editarPestanas();
  };
  const cerrar = el("button", "btn primario", "Cerrar"); cerrar.type = "button"; cerrar.onclick = () => m.remove();
  caja.append(nueva, cerrar); m.append(caja);
  m.onclick = ev => { if (ev.target === m) m.remove(); };
}

// ---------- colores: de toda la web o de una página sola
function paginasConColor() {
  return [...PANEL.views.map((v, i) => ["panel:" + (v.path || i), v.title || v.path || `Pestaña ${i + 1}`]),
          ...Object.values(PAGINAS_FIJAS), ["ajustes", "Ajustes"], ["entrar", "Página de entrar"], ["alexa", "Página de Alexa"]];
}
function editarAspecto() {
  const antes = copia(TEMA), a = copia(TEMA), aqui = clavePagina();
  a.colores = a.colores || {}; a.paginas = a.paginas || {};
  let donde = "";                                   // "" = toda la web; si no, la clave de la página
  let m = document.getElementById("ed-aspecto");
  if (!m) { m = el("div", "ed-modal"); m.id = "ed-aspecto"; m.setAttribute("role", "dialog"); m.setAttribute("aria-label", "Colores de la web"); document.body.append(m); }
  const sitio = () => (donde ? (a.paginas[donde] = a.paginas[donde] || {tema: "", colores: {}}) : a);
  const ver = () => temaAplicar(a, donde || aqui);
  const salir = () => { temaAplicar(antes, aqui); m.remove(); };
  const pintar = () => {
    ver();
    m.innerHTML = "";
    const caja = el("div", "ed-caja aspecto"), s = sitio();
    caja.append(el("b", "", "Colores"));
    const sel = el("select");
    for (const [clave, nombre] of [["", "Toda la web"], ...paginasConColor()]) {
      const o = el("option", "", esc((clave ? "Solo la página: " : "") + nombre + (clave && a.paginas[clave] && (a.paginas[clave].tema || Object.keys(a.paginas[clave].colores || {}).length) ? "  ●" : "")));
      o.value = clave; o.selected = clave === donde; sel.append(o);
    }
    sel.onchange = () => { donde = sel.value; pintar(); };
    caja.append(campo("¿Dónde?", sel),
      el("small", "", donde ? "Esta página lleva sus colores; lo que no cambies aquí sigue como en toda la web." : "Vale para todas las páginas que no tengan color propio."));
    const temas = el("div", "as-temas");
    for (const [nombre, c] of Object.entries(TEMAS)) {
      const b = el("button", "as-tema", `<span>${esc(nombre)}</span><i>${["surf", "acento", "on", "texto"].map(k => `<span style="background:${c[k]}"></span>`).join("")}</i>`);
      b.type = "button"; b.style.background = c.bg; b.style.color = c.texto;
      b.setAttribute("aria-pressed", String((s.tema || (donde ? "" : TEMA_BASE)) === nombre && !Object.keys(s.colores || {}).length));
      b.onclick = () => { s.tema = nombre; s.colores = {}; pintar(); };
      temas.append(b);
    }
    caja.append(temas, el("b", "", "Cada color a tu gusto"));
    const cols = el("div", "as-colores"), ahora = temaColores(a, donde || aqui);
    for (const [k, txt] of Object.entries(TEMA_CLAVES)) {
      const l = el("label"), i = el("input"); i.type = "color"; i.value = ahora[k];
      i.oninput = () => { s.colores = s.colores || {}; s.colores[k] = i.value; ver(); };
      i.onchange = pintar;
      l.append(i, el("span", "", esc(txt))); cols.append(l);
    }
    caja.append(cols);
    if (!donde) {
      const regla = (txt, clave, min, max, defecto, unidad) => {
        const l = el("label", "as-regla"), i = el("input"), v = el("b", "", (a[clave] ?? defecto) + unidad);
        i.type = "range"; i.min = min; i.max = max; i.value = a[clave] ?? defecto;
        i.oninput = () => { a[clave] = Number(i.value); v.textContent = i.value + unidad; ver(); };
        l.append(el("span", "", esc(txt)), i, v); caja.append(l);
      };
      regla("Esquinas redondas", "radio", 0, 28, 18, " px");
      regla("Tamaño de todo", "tamano", 80, 140, 100, " %");
      const elige = (txt, clave, ops) => {
        const q = el("select");
        for (const [v, t] of [["", "Como el tema"], ...ops]) { const o = el("option", "", esc(t)); o.value = v; o.selected = (a[clave] || "") === v; q.append(o); }
        q.onchange = () => { if (q.value) a[clave] = q.value; else delete a[clave]; ver(); };
        caja.append(campo(txt, q));
      };
      elige("Agujas (medidores)", "agujas", [["cristal", "De cristal: arco que brilla y cifra debajo"], ["clasica", "Clásicas: medio arco"]]);
      elige("Bordes de las tarjetas", "bordes", [["doble", "Dobles y con brillo"], ["normal", "Normales"]]);
    }
    const pie = el("div", "as-pie");
    const boton = (txt, cls, fn) => { const b = el("button", "btn " + cls, txt); b.type = "button"; b.onclick = fn; pie.append(b); };
    if (donde) boton("Quitar el color de esta página", "", () => { delete a.paginas[donde]; pintar(); });
    else boton("Como venía (todo)", "", () => { for (const k of Object.keys(a)) delete a[k]; a.colores = {}; a.paginas = {}; pintar(); });
    boton("Cancelar", "", salir);
    boton("Guardar", "primario", async () => {
      const j = await temaGuardar(a);
      if (j.ok) {
        temaAplicar(j.aspecto, aqui); m.remove(); aviso("Colores guardados", true);
        if ((antes.agujas || "") !== (j.aspecto.agujas || "") || (antes.tema || "") !== (j.aspecto.tema || "")) location.reload();   // las agujas se dibujan al pintar la página
      } else aviso("No se pudo guardar: " + (j.error || ""));
    });
    caja.append(pie); m.append(caja);
  };
  m.onclick = ev => { if (ev.target === m) salir(); };
  pintar();
}

// ---------- botón EDITAR de arriba
(() => {
  const b = document.getElementById("b-editar");
  if (b) b.onclick = () => {
    const c = PANEL.views[vistaActual]?.cards || [];
    if (!EDITOR.on && c.length === 1 && ajustes3D(c[0])) return irA3D(c[0]);      // una pestaña que es solo el 3D: directo a sus ajustes
    return EDITOR.on ? salirEdicion() : entrarEdicion();
  };
  document.addEventListener("keydown", ev => {
    if (ev.key === "Escape" && document.getElementById("ed-pestanas")) document.getElementById("ed-pestanas").remove();
  });
})();
