"use strict";
// La aguja del diseño «Cristal»: arco grueso que va del color del tema al verde, arco fino por dentro, eje hueco y cifra debajo.
let _agujas = 0;
function dibujoAguja({ frac, valor, pie, voz, color }) {
  const cx = 110, cy = 104, R = 80, de = 150, giro = 240, id = "ag" + (++_agujas);
  const pt = (g, r) => [cx + r * Math.cos(g * Math.PI / 180), cy + r * Math.sin(g * Math.PI / 180)];
  const arco = (g1, g2, r) => { const [x1, y1] = pt(g1, r), [x2, y2] = pt(g2, r); return `M${x1.toFixed(1)} ${y1.toFixed(1)}A${r} ${r} 0 ${g2 - g1 > 180 ? 1 : 0} 1 ${x2.toFixed(1)} ${y2.toFixed(1)}`; };
  const f = frac == null ? null : Math.max(0, Math.min(1, frac)), g = de + giro * (f || 0), [nx, ny] = pt(g, R - 4), [hx, hy] = pt(g, 11);
  const txt = (t) => String(t).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  return `<svg class="aguja-c" viewBox="0 0 220 196" role="img" aria-label="${txt(voz || valor)}">
    <defs><linearGradient id="${id}" gradientUnits="userSpaceOnUse" x1="30" y1="0" x2="190" y2="0"><stop offset="0" class="ag-de"/><stop offset="1" class="ag-a"${color ? ` style="stop-color:${txt(color)}"` : ""}/></linearGradient></defs>
    <circle class="ag-aro" cx="${cx}" cy="${cy}" r="96"/>
    <path class="ag-via" d="${arco(de, de + giro, R)}"/>
    ${f ? `<path class="ag-valor" stroke="url(#${id})" d="${arco(de, Math.max(g, de + 1), R)}"/>` : ""}
    <path class="ag-fino" d="${arco(de, de + giro, R - 17)}"/>
    ${[0, 0.25, 0.5, 0.75, 1].map(k => { const [x1, y1] = pt(de + giro * k, R + 9), [x2, y2] = pt(de + giro * k, R + 13); return `<line class="ag-marca" x1="${x1.toFixed(1)}" y1="${y1.toFixed(1)}" x2="${x2.toFixed(1)}" y2="${y2.toFixed(1)}"/>`; }).join("")}
    ${f == null ? "" : `<line class="ag-manecilla" x1="${hx.toFixed(1)}" y1="${hy.toFixed(1)}" x2="${nx.toFixed(1)}" y2="${ny.toFixed(1)}"/>`}
    <circle class="ag-eje" cx="${cx}" cy="${cy}" r="10"/>
    <text class="ag-num" x="${cx}" y="158" text-anchor="middle">${txt(valor)}</text>
    ${pie ? `<text class="ag-pie" x="${cx}" y="184" text-anchor="middle">${txt(pie)}</text>` : ""}</svg>`;
}
// Panel de energía de la pestaña Solar: lo que gasta la casa ahora, cuánto sale de su sol, la curva del día y lo que más gasta.
function panelEnergia() {
  const E = (tag, cls, txt) => { const x = document.createElement(tag); if (cls) x.className = cls; if (txt != null) x.textContent = txt; return x; };
  const n = (x, d) => Number(x).toLocaleString(IDIOMA_LOCALE, { maximumFractionDigits: d, minimumFractionDigits: d });
  const potencia = (w) => w == null ? ["—", ""] : Math.abs(w) >= 1000 ? [n(w / 1000, 2), "kW"] : [n(w, 0), "W"];
  const hora = (t) => new Date(t * 1000).toLocaleTimeString(IDIOMA_LOCALE, { hour: "2-digit", minute: "2-digit" });
  const caja = E("section", "energia"); caja.setAttribute("aria-label", "Energía de la casa ahora");
  const ahora = E("div", "en-pieza en-ahora"), aguja = E("div", "en-pieza en-aguja"), curva = E("div", "en-pieza en-curva"), gasto = E("div", "en-pieza en-gasto");
  caja.append(ahora, aguja, curva, gasto);
  let ultimo = null, reloj = null, primera = true;

  function pintarAhora(d) {
    const a = d.ahora || {}, [v, u] = potencia(a.casa_w);
    ahora.innerHTML = "";
    const cifra = E("div", "en-cifra"); cifra.append(E("b", null, v), E("span", null, " " + u));
    const marco = E("div", "en-marco"); marco.append(E("h3", null, "La casa gasta ahora"), cifra);
    const eco = E("div", "en-eco"), c = (d.curva || []).filter(q => q[1] != null).slice(-48);
    if (c.length > 3) {                                     // el dibujo tenue de los últimos minutos, al lado de la cifra
      const mx = Math.max(1, ...c.map(q => q[1])), mn = Math.min(...c.map(q => q[1])), al = Math.max(1, mx - mn);
      eco.innerHTML = `<svg viewBox="0 0 200 80" preserveAspectRatio="none" aria-hidden="true"><path d="${c.map((q, i) => (i ? "L" : "M") + (i * 200 / (c.length - 1)).toFixed(1) + " " + (72 - (q[1] - mn) / al * 64).toFixed(1)).join("")}"/></svg>`;
    }
    const arriba = E("div", "en-arriba"); arriba.append(marco, eco); ahora.append(arriba);
    const linea = E("div", "en-linea");
    const dato = (t, w) => { if (w == null) return; const [x, y] = potencia(Math.abs(w)); const s = E("span"); s.append(E("small", null, t), E("b", null, `${x} ${y}`)); linea.append(s); };
    dato("Placas", a.placas_w);
    if (a.red_w != null) dato(a.red_w >= 0 ? "De la red" : "A la red", a.red_w);
    if (a.bateria_w != null) dato(a.bateria_w >= 0 ? "Batería cargando" : "De la batería", a.bateria_w);
    if (a.bateria_pct != null) { const s = E("span"); s.append(E("small", null, "Batería"), E("b", null, n(a.bateria_pct, 0) + " %")); linea.append(s); }
    ahora.append(linea);
  }

  function pintarAguja(d) {
    const p = d.cubre_pct;
    aguja.innerHTML = dibujoAguja({ frac: p == null ? null : p / 100, valor: p == null ? "—" : p + " %", pie: "sale de tu sol",
      voz: p == null ? "Sin dato" : p + " por ciento de lo que gasta la casa sale de sus placas y su batería" });
    aguja.append(E("div", "en-pie", p == null ? "Para saber cuánto sale de tu sol hace falta el sensor de la red" : "de lo que gastas, lo ponen tus placas y tu batería"));
  }

  function pintarCurva(d) {
    const c = (d.curva || []).filter(p => p[1] != null || p[2] != null);
    curva.innerHTML = "";
    const cab = E("div", "en-cab"); cab.append(E("h3", null, "Consumo de hoy"));
    const hayPlacas = c.some(p => p[2]);
    const ley = E("div", "en-leyenda"); ley.innerHTML = `<span><i class="casa"></i>Casa</span>${hayPlacas ? `<span><i class="placas"></i>Placas</span>` : ""}`;
    cab.append(ley); curva.append(cab);
    if (c.length < 3) { curva.append(E("p", "en-nota", "La gráfica se va dibujando minuto a minuto desde que arranca la casa. Vuelve en un rato.")); return; }
    const W = 1000, H = 220, t0 = c[0][0], t1 = c[c.length - 1][0], max = Math.max(100, ...c.map(p => Math.max(p[1] || 0, p[2] || 0))) * 1.1;
    const X = (t) => (t1 === t0 ? 0 : (t - t0) / (t1 - t0)) * W, Y = (w) => H - (w / max) * H;
    const trazo = (k) => { let s = "", sube = true; for (const p of c) { if (p[k] == null) { sube = true; continue; } s += (sube ? "M" : "L") + X(p[0]).toFixed(1) + " " + Y(p[k]).toFixed(1); sube = false; } return s; };
    const lienzo = E("div", "en-lienzo");
    lienzo.innerHTML = `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-hidden="true">
      ${[0.25, 0.5, 0.75].map(f => `<line class="en-raya" x1="0" x2="${W}" y1="${H * f}" y2="${H * f}"/>`).join("")}
      ${hayPlacas ? `<path class="en-traza placas" d="${trazo(2)}"/>` : ""}<path class="en-traza casa" d="${trazo(1)}"/>
      <line class="en-cursor" x1="0" x2="0" y1="0" y2="${H}" hidden/></svg>`;
    const tope = potencia(max / 1.1), flota = E("div", "en-flota"); flota.hidden = true;
    lienzo.append(E("span", "en-tope", `${tope[0]} ${tope[1]}`), flota);
    const cursor = lienzo.querySelector(".en-cursor");
    lienzo.onpointermove = (e) => {
      const r = lienzo.getBoundingClientRect(), f = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)), t = t0 + f * (t1 - t0);
      let p = c[0]; for (const q of c) if (Math.abs(q[0] - t) < Math.abs(p[0] - t)) p = q;
      const x = X(p[0]); cursor.setAttribute("x1", x); cursor.setAttribute("x2", x); cursor.removeAttribute("hidden");
      const casa = potencia(p[1]), pl = potencia(p[2]);
      flota.textContent = `${hora(p[0])} · Casa ${casa[0]} ${casa[1]}` + (hayPlacas ? ` · Placas ${pl[0]} ${pl[1]}` : "");
      flota.hidden = false; flota.style.left = Math.max(0, Math.min(r.width - flota.offsetWidth, (x / W) * r.width - flota.offsetWidth / 2)) + "px";
    };
    lienzo.onpointerleave = () => { cursor.setAttribute("hidden", ""); flota.hidden = true; };
    const eje = E("div", "en-eje-x"); eje.append(E("span", null, hora(t0)), E("span", null, "ahora"));
    curva.append(lienzo, eje);
  }

  function pintarGasto(d) {
    gasto.innerHTML = "";
    const cab = E("div", "en-cab"), b = E("button", "en-elegir", "Elegir aparatos");
    cab.append(E("h3", null, "Lo que más gasta ahora"), b); gasto.append(cab);
    b.onclick = () => elegir(d);
    if (!d.aparatos.length) { gasto.append(E("p", "en-nota", d.medidores.length ? "Ahora mismo ningún aparato medido está gastando." : "Esta casa no tiene enchufes ni medidores que digan lo que gasta cada aparato. Cuando añadas uno, sale aquí.")); return; }
    const fila = E("div", "en-aparatos");
    for (const a of d.aparatos) { const t = E("div", "en-aparato"), [v, u] = potencia(a.w); t.append(E("small", null, a.nombre)); const c = E("div", "en-cifra peq"); c.append(E("b", null, v), E("span", null, " " + u)); t.append(c); fila.append(t); }
    gasto.append(fila);
    if (!d.elegidos) gasto.append(E("p", "en-nota", "Los ha escogido la casa: los que más gastan en este momento."));
  }

  function elegir(d) {
    let m = document.getElementById("en-modal");
    if (!m) { m = E("div", "ed-modal"); m.id = "en-modal"; m.setAttribute("role", "dialog"); m.setAttribute("aria-label", "Elegir aparatos"); document.body.append(m); }
    m.innerHTML = ""; m.hidden = false;
    const c = E("div", "ed-caja an-caja"), lista = E("div", "en-lista"), pie = E("div", "as-pie");
    c.append(E("b", "an-titulo", "Qué aparatos enseñar"), E("p", "an-d", "Marca hasta 8 medidores. Si no marcas ninguno, la casa enseña los que más gastan en cada momento."), lista, pie);
    const ya = new Set(d.elegidos ? d.aparatos.map(a => a.id) : []);
    for (const x of d.medidores) {
      const l = E("label", "en-marca"), i = E("input"); i.type = "checkbox"; i.value = x.id; i.checked = ya.has(x.id);
      const [v, u] = potencia(x.w); l.append(i, E("span", null, x.nombre), E("small", null, `${v} ${u}`)); lista.append(l);
    }
    if (!d.medidores.length) lista.append(E("p", "an-d", "No hay medidores de potencia en esta casa."));
    const cerrar = () => { m.hidden = true; m.innerHTML = ""; };
    const no = E("button", null, "Cancelar"), si = E("button", "primario", "Guardar");
    no.onclick = cerrar; m.onclick = (e) => { if (e.target === m) cerrar(); };
    si.onclick = async () => {
      const ids = [...lista.querySelectorAll("input:checked")].map(i => i.value);
      try {
        const r = await fetch("/api/energia/aparatos", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ids }) });
        if (!r.ok) throw new Error("no se pudo guardar");
        cerrar(); leer();
      } catch (e) { aviso(e.message); }
    };
    pie.append(no, si); m.append(c);
  }

  async function leer() {
    if (!primera && !document.body.contains(caja)) { clearInterval(reloj); return; }
    primera = false;
    try { ultimo = await (await fetch("/api/energia")).json(); } catch (_) { return; }
    pintarAhora(ultimo); pintarAguja(ultimo); pintarGasto(ultimo);
    if (!curva.matches(":hover")) pintarCurva(ultimo);          // mientras se mira un punto, la gráfica no salta
  }
  leer(); reloj = setInterval(leer, 10000);
  return caja;
}
