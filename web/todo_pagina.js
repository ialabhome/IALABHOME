// Las páginas sueltas (Ajustes, Alexa) también se pueden cambiar: a cada bloque se le cambia el título,
// se sube, se baja o se esconde. Se guarda en el mismo sitio que lo demás del panel (PANEL.propias.bloques).
(() => {
  const PAG = location.pathname.replace(/^\/+|\/+$/g, "") || "pagina";
  const slug = s => String(s || "").toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 60);
  let panel = null, conf = {}, editando = false, sucio = false, pintando = false;

  const css = document.createElement("style");
  css.textContent = `
    .tp-barra{display:flex;gap:6px;justify-content:flex-end;margin:6px 0 2px}
    .tp-barra button,.tp-cab button{font:inherit;font-size:13px;padding:3px 9px;border-radius:8px;border:1px solid var(--borde,#345);background:var(--surf,#123);color:var(--texto,#fff);cursor:pointer}
    .tp-cab{display:flex;gap:8px;align-items:center;margin-left:auto}
    .tp-cab button.primario{background:var(--acento,#2dd);color:#012;border-color:transparent;font-weight:700}
    .tp-cab button:disabled{opacity:.45;cursor:default}
    .tp-cab small{color:var(--muted,#9ab)}
    .tp-fuera{display:none!important}
    body:has(#bienvenida:not([hidden])) .tp-cab{display:none!important}
    body.tp-editando .tp-fuera{display:block!important;opacity:.4;outline:1px dashed var(--muted,#9ab)}
    body.tp-editando .tp-unidad{outline:1px dashed var(--acento,#2dd);outline-offset:3px}`;
  document.head.append(css);

  // el texto del título, sin las etiquetas que lleva al lado («activa», «Local · …»): solo ese se lee y se cambia
  function nodoTexto(h) {
    const w = document.createTreeWalker(h, NodeFilter.SHOW_TEXT, {acceptNode: n => n.nodeValue.trim() ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_SKIP});
    return w.nextNode();
  }

  // un bloque = su caja y, si lo lleva justo encima, su título
  function unidades() {
    const us = [];
    for (const caja of document.querySelectorAll("main .bloque, main > .tarjeta, main .tarjeta")) {
      if (caja.closest("#bienvenida") || caja.closest("dialog")) continue;
      let ant = caja.previousElementSibling;
      while (ant && ant.classList.contains("tp-barra")) ant = ant.previousElementSibling;
      const cab = ant && ant.tagName === "H2" ? ant : null;
      const tit = cab || caja.querySelector(":scope > h2:not([hidden]), :scope > h3:not([hidden])");
      if (tit && tit.dataset.tpOrig === undefined) { const n = nodoTexto(tit); tit.dataset.tpOrig = (n ? n.nodeValue : tit.textContent).trim(); }
      const base = slug(tit ? tit.dataset.tpOrig : "") || slug(caja.id) || "bloque";
      us.push({caja, cab, tit, base});
    }
    const vistos = {};
    for (const u of us) { vistos[u.base] = (vistos[u.base] || 0) + 1; u.clave = PAG + "/" + u.base + (vistos[u.base] > 1 ? "-" + vistos[u.base] : ""); }
    return us;
  }

  function aplicar() {
    if (pintando) return;
    pintando = true;
    try {
      document.querySelectorAll(".tp-barra").forEach(b => b.remove());
      const us = unidades();
      // orden: dentro de cada padre, por la posición guardada
      const porPadre = new Map();
      us.forEach((u, i) => { u.pos = conf[u.clave]?.pos ?? i * 10; const p = u.caja.parentElement; if (!porPadre.has(p)) porPadre.set(p, []); porPadre.get(p).push(u); });
      for (const [padre, lista] of porPadre) {
        const orden = [...lista].sort((a, b) => a.pos - b.pos);
        if (orden.some((u, i) => u !== lista[i])) {
          const ancla = document.createComment("tp"); padre.insertBefore(ancla, (lista[0].cab || lista[0].caja));
          for (const u of orden) { if (u.cab) padre.insertBefore(u.cab, ancla); padre.insertBefore(u.caja, ancla); }
          ancla.remove();
        }
        lista.orden = orden;
      }
      for (const u of us) {
        const c = conf[u.clave] || {};
        if (u.tit) {
          const quiero = c.titulo || u.tit.dataset.tpOrig, n = nodoTexto(u.tit);
          if (!n) u.tit.textContent = quiero; else if (n.nodeValue.trim() !== quiero) n.nodeValue = quiero;
        }
        for (const e of [u.caja, u.cab]) if (e) { e.classList.toggle("tp-fuera", !!c.oculta); e.classList.toggle("tp-unidad", editando && e === u.caja); }
        if (!editando) continue;
        const barra = document.createElement("div"); barra.className = "tp-barra";
        const hermanas = porPadre.get(u.caja.parentElement).orden, i = hermanas.indexOf(u);
        const boton = (txt, tit, fn) => { const b = document.createElement("button"); b.type = "button"; b.textContent = txt; b.title = tit; b.onclick = fn; barra.append(b); };
        boton("✎ Título", "Cambiar el título de este bloque", () => {
          const t = prompt("Título de este bloque (vacío = el de siempre)", c.titulo || u.tit?.dataset.tpOrig || "");
          if (t === null) return;
          tocar(u.clave, {titulo: t.trim() && t.trim() !== (u.tit?.dataset.tpOrig || "") ? t.trim() : undefined});
        });
        if (i > 0) boton("▲", "Subir", () => mover(hermanas, i, -1));
        if (i < hermanas.length - 1) boton("▼", "Bajar", () => mover(hermanas, i, 1));
        boton(c.oculta ? "👁 Enseñar" : "🗑 Esconder", c.oculta ? "Volver a enseñar este bloque" : "Esconder este bloque (no se borra nada)", () => tocar(u.clave, {oculta: c.oculta ? undefined : true}));
        (u.cab || u.caja).before(barra);
      }
    } finally { setTimeout(() => { pintando = false; }, 0); }
  }

  function tocar(clave, cambios) {
    const c = {...(conf[clave] || {}), ...cambios};
    for (const k of Object.keys(c)) if (c[k] === undefined) delete c[k];
    if (Object.keys(c).length) conf[clave] = c; else delete conf[clave];
    sucio = true; cabecera(); aplicar();
  }
  function mover(hermanas, i, d) {
    hermanas.forEach((u, k) => { conf[u.clave] = {...(conf[u.clave] || {}), pos: k * 10}; });
    const a = hermanas[i], b = hermanas[i + d];
    [conf[a.clave].pos, conf[b.clave].pos] = [conf[b.clave].pos, conf[a.clave].pos];
    sucio = true; cabecera(); aplicar();
  }

  async function guardar() {
    try {
      const p = await (await fetch("/api/panel")).json();          // el panel de ahora mismo: solo se toca lo de esta página
      p.propias = p.propias || {}; const b = p.propias.bloques = p.propias.bloques || {};
      for (const k of Object.keys(b)) if (k.startsWith(PAG + "/")) delete b[k];
      Object.assign(b, conf);
      const j = await (await fetch("/api/panel/guardar", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({panel: p})})).json();
      if (!j.ok) return alert(j.error || "No se pudo guardar");
      panel = p; sucio = false; cabecera("Guardado ✔");
    } catch (_) { alert("Sin conexión con IALABHOME: no se ha guardado"); }
  }

  function cabecera(msg = "") {
    const h = document.querySelector("header"); if (!h) return;
    let c = h.querySelector(".tp-cab"); if (!c) { c = document.createElement("div"); c.className = "tp-cab"; h.append(c); }
    c.textContent = "";
    const boton = (txt, fn, cls = "") => { const b = document.createElement("button"); b.type = "button"; b.textContent = txt; b.className = cls; b.onclick = fn; c.append(b); return b; };
    if (!editando) { boton("✏️ Editar esta página", () => { editando = true; document.body.classList.add("tp-editando"); cabecera(); aplicar(); }); return; }
    const s = document.createElement("small"); s.textContent = msg || (sucio ? "cambios sin guardar" : "sin cambios"); c.append(s);
    boton("Guardar", guardar, "primario").disabled = !sucio;
    boton("Salir", async () => {
      if (sucio) { if (confirm("Hay cambios sin guardar.\n\nAceptar: guardarlos y salir.\nCancelar: salir sin guardarlos.")) { await guardar(); if (sucio) return; } else leer(); }
      editando = false; sucio = false; document.body.classList.remove("tp-editando"); cabecera(); aplicar();
    });
  }

  function leer() {
    conf = {};
    for (const [k, v] of Object.entries(panel?.propias?.bloques || {})) if (k.startsWith(PAG + "/")) conf[k] = {...v};
  }

  async function arrancar() {
    try { panel = await (await fetch("/api/panel")).json(); } catch (_) { panel = {}; }
    leer(); cabecera(); aplicar();
    // la página pinta bloques más tarde (integraciones, almacén…): se vuelve a aplicar cuando cambian
    let pendiente = 0;
    new MutationObserver(ms => {
      if (pintando || ms.every(m => [...m.addedNodes, ...m.removedNodes].every(n => n.nodeType !== 1 || n.classList?.contains("tp-barra")))) return;
      clearTimeout(pendiente); pendiente = setTimeout(aplicar, 150);
    }).observe(document.querySelector("main") || document.body, {childList: true, subtree: true});
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", arrancar); else arrancar();
})();
