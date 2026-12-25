"use strict";
// «＋ Añadir aparato»: la casa busca sola por todo; si no lo encuentra, se empareja por Zigbee o se busca por la marca.
(() => {
  const E = (tag, cls, txt) => { const x = document.createElement(tag); if (cls) x.className = cls; if (txt != null) x.textContent = txt; return x; };
  const pedir = async (url, datos) => {
    const r = await fetch(url, datos === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(datos || {}) });
    let j = {}; try { j = await r.json(); } catch (_) {}
    if (!r.ok || j.ok === false) throw new Error(j.error || ("error " + r.status));
    return j;
  };
  const llano = (t) => String(t || "").toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");
  const campo = (etiqueta, tipo, valor) => {
    const l = E("label", "an-campo", etiqueta), i = E("input"); i.type = tipo || "text"; if (valor != null) i.value = valor;
    if (tipo === "password") i.autocomplete = "new-password";
    l.append(i); return [l, i];
  };
  let vigia = null, cerrado = true;

  // un paso de formulario del motor de integraciones (cuenta, código, QR…), dentro de la ventana
  function formulario(destino, que, alAcabar) {
    const pintar = (p) => {
      destino.innerHTML = "";
      if (p.titulo) destino.append(E("b", null, p.titulo));
      if (p.texto) destino.append(E("p", "an-d", p.texto));
      for (const e of p.errores || []) destino.append(E("p", "an-msg mal", e));
      if (p.tipo !== "formulario") {
        if (p.tipo === "esperando" && !cerrado) setTimeout(() => ir({ flujo: p.flujo }), 3000);
        if (p.tipo === "hecho") { destino.append(E("p", "an-msg bien", "✔ Puesto. Sus aparatos aparecen en unos segundos.")); alAcabar && alAcabar(); }
        return;
      }
      const valores = {};
      for (const c of p.campos) {
        if (c.tipo === "qr") {
          const caja = E("div", "an-qr");
          if (c.qr) { const im = E("img"); im.src = c.qr; caja.append(im); }
          caja.append(E("p", "an-d", "Escanéalo con la app del móvil y luego pulsa «Seguir»."));
          destino.append(caja); continue;
        }
        let inp;
        if (c.tipo === "si_no") { inp = E("input"); inp.type = "checkbox"; inp.checked = !!c.defecto; }
        else if (c.tipo === "opciones") { inp = E("select"); for (const [v, t] of c.opciones) { const o = E("option", null, t); o.value = v; inp.append(o); } if (c.defecto != null) inp.value = c.defecto; }
        else { inp = E("input"); inp.type = c.tipo === "secreto" ? "password" : "text"; if (c.defecto != null) inp.value = c.defecto; }
        valores[c.nombre] = () => c.tipo === "si_no" ? inp.checked : inp.value;
        const l = E("label", "an-campo", c.etiqueta + (c.obligatorio ? "" : " (opcional)")); l.append(inp); destino.append(l);
      }
      const b = E("button", "primario", "Seguir"), m = E("p", "an-msg");
      b.onclick = () => { const d = {}; for (const [k, f] of Object.entries(valores)) { const v = f(); if (v !== "") d[k] = v; } b.disabled = true; ir({ flujo: p.flujo, datos: d }, m, b); };
      destino.append(b, m);
    };
    const ir = async (q, m, b) => {
      try { pintar(await pedir("/api/motor/formulario", q)); }
      catch (e) { if (b) b.disabled = false; if (m) { m.textContent = e.message; m.className = "an-msg mal"; } else destino.append(E("p", "an-msg mal", e.message)); }
    };
    ir(que);
  }

  // una fila de lo encontrado: nombre, de dónde sale, y «Añadir» con lo mínimo que haga falta
  function fila(x) {
    const f = E("div", "an-fila"), txt = E("div", "an-txt"), b = E("button", "primario", "Añadir"), zona = E("div", "an-zona");
    txt.append(E("b", null, (x.nuevo ? "● Nuevo · " : "") + x.nombre), E("small", null, x.detalle || x.via || ""));
    if (x.nuevo) f.classList.add("nuevo");
    const no = E("button", null, "No es mío"); no.title = "No volver a ofrecerlo ni avisar de él";
    no.onclick = async () => { try { await pedir("/api/anadir/ignorar", { id: x.id }); f.remove(); novedades(); } catch (e) { aviso(e.message); } };
    const botones = E("div", "an-botones"); botones.append(no, b);
    const cab = E("div", "an-cab"); cab.append(txt, botones); f.append(cab, zona);
    const hecho = (nombre) => { zona.innerHTML = ""; b.hidden = true; no.hidden = true; setTimeout(novedades, 1500); f.classList.add("hecho"); zona.append(E("p", "an-msg bien", `✔ «${nombre}» añadido. Ya está en Dispositivos; ponlo en el panel con EDITAR.`)); };
    b.onclick = () => {
      b.hidden = true; no.hidden = true; zona.innerHTML = "";
      if (x.tipo === "motor") return formulario(zona, { flujo: x.flujo });
      const [ln, inom] = campo("¿Cómo lo llamas?", "text", x.nombre); zona.append(ln);
      let iu = null, ic = null;
      if (x.tipo === "camara" || x.pide_clave) {
        let lu, lc; [lu, iu] = campo("Usuario" + (x.pide_clave ? "" : " (si lo pide)")); [lc, ic] = campo("Contraseña" + (x.pide_clave ? "" : " (si la pide)"), "password");
        zona.append(lu, lc);
      }
      const ok = E("button", "primario", "Guardar"), m = E("span", "an-msg"); zona.append(ok, m);
      ok.onclick = async () => {
        ok.disabled = true; m.className = "an-msg"; m.textContent = "Un momento…";
        try {
          const d = { nombre: inom.value.trim(), usuario: iu ? iu.value : "", clave: ic ? ic.value : "" };
          const r = x.tipo === "camara" ? await pedir("/api/anadir/camara", { ...d, onvif: x.onvif }) : await pedir("/api/anadir/red", { ...d, ip: x.ip });
          hecho(r.nombre || d.nombre || x.nombre);
        } catch (e) { ok.disabled = false; m.className = "an-msg mal"; m.textContent = e.message; }
      };
      inom.focus();
    };
    return f;
  }

  function parteBuscar(caja) {
    const s = E("section", "an-parte"), lista = E("div"), otra = E("button", null, "Buscar otra vez");
    const titulo = E("b", null, "1 · Lo busco yo");
    s.append(titulo, lista, otra); caja.append(s);
    const buscar = async (todos) => {
      otra.hidden = true; lista.innerHTML = "";
      lista.append(E("p", "an-d an-late", "Mirando por la red de casa, las cámaras y lo que se anuncia solo… (unos 15 segundos)"));
      try {
        const r = await pedir("/api/anadir/buscar", { todos: todos === true });
        lista.innerHTML = "";
        if (!r.encontrados.length) lista.append(E("p", "an-d", "No he visto nada nuevo. Comprueba que está enchufado y en el mismo wifi que la casa, o sigue por el paso 2 o el 3."));
        for (const x of r.encontrados) lista.append(fila(x));
        if (r.fallos.length) lista.append(E("p", "an-d", "Una parte de la búsqueda no contestó; prueba otra vez."));
        if (r.ocultos) { const v = E("button", null, `Enseñar también ${r.ocultos === 1 ? "el que dije" : "los " + r.ocultos + " que dije"} que no ${r.ocultos === 1 ? "era mío" : "eran míos"}`); v.onclick = () => buscar(true); lista.append(v); }
      } catch (e) { lista.innerHTML = ""; lista.append(E("p", "an-msg mal", e.message)); }
      otra.hidden = false;
    };
    otra.onclick = () => buscar(false); buscar(false);
  }

  function parteZigbee(caja) {
    const s = E("section", "an-parte"), cuerpo = E("div");
    s.append(E("b", null, "2 · Si en la caja pone Zigbee"), cuerpo); caja.append(s);
    const PASO = { llegando: "Ha llegado: lo estoy conociendo…", conociendo: "Lo estoy conociendo… no lo apagues", listo: "✔ Dentro", fallo: "No he podido conocerlo: quítale la pila o desenchúfalo, y vuelve a emparejarlo" };
    const nombrados = new Set();
    const pintar = (z) => {
      cuerpo.innerHTML = "";
      if (!z.puesto) { cuerpo.append(E("p", "an-d", "Esta casa no tiene Zigbee puesto. Hace falta un pincho coordinador en el PC de la casa; se activa en Ajustes.")); return; }
      if (!z.listo) { cuerpo.append(E("p", "an-d", "El Zigbee de la casa está arrancando; prueba en un momento.")); return; }
      const b = E("button", z.quedan ? null : "primario", z.quedan ? "Parar" : "Emparejar un aparato Zigbee");
      b.onclick = async () => { b.disabled = true; try { pintar(await pedir("/api/anadir/zigbee", z.quedan ? { parar: true } : { segundos: 240 })); } catch (e) { aviso(e.message); b.disabled = false; } };
      if (z.quedan) cuerpo.append(E("p", "an-d an-late", `La casa está escuchando (${Math.floor(z.quedan / 60)}:${String(z.quedan % 60).padStart(2, "0")}). Pon el aparato en modo emparejar: casi siempre es mantener pulsado su botón unos 5 segundos hasta que parpadee. Tenlo cerca.`));
      else if (!z.nuevos.length) cuerpo.append(E("p", "an-d", "Pulsa el botón y luego pon el aparato en modo emparejar."));
      for (const u of z.nuevos) {
        const f = E("div", "an-fila" + (u.paso === "listo" ? " hecho" : "")), txt = E("div", "an-txt");
        txt.append(E("b", null, [u.marca, u.modelo].filter(Boolean).join(" ") || "Aparato nuevo"), E("small", null, (u.que_es ? u.que_es + " · " : "") + (PASO[u.paso] || "")));
        f.append(txt);
        if (u.paso === "listo") {
          if (!u.conocido) f.append(E("p", "an-d", "Ha entrado, pero es un modelo que aún no conozco: puede que no dé todos sus datos."));
          const z2 = E("div", "an-zona"), [l, i] = campo("¿Cómo lo llamas?", "text", nombrados.has(u.ieee) ? u.nombre : ""), ok = E("button", "primario", "Guardar nombre"), m = E("span", "an-msg");
          i.placeholder = "Por ejemplo: Puerta de la calle";
          i.dataset.ieee = u.ieee;
          ok.onclick = async () => { try { await pedir("/api/anadir/zigbee/nombre", { ieee: u.ieee, nombre: i.value }); nombrados.add(u.ieee); m.className = "an-msg bien"; m.textContent = "✔ Guardado. Ya está en Dispositivos."; } catch (e) { m.className = "an-msg mal"; m.textContent = e.message; } };
          z2.append(l, ok, m); f.append(z2);
        }
        cuerpo.append(f);
      }
      cuerpo.append(b);
    };
    const leer = async () => {
      if (cerrado) return;
      const escribiendo = cuerpo.contains(document.activeElement) && document.activeElement.tagName === "INPUT";
      if (!escribiendo) { try { pintar(await pedir("/api/anadir/zigbee")); } catch (_) {} }
    };
    leer(); vigia = setInterval(leer, 2500);
  }

  function parteMarca(caja) {
    const s = E("section", "an-parte"), busca = E("input"), lista = E("div", "an-marcas"), zona = E("div", "an-zona");
    busca.placeholder = "Escribe la marca, o lo que pone en la caja";
    s.append(E("b", null, "3 · Si no ha salido: por su marca"),
      E("p", "an-d", "Si va con la app de su marca, dalo de alta primero en esa app; después escribe aquí la marca."), busca, lista, zona);
    caja.append(s);
    let cat = null;
    busca.oninput = async () => {
      if (!cat) { try { cat = (await pedir("/api/anadir/catalogo")).lista || []; } catch (_) { cat = []; } }
      const q = llano(busca.value.trim()); lista.innerHTML = ""; zona.innerHTML = "";
      if (q.length < 2) return;
      const van = cat.filter(i => llano(i.nombre + " " + i.id + " " + i.texto).includes(q))
        .sort((a, b) => (llano(b.nombre).startsWith(q) - llano(a.nombre).startsWith(q)) || (a.de === "motor") - (b.de === "motor")).slice(0, 14);
      if (!van.length) lista.append(E("p", "an-d", "No conozco esa marca todavía. Mira si en la caja pone Zigbee (paso 2) o con qué app va."));
      for (const i of van) {
        const b = E("button", null, i.nombre + (i.activa ? " ✓" : ""));
        b.title = i.texto || "";
        b.onclick = () => {
          if (i.de === "propia") { location.href = "/ajustes#integ-" + encodeURIComponent(i.id); return; }
          lista.innerHTML = ""; zona.append(E("b", null, i.nombre)); const z = E("div"); zona.append(z); formulario(z, { dominio: i.id });
        };
        lista.append(b);
      }
    };
  }

  window.abrirAnadir = () => {
    let m = document.getElementById("an-modal");
    if (!m) { m = E("div", "ed-modal"); m.id = "an-modal"; m.setAttribute("role", "dialog"); m.setAttribute("aria-label", "Añadir aparato"); document.body.append(m); }
    m.innerHTML = ""; m.hidden = false; cerrado = false;
    const caja = E("div", "ed-caja an-caja"), cab = E("div", "an-cab"), x = E("button", null, "Cerrar");
    cab.append(E("b", "an-titulo", "＋ Añadir aparato"), x); caja.append(cab);
    const cerrar = () => { cerrado = true; clearInterval(vigia); vigia = null; m.hidden = true; m.innerHTML = ""; };
    x.onclick = cerrar; m.onclick = (e) => { if (e.target === m) cerrar(); };
    parteBuscar(caja); parteZigbee(caja); parteMarca(caja);
    m.append(caja);
  };
  const b = document.getElementById("b-anadir");
  // la casa mira sola: si ha visto algo nuevo, el botón lo dice sin que nadie pregunte
  async function novedades() {
    if (!b) return;
    try {
      const n = ((await pedir("/api/anadir/novedades")).nuevos || []);
      b.textContent = n.length ? `＋ AÑADIR · ${n.length}` : "＋ AÑADIR";
      b.classList.toggle("si", n.length > 0);
      b.title = n.length ? "He visto algo nuevo en casa: " + n.map(x => x.nombre).join(", ") : "Añadir un aparato nuevo: la casa lo busca sola";
    } catch (_) {}
  }
  novedades(); setInterval(novedades, 5 * 60 * 1000);
  if (b) b.onclick = window.abrirAnadir;
  if (location.hash === "#anadir") setTimeout(window.abrirAnadir, 600);
})();
