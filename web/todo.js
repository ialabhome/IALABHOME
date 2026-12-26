"use strict";
// Todo se puede cambiar desde la pantalla, también lo que pinta el programa fuera del panel:
// las páginas propias (Autos, Solar, Qué pasa, Neuronas, Dispositivos, Cámaras), sus pestañas y los botones de arriba.
// Con EDITAR: cada tarjeta del programa lleva título, subir, bajar y ocultar; cada botón, un lápiz (nombre, sitio, ocultar);
// y «+ Tarjeta» pone en esa página tarjetas normales, las mismas del panel y con su mismo editor.
// Se guarda dentro del panel (PANEL.propias), así que valen «Guardar», «Deshacer guardado» y «Modo bruto».
// Usa las piezas de app.js y editor.js: PANEL, vistaActual, montadas, pintar, idsDe, clavePagina, el, esc, EDITOR, cambiado, abrirPanel…

const TODO = {obs: null, reloj: null, dentro: false};
const todoSlug = s => String(s || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase()
  .replace(/\d+/g, "").replace(/[^a-z]+/g, "-").replace(/^-|-$/g, "").slice(0, 40);
const todoLeer = () => PANEL.propias || {};
function todoEscribir() {
  const p = PANEL.propias = PANEL.propias || {};
  p.bloques = p.bloques || {}; p.botones = p.botones || {}; p.paginas = p.paginas || {};
  return p;
}
// la página propia que se ve ahora, con su parte (Solar · Datos no es Solar · Autos de solar)
function clavePropia() {
  let c = clavePagina();
  if (vistaActual === -2 && typeof solarParte !== "undefined") c += "/" + solarParte;
  if (vistaActual === -1 && typeof autosPestana !== "undefined") c += "/" + autosPestana;
  return c;
}
function vistaPropia(crear = true, clave = clavePropia()) {
  if (!crear) return (todoLeer().paginas || {})[clave] || null;
  const p = todoEscribir();
  return p.paginas[clave] = p.paginas[clave] || {cards: []};
}

// ---------- botones de las barras: pestañas propias, botones de arriba y pestañas de dentro de cada página
function todoBarras() {
  const barras = [];
  const nav = document.getElementById("vistas");
  // todas las pestañas juntas, para poder mezclar el orden de las del programa con las del panel
  if (nav) barras.push(["nav", [...nav.querySelectorAll("button[role=tab]")],
    b => b.classList.contains("propia") ? b.dataset.vista : "p-" + ((PANEL.views[b.dataset.vista] || {}).path || b.dataset.vista)]);
  const cab = document.querySelector("header .pastilla")?.parentElement;
  if (cab) barras.push(["cab", [...cab.querySelectorAll(":scope > .pastilla")], b => b.id]);
  document.querySelectorAll("#tablero .solar-partes, #tablero .autos-pestanas, #tablero .tabs-ficha").forEach(caja =>
    barras.push(["sub:" + clavePagina(), [...caja.children].filter(b => b.tagName === "BUTTON"), null]));
  return barras;
}
const todoNodoTexto = e => [...e.childNodes].find(n => n.nodeType === 3 && n.nodeValue.trim());
function todoTextoDe(b) {                       // el nombre que le pone el programa (no el que le ha puesto la casa)
  const n = todoNodoTexto(b);
  const ahora = n ? n.nodeValue : "";
  if (b.__todoPuesto === undefined || ahora !== b.__todoPuesto) b.__todoSuyo = ahora;
  return b.__todoSuyo;
}
function todoBotones() {
  const cfg = todoLeer().botones || {}, editando = typeof EDITOR !== "undefined" && EDITOR.on;
  for (const [barra, botones, idDe] of todoBarras()) {
    botones.forEach((b, i) => {
      const suyo = todoTextoDe(b);
      const clave = barra + ":" + ((idDe && idDe(b)) || todoSlug(suyo) || i);
      const c = cfg[clave] || {};
      b.dataset.todoClave = clave;
      const delPanel = barra === "nav" && !b.classList.contains("propia");   // su nombre es el de la pestaña del panel
      const n = todoNodoTexto(b);
      if (n && !delPanel) {
        const cola = (suyo.match(/\s*[·(]\s*\d+\)?\s*$/) || [""])[0];      // «Directo · 555»: el número se queda
        const quiero = c.titulo ? c.titulo + cola : suyo;
        if (n.nodeValue !== quiero) n.nodeValue = quiero;
        b.__todoPuesto = quiero;
      }
      b.classList.toggle("todo-oculto", !!c.oculta);
      b.style.order = Number.isFinite(c.pos) ? c.pos : i;
      let l = b.querySelector(":scope > .todo-lapiz");
      if (editando && !l) {
        l = el("span", "todo-lapiz", "✎"); l.title = "Cambiar este botón: nombre, sitio, ocultar"; l.setAttribute("role", "button");
        l.onclick = ev => { ev.preventDefault(); ev.stopPropagation(); todoEditarBoton(b, barra, botones); };
        b.append(l);
      } else if (!editando && l) l.remove();
    });
  }
}
function todoEditarBoton(b, barra, botones) {
  const p = todoEscribir(), clave = b.dataset.todoClave, suyo = (b.__todoSuyo || "").replace(/\s*[·(]\s*\d+\)?\s*$/, "").trim();
  const c = p.botones[clave] = p.botones[clave] || {};
  const vista = barra === "nav" && !b.classList.contains("propia") ? PANEL.views[b.dataset.vista] : null;
  todoDialogo("Cambiar botón", caja => {
    const n = el("input"); n.value = vista ? (vista.title || "") : (c.titulo || ""); n.placeholder = suyo || "Nombre";
    n.oninput = () => {
      if (vista) {                                  // pestaña del panel: se cambia su nombre de verdad
        if (!n.value.trim()) return;
        vista.title = n.value; const t = todoNodoTexto(b); if (t) t.nodeValue = n.value;
        cambiado(false); return;
      }
      if (n.value.trim()) c.titulo = n.value; else delete c.titulo; cambiado(false); todoAplicar();
    };
    const fila = el("div", "ed-fila");
    const mover = d => {
      const orden = [...botones].sort((x, y) => Number(x.style.order) - Number(y.style.order));
      const i = orden.indexOf(b), j = i + d;
      if (j < 0 || j >= orden.length) return;
      [orden[i], orden[j]] = [orden[j], orden[i]];
      orden.forEach((x, k) => { (p.botones[x.dataset.todoClave] = p.botones[x.dataset.todoClave] || {}).pos = k; });
      cambiado(false); todoAplicar();
    };
    const izq = el("button", "btn", "◀ Antes"); izq.type = "button"; izq.onclick = () => mover(-1);
    const der = el("button", "btn", "Después ▶"); der.type = "button"; der.onclick = () => mover(1);
    const oc = el("button", "btn", c.oculta ? "Volver a enseñar" : "Ocultar"); oc.type = "button";
    oc.onclick = () => {
      if (b.id === "b-editar") return aviso("Este no se puede ocultar: es el que abre el editor");
      c.oculta = !c.oculta; oc.textContent = c.oculta ? "Volver a enseñar" : "Ocultar"; cambiado(false); todoAplicar();
    };
    const orig = el("button", "btn", "Como venía"); orig.type = "button"; orig.title = "Quitar el nombre, el sitio y el ocultar que le has puesto";
    orig.onclick = () => { delete p.botones[clave]; cambiado(false); todoAplicar(); document.getElementById("todo-dialogo")?.remove(); };
    fila.append(izq, der, oc);
    if (!vista) fila.append(orig);
    caja.append(el("small", "", "Nombre"), n, fila);
  });
}

// ---------- tarjetas del programa: título, sitio y ocultar
const TODO_BARRAS = ".solar-partes, .autos-pestanas, .ed-nueva";
const TODO_PIEZAS = ".tarjeta, .en-pieza";
// el título de una pieza: su primer h2/h3; se cambia solo su texto (si lleva iconos o botones dentro, se quedan)
const todoTitulo = u => { const h = u.querySelector("h2, h3"); return h && todoNodoTexto(h) ? h : null; };
function todoUnidades(cont, lista = []) {
  for (const c of cont.children) {
    if (c.matches(TODO_BARRAS) || c.classList.contains("ed-botones") || c.tagName === "BUTTON" || c.tagName === "IFRAME") continue;
    const partes = c.matches(".autos-cuerpo") ? [...c.children].filter(x => x.querySelector(":scope > h2")) : [];
    if (partes.length) { lista.push(...partes); continue; }
    if (c.matches(TODO_PIEZAS) || !c.querySelector(TODO_PIEZAS)) lista.push(c);      // una pieza, o una caja sin piezas dentro
    else todoUnidades(c, lista);
  }
  return lista;
}
// en una página propia, «montadas» lleva también las tarjetas que pinta el propio programa (programa: true):
// esas no son de la casa, se quedan siempre y se tratan como «Del programa»
const todoDeLaCasa = () => montadas.filter(m => !m.programa);
function todoClaveUnidad(u, vistas) {
  const m = montadas.findIndex(x => x.el === u && !x.programa);
  if (m >= 0 && vistaActual < 0) { const c = montadas[m].cfg; c._k = c._k || "u" + Date.now().toString(36) + Math.random().toString(36).slice(2, 6); return "u:" + c._k; }
  const h = todoTitulo(u), n = h && todoNodoTexto(h);
  if (h && (h.__todoPuesto === undefined || n.nodeValue !== h.__todoPuesto)) h.__todoSuyo = n.nodeValue;
  let base = todoSlug(h ? h.__todoSuyo : "") || todoSlug(u.tagName + "-" + String(u.className).split(" ").filter(x => !/^(ed-|todo-)/.test(x)).slice(0, 2).join("-")) || "bloque";
  vistas[base] = (vistas[base] || 0) + 1;
  if (vistas[base] > 1) base += "-" + vistas[base];
  return clavePropia() + "#" + base;
}
function todoBloques() {
  const main = document.getElementById("tablero"); if (!main) return;
  const propia = vistaActual < 0, editando = typeof EDITOR !== "undefined" && EDITOR.on;
  // las tarjetas normales que la casa ha puesto en esta página propia
  if (propia) {
    const cards = (vistaPropia(false) || {}).cards || [], suyas = todoDeLaCasa();
    const puestas = cards.length === main.querySelectorAll(":scope > [data-todo-u]").length
      && cards.every((c, i) => suyas[i] && suyas[i].cfg === c && suyas[i].el.isConnected);
    if (!puestas || TODO.forzar) {
      main.querySelectorAll(":scope > [data-todo-u]").forEach(n => n.remove());
      const delPrograma = montadas.filter(m => m.programa);
      montadas.length = 0; montadas.push(...delPrograma);
      for (const c of cards) {
        const nodo = pintar(c);
        if (nodo.nodeType !== 1) continue;
        nodo.dataset.todoU = "1"; main.append(nodo);
        montadas.push({el: nodo, cfg: c, ids: idsDe(c)});
      }
    }
    todoDeLaCasa().forEach(m => { m.el.dataset.todoU = "1"; });      // al refrescarse sola la tarjeta es un nodo nuevo
  }
  TODO.forzar = false;
  const unidades = propia ? todoUnidades(main) : [...main.querySelectorAll(":scope > .camaras-ialabhome")];
  const cfg = todoLeer().bloques || {}, vistas = {};
  const porPadre = new Map();
  for (const u of unidades) {
    const clave = todoClaveUnidad(u, vistas), c = cfg[clave] || {};
    u.dataset.todoClave = clave;
    const h = todoTitulo(u);
    if (h && h.__todoSuyo !== undefined) {
      const n = todoNodoTexto(h), quiero = c.titulo || h.__todoSuyo;
      if (n.nodeValue !== quiero) n.nodeValue = quiero;
      h.__todoPuesto = quiero;
    }
    u.classList.toggle("todo-oculto", !!c.oculta);
    if (!(propia && todoDeLaCasa().some(x => x.el === u))) todoPiezas(u, c.piezas || {}, editando);
    if (!porPadre.has(u.parentElement)) porPadre.set(u.parentElement, []);
    porPadre.get(u.parentElement).push(u);
    // botones de editar sobre la tarjeta
    const suyas = todoDeLaCasa(), i = suyas.findIndex(x => x.el === u), mia = propia && i >= 0;   // i = su sitio entre las de la casa (el del editor)
    const firma = [editando, mia, i, !!c.oculta, EDITOR.abierta === i].join();      // solo se rehace si cambia algo
    const vieja = u.querySelector(":scope > .todo-barra");
    if (vieja && vieja.dataset.firma === firma) continue;
    vieja?.remove();
    u.classList.toggle("ed-tarjeta", editando);
    if (!editando) continue;
    if (mia && i === EDITOR.abierta) u.classList.add("ed-abierta"); else u.classList.remove("ed-abierta");
    const bar = el("div", "ed-botones todo-barra"); bar.dataset.firma = firma;
    bar.append(el("span", "ed-tipo", mia ? esc(TIPOS[suyas[i].cfg.type] || suyas[i].cfg.type) : "Del programa"));
    const lapizSuyo = u.querySelector('button[title="Cambiar esta tarjeta"]');
    const acciones = mia
      ? [["✎", "Editar", () => abrirPanel(i)], ["▲", "Subir", () => todoMover(u, -1)], ["▼", "Bajar", () => todoMover(u, 1)],
         ["⧉", "Duplicar", () => duplicar(i)], ["🗑", "Borrar", () => borrar(i)]]
      : [["✎", "Cambiar el título", () => lapizSuyo ? lapizSuyo.click() : todoEditarBloque(u, h)],
         ["☰", "Lo de dentro: esconder, mover o cambiar cada pieza de esta tarjeta", () => todoEditarPiezas(u)], ["▲", "Subir", () => todoMover(u, -1)],
         ["▼", "Bajar", () => todoMover(u, 1)], [c.oculta ? "👁" : "🗑", c.oculta ? "Volver a enseñar" : "Ocultar (se puede volver a enseñar)", () => {
           const b = todoEscribir().bloques; (b[clave] = b[clave] || {}).oculta = !c.oculta; cambiado(false); todoAplicar(); }]];
    for (const [txt, tit, fn] of acciones) {
      const b = el("button", "btn", txt); b.title = tit; b.type = "button"; b.setAttribute("aria-label", tit);
      b.onclick = ev => { ev.stopPropagation(); fn(); }; bar.append(b);
    }
    u.prepend(bar);
  }
  // el orden que ha elegido la casa (lo que no tiene sitio puesto se queda como lo pinta el programa)
  for (const [padre, us] of porPadre) {
    const pos = u => { const p = (cfg[u.dataset.todoClave] || {}).pos; return Number.isFinite(p) ? p : null; };
    if (!us.some(u => pos(u) !== null)) continue;
    const orden = us.map((u, i) => [u, pos(u) ?? i + 0.5, i]).sort((a, b) => a[1] - b[1] || a[2] - b[2]).map(x => x[0]);
    if (orden.every((u, i) => u === us[i])) continue;
    const ancla = us[us.length - 1].nextSibling;
    for (const u of orden) padre.insertBefore(u, ancla);
  }
  if (editando && propia) {                      // «+ Añadir tarjeta», siempre lo último
    let mas = main.querySelector(":scope > .ed-nueva");
    if (!mas) { mas = el("button", "tarjeta ed-nueva", "+ Añadir tarjeta"); mas.onclick = nuevaTarjeta; }
    if (main.lastElementChild !== mas) main.append(mas);
  }
  if (!editando) main.querySelector(":scope > .ed-nueva")?.remove();
}
// ---------- lo de dentro de cada tarjeta del programa: sus piezas (filas, textos, cifras, dibujos)
function todoPiezasDe(u) {
  const tit = todoTitulo(u);
  let hijos = [...u.children].filter(x => x !== tit && !x.classList.contains("todo-barra") && !x.matches(TODO_PIEZAS) && !x.querySelector(TODO_PIEZAS));
  // una tarjeta que es una sola lista: las piezas son sus filas
  for (let k = 0; k < 4 && hijos.length === 1 && hijos[0].children.length && !hijos[0].matches("svg, table, label, details, button, select, a, p"); k++) {
    const dentro = [...hijos[0].children].filter(x => !x.classList.contains("todo-barra"));
    if (!dentro.length) break;
    hijos = dentro;
  }
  // cada pieza se reconoce por el sitio en que la pinta el programa, no por donde la ha movido la casa
  let tope = Math.max(-1, ...hijos.map(e => e.__todoSitio ?? -1));
  for (const e of hijos) if (e.__todoSitio === undefined) e.__todoSitio = ++tope;
  const vistos = {}, claves = new Map();
  for (const e of [...hijos].sort((x, y) => x.__todoSitio - y.__todoSitio)) {
    const et = e.querySelector(".nombre, b, strong, h3, summary");
    const firma = e.tagName.toLowerCase() + [...e.classList].filter(k => !/^todo-|^ed-/.test(k)).map(k => "." + k).join("");
    const base = et && et.textContent.trim() ? firma + ":" + todoSlug(et.textContent).slice(0, 40) : firma;
    vistos[base] = (vistos[base] || 0) + 1;
    claves.set(e, base + (vistos[base] > 1 ? "#" + vistos[base] : ""));
  }
  return hijos.map(e => ({el: e, clave: claves.get(e), hoja: !e.children.length && !!e.textContent.trim()}));
}
function todoPiezas(u, cfg, editando) {
  const piezas = todoPiezasDe(u);
  for (const p of piezas) {
    const c = cfg[p.clave] || {}, e = p.el;
    e.classList.toggle("todo-pieza-fuera", !!c.oculta && !editando);
    e.classList.toggle("todo-pieza-tenue", !!c.oculta && editando);
    if (p.hoja || e.__todoTxtPuesto !== undefined) {              // un texto: se le puede poner otro
      if (e.__todoTxtPuesto !== e.textContent) e.__todoTxtSuyo = e.textContent;      // lo acaba de escribir el programa
      const quiero = c.texto || e.__todoTxtSuyo;
      if (e.textContent !== quiero) e.textContent = quiero;
      e.__todoTxtPuesto = quiero;
    }
  }
  const pos = p => { const x = (cfg[p.clave] || {}).pos; return Number.isFinite(x) ? x : null; };
  if (!piezas.some(p => pos(p) !== null)) return;
  const porPadre = new Map();
  for (const p of piezas) { if (!porPadre.has(p.el.parentElement)) porPadre.set(p.el.parentElement, []); porPadre.get(p.el.parentElement).push(p); }
  for (const [padre, ps] of porPadre) {
    const orden = ps.map((p, i) => [p, pos(p) ?? i + 0.5, i]).sort((a, b) => a[1] - b[1] || a[2] - b[2]).map(x => x[0]);
    if (orden.every((p, i) => p === ps[i])) continue;
    const ancla = ps[ps.length - 1].el.nextSibling;
    for (const p of orden) padre.insertBefore(p.el, ancla);
  }
}
function todoEditarPiezas(u) {
  const clave = u.dataset.todoClave;
  const conf = () => { const b = todoEscribir().bloques; const c = b[clave] = b[clave] || {}; return c.piezas = c.piezas || {}; };
  const hecho = () => { const b = todoEscribir().bloques; const c = b[clave]; if (c && c.piezas) { for (const k of Object.keys(c.piezas)) if (!Object.keys(c.piezas[k]).length) delete c.piezas[k]; if (!Object.keys(c.piezas).length) delete c.piezas; } cambiado(false); todoAplicar(); pintar_(); };
  let lista;
  const pintar_ = () => {
    if (!lista || !lista.isConnected) return;
    lista.textContent = "";
    const piezas = todoPiezasDe(u), cfg = ((todoLeer().bloques || {})[clave] || {}).piezas || {};
    if (!piezas.length) { lista.append(el("small", "", "Esta tarjeta no tiene piezas sueltas dentro.")); return; }
    piezas.forEach((p, i) => {
      const c = cfg[p.clave] || {};
      const fila = el("div", "todo-pieza-fila" + (c.oculta ? " fuera" : ""));
      const que = (p.el.__todoTxtSuyo ?? p.el.textContent ?? "").replace(/\s+/g, " ").trim().slice(0, 70) || ({svg: "dibujo", table: "tabla", canvas: "gráfica", img: "imagen", iframe: "ventana"})[p.el.tagName.toLowerCase()] || "pieza";
      fila.append(el("span", "todo-pieza-que", esc(c.texto ? c.texto.slice(0, 70) : que)));
      const boton = (txt, tit, fn, apagado = false) => { const x = el("button", "btn mini", txt); x.type = "button"; x.title = tit; x.setAttribute("aria-label", tit + ": " + que); x.disabled = apagado; x.onclick = fn; fila.append(x); };
      if (p.hoja || p.el.__todoTxtPuesto !== undefined) boton("✎", "Cambiar el texto", () => {
        const v = prompt("Texto (vacío = el que pone el programa)", c.texto || p.el.__todoTxtSuyo || "");
        if (v === null) return;
        const k = conf(); k[p.clave] = k[p.clave] || {};
        if (v.trim()) k[p.clave].texto = v; else delete k[p.clave].texto;
        hecho();
      });
      const mueve = d => { const k = conf(); const ps = todoPiezasDe(u); ps.forEach((x, n) => { (k[x.clave] = k[x.clave] || {}).pos = n; }); const a = ps[i], z = ps[i + d]; [k[a.clave].pos, k[z.clave].pos] = [k[z.clave].pos, k[a.clave].pos]; hecho(); };
      boton("▲", "Subir", () => mueve(-1), i === 0);
      boton("▼", "Bajar", () => mueve(1), i === piezas.length - 1);
      boton(c.oculta ? "👁" : "🗑", c.oculta ? "Volver a enseñar" : "Esconder (no se borra nada)", () => { const k = conf(); k[p.clave] = k[p.clave] || {}; if (c.oculta) delete k[p.clave].oculta; else k[p.clave].oculta = true; hecho(); });
      lista.append(fila);
    });
  };
  todoDialogo("Lo de dentro de «" + ((todoTitulo(u)?.textContent || "esta tarjeta").trim().slice(0, 40)) + "»", caja => {
    caja.append(el("small", "", "Cada pieza se puede esconder, subir o bajar; los textos, además, cambiar. Se guarda con «Guardar»."));
    lista = el("div", "todo-piezas"); caja.append(lista);
    const orig = el("button", "btn", "Como venía"); orig.type = "button";
    orig.onclick = () => { const b = todoEscribir().bloques; if (b[clave]) delete b[clave].piezas; cambiado(false); todoAplicar(true); pintar_(); };
    caja.append(orig);
    setTimeout(pintar_, 0);
  });
}
function todoMover(u, d) {
  const hermanas = [...u.parentElement.children].filter(x => x.dataset.todoClave);
  const i = hermanas.indexOf(u), j = i + d;
  if (j < 0 || j >= hermanas.length) return;
  [hermanas[i], hermanas[j]] = [hermanas[j], hermanas[i]];
  const b = todoEscribir().bloques;
  hermanas.forEach((x, k) => { (b[x.dataset.todoClave] = b[x.dataset.todoClave] || {}).pos = k; });
  cambiado(false); todoAplicar();
}
function todoEditarBloque(u, h) {
  const b = todoEscribir().bloques, clave = u.dataset.todoClave, c = b[clave] = b[clave] || {};
  todoDialogo("Cambiar tarjeta", caja => {
    if (h) {
      const n = el("input"); n.value = c.titulo || ""; n.placeholder = (h.__todoSuyo || "Título").trim();
      n.oninput = () => { if (n.value.trim()) c.titulo = n.value; else delete c.titulo; cambiado(false); todoAplicar(); };
      caja.append(el("small", "", "Título"), n);
    } else caja.append(el("small", "", "Esta tarjeta no lleva título: se puede subir, bajar y ocultar."));
    const fila = el("div", "ed-fila");
    const oc = el("button", "btn", c.oculta ? "Volver a enseñar" : "Ocultar"); oc.type = "button";
    oc.onclick = () => { c.oculta = !c.oculta; oc.textContent = c.oculta ? "Volver a enseñar" : "Ocultar"; cambiado(false); todoAplicar(); };
    const orig = el("button", "btn", "Como venía"); orig.type = "button";
    orig.onclick = () => { delete b[clave]; cambiado(false); todoAplicar(); document.getElementById("todo-dialogo")?.remove(); };
    fila.append(oc, orig); caja.append(fila);
  });
}
function todoDialogo(titulo, rellenar) {
  document.getElementById("todo-dialogo")?.remove();
  const m = el("div", "ed-modal"); m.id = "todo-dialogo"; m.setAttribute("role", "dialog"); m.setAttribute("aria-label", titulo);
  const caja = el("div", "ed-caja todo-caja"); caja.append(el("b", "", esc(titulo)));
  rellenar(caja);
  const cerrar = el("button", "btn primario", "Cerrar"); cerrar.type = "button"; cerrar.onclick = () => m.remove();
  caja.append(cerrar); m.append(caja);
  m.onclick = ev => { if (ev.target === m) m.remove(); };
  document.body.append(m);
  caja.querySelector("input")?.focus();
}

// ---------- aplicar: cada vez que el programa pinta algo, se le pone encima lo que ha elegido la casa
function todoAplicar(forzar = false) {
  if (typeof PANEL === "undefined" || !PANEL || TODO.dentro) return;
  if (forzar) TODO.forzar = true;
  TODO.dentro = true;
  try {
    if (typeof EDITOR !== "undefined" && EDITOR.on && EDITOR.abierta >= 0 && vistaActual < 0 && EDITOR.clavePanel !== clavePropia()) cerrarPanel(true);
    todoBotones(); todoBloques();
    const barra = document.getElementById("ed-barra"), cab = document.querySelector("header");      // la barra de editar, justo debajo de la cabecera (que crece con los lápices)
    if (barra && cab) barra.style.top = cab.offsetHeight + "px";
  } catch (e) { console.error("todo.js", e); }
  finally { TODO.obs?.takeRecords(); TODO.dentro = false; }
}
function todoVigilar() {
  if (TODO.obs) return;
  // como mucho una vez cada 120 ms: hay páginas que se mueven solas todo el rato (Solar, Neuronas)
  TODO.obs = new MutationObserver(() => { if (!TODO.reloj) TODO.reloj = setTimeout(() => { TODO.reloj = null; todoAplicar(); }, 120); });
  for (const sel of ["#tablero", "#vistas", "header"]) {
    const n = document.querySelector(sel);
    if (n) TODO.obs.observe(n, {childList: true, subtree: true, characterData: true});
  }
  todoAplicar();
}
if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", todoVigilar); else todoVigilar();
