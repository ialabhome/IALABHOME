"use strict";
// Hay versión nueva: cartel grande arriba en la casa y en Ajustes, con lo que trae y el botón para ponerla.
// «Más tarde» lo guarda hasta mañana en este navegador. En Ajustes → Actualizaciones, «No mirar» lo quita del todo.
(() => {
  const LLAVE = "ialabhome_version_luego";
  const crea = (t, c, x) => { const e = document.createElement(t); if (c) e.className = c; if (x != null) e.textContent = x; return e; };
  const pide = async (datos) => {
    const r = await fetch("/api/actualizar", datos ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(datos) } : undefined);
    const j = await r.json(); if (!r.ok || j.ok === false) throw new Error(j.error || "error"); return j;
  };
  const luego = () => { try { return JSON.parse(localStorage.getItem(LLAVE)) || {}; } catch (_) { return {}; } };
  const estilo = crea("style", null, `
.nueva-v{display:flex;gap:18px;align-items:center;flex-wrap:wrap;margin:14px 18px 0;padding:18px 22px;border-radius:18px;color:#1d1300;background:linear-gradient(100deg,#ffd34d,#ff9f2e);box-shadow:0 10px 30px rgba(255,159,46,.28)}
#ajustes .nueva-v{margin:0 0 14px}
.nueva-v .nv-ico{color:#1d1300;font-size:46px;line-height:1;flex:none}
.nueva-v .txt{flex:1 1 300px;min-width:0}
.nueva-v h2{margin:0;font-size:24px;line-height:1.2;color:inherit}
.nueva-v ul{margin:8px 0 0;padding-left:20px;font-size:16px;line-height:1.4}
.nueva-v .paso{margin:8px 0 0;font-size:17px;font-weight:600}
.nueva-v .bot[hidden]{display:none}
.nueva-v .bot:not([hidden]){display:flex;gap:10px;flex-wrap:wrap}
.nueva-v button{font:inherit;font-size:17px;font-weight:700;border-radius:12px;padding:12px 22px;cursor:pointer;border:2px solid #1d1300;background:transparent;color:#1d1300}
.nueva-v button.si{background:#1d1300;color:#ffd34d}
.nueva-v button:focus-visible{outline:3px solid #fff;outline-offset:2px}
@media (max-width:600px){.nueva-v{margin:10px 10px 0;padding:16px}.nueva-v h2{font-size:21px}.nueva-v .bot,.nueva-v button{width:100%}}`);
  let cartel = null;
  const sigue = async (paso, bot, era) => {
    bot.hidden = true;
    for (let i = 0; i < 900; i++) {
      await new Promise((s) => setTimeout(s, 1500));
      try {
        const r = await pide();
        if (r.marcha.error) { paso.textContent = `No ha salido: ${r.marcha.error}`; bot.hidden = false; return; }
        if (r.marcha.va) { paso.textContent = r.marcha.texto; continue; }
        if (r.version !== era) { paso.textContent = `Hecho: ya tienes la ${r.version}.`; setTimeout(() => location.reload(), 2500); return; }
        if (r.fase === "vuelta") { paso.textContent = `La nueva no iba bien: la casa sigue con la ${r.version}.`; return; }
      } catch (_) { paso.textContent = "Reiniciando… la página vuelve sola."; }
    }
  };
  const pinta = (r) => {
    cartel?.remove(); cartel = null;
    const l = luego();
    if (!r.nueva || (r.modo === "no" && !r.marcha.va) || (!r.marcha.va && l.v === r.nueva && Date.now() < l.t)) return;
    const menu = document.getElementById("aj-menu"), sitio = menu || document.getElementById("tablero"); if (!sitio) return;
    if (!estilo.isConnected) document.head.append(estilo);
    let idioma = "es"; try { idioma = localStorage.getItem("ialabhome_idioma") || "es"; } catch (_) {}
    cartel = crea("section", "nueva-v"); cartel.setAttribute("role", "status");
    const txt = crea("div", "txt"), lista = crea("ul"), paso = crea("p", "paso"), bot = crea("div", "bot"), si = crea("button", "si", "Actualizar ahora"), no = crea("button", null, "Más tarde");
    for (const x of (r.novedades[idioma] || r.novedades.es || []).slice(0, 4)) lista.append(crea("li", null, x));
    txt.append(crea("h2", null, "Hay una versión nueva de IALABHOME"), lista, paso); bot.append(si, no);
    cartel.append(crea("span", "nv-ico mdi mdi-gift-outline"), txt, bot);
    si.onclick = async () => {
      if (!confirm("¿Actualizar ahora? La casa se reinicia al acabar: unos segundos sin pantalla ni autos.")) return;
      paso.textContent = "Empezando…"; bot.hidden = true;
      try { await pide({ que: "poner" }); sigue(paso, bot, r.version); } catch (e) { paso.textContent = `No ha salido: ${e.message}`; bot.hidden = false; }
    };
    no.onclick = () => { try { localStorage.setItem(LLAVE, JSON.stringify({ v: r.nueva, t: Date.now() + 864e5 })); } catch (_) {} cartel.remove(); cartel = null; };
    sitio.before(cartel);
    if (r.marcha.va) sigue(paso, bot, r.version);
  };
  const mira = () => { if (!cartel || !cartel.querySelector(".bot")?.hidden) pide().then(pinta).catch(() => {}); };
  mira(); setInterval(mira, 30 * 60 * 1000);
})();
