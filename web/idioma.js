// Idioma de la pantalla. La web está escrita en español; para otro idioma este fichero cambia lo que se ve
// usando el diccionario /idiomas/<idioma>.json. Traduce también lo que las páginas pintan después
// (vigila los cambios) y los mensajes del servidor. Los nombres que pone cada uno no están en el
// diccionario, así que se quedan como están. Lo cargan todas las páginas, en la cabecera.
const IDIOMAS = {"es": "Español", "en": "English", "pt-BR": "Português (Brasil)"};

function idiomaElegido() {
  let i = "";
  try { i = localStorage.getItem("ialabhome_idioma") || ""; } catch (_) {}
  if (IDIOMAS[i]) return i;
  const n = (navigator.language || "es").toLowerCase();
  if (n.startsWith("pt")) return "pt-BR";
  if (n.startsWith("en")) return "en";
  return "es";
}

// cambiar de idioma: se guarda en este aparato y en la casa (para lo que dice y entiende la casa) y se recarga
async function idiomaCambiar(i) {
  if (!IDIOMAS[i]) return;
  try { localStorage.setItem("ialabhome_idioma", i); } catch (_) {}
  try {
    await fetch("/api/idioma", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({idioma: i})});
  } catch (_) {}
  location.reload();
}

// un desplegable para elegir idioma, listo para poner en cualquier sitio
function idiomaSelector() {
  const s = document.createElement("select");
  s.className = "idioma-selector";
  s.setAttribute("data-no-traducir", "");
  s.setAttribute("aria-label", "Idioma / Language");
  for (const [k, v] of Object.entries(IDIOMAS)) {
    const o = document.createElement("option");
    o.value = k; o.textContent = v; o.selected = k === IDIOMA;
    s.append(o);
  }
  s.onchange = () => idiomaCambiar(s.value);
  return s;
}

const IDIOMA = idiomaElegido();
// fechas, horas y números con el formato del idioma (24 h y coma decimal donde toca)
const IDIOMA_LOCALE = {"es": "es-ES", "en": "en-GB", "pt-BR": "pt-BR"}[IDIOMA] || "es-ES";
document.documentElement.lang = IDIOMA;

(function () {
  if (IDIOMA === "es") { window.tr = (s) => s; return; }

  const exactas = new Map();     // texto español → traducción
  const minus = new Map();       // lo mismo sin mayúsculas: «AJUSTES», «Todo O Resto»…
  const plantillas = [];         // textos con huecos {} (números, nombres…): {re, ancla, destino}
  const cache = new Map();
  const NO = new Set(["SCRIPT", "STYLE", "TEXTAREA", "CODE", "PRE", "NOSCRIPT"]);
  const ATRIBUTOS = ["placeholder", "title", "aria-label", "alt"];
  const puestos = new WeakMap();  // nodo → lo último que puse yo (para no traducir mi propia traducción)

  const limpio = (s) => s.replace(/\s+/g, " ").trim();
  const escapar = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

  function cargar(d) {
    for (const [k, v] of Object.entries(d || {})) {
      if (!v || k.startsWith("_")) continue;
      const kk = limpio(k);
      if (!kk.includes("{}")) { exactas.set(kk, v); if (!minus.has(kk.toLowerCase())) minus.set(kk.toLowerCase(), v); continue; }
      const trozos = kk.split("{}");
      const ancla = trozos.reduce((a, b) => (b.trim().length > a.length ? b.trim() : a), "");
      if (ancla.length < 2) continue;
      // los espacios junto a un hueco pueden faltar (un hueco vacío al final: «viento — »)
      const re = trozos.map((x) => escapar(x).replace(/ /g, "\\s*")).join("(.*?)");
      plantillas.push({re: new RegExp("^" + re + "$"), ancla, destino: v});
    }
    plantillas.sort((a, b) => b.ancla.length - a.ancla.length);
  }

  function traducir(s) {
    const k = limpio(s);
    if (!k || !/[A-Za-zÀ-ÿ]/.test(k)) return null;
    if (cache.has(k)) return cache.get(k);
    let r = exactas.get(k) ?? null;
    if (r == null && /[A-Za-zÀ-ÿ]{2}/.test(k)) {
      const m = minus.get(k.toLowerCase());
      if (m != null) r = k === k.toUpperCase() ? m.toUpperCase() : (k[0] === k[0].toUpperCase() ? m[0].toUpperCase() + m.slice(1) : m);
    }
    if (r == null) {
      for (const p of plantillas) {
        if (!k.includes(p.ancla)) continue;
        const m = k.match(p.re);
        if (!m) continue;
        let n = 1;
        r = p.destino.replace(/\{\}/g, () => { const g = m[n++] ?? ""; return exactas.get(limpio(g)) ?? g; });
        break;
      }
    }
    if (r == null) {
      // un número delante de un texto conocido: «2 luces encendidas», «1 abierta»
      const m = k.match(/^([-+]?\d+(?:[.,]\d+)?)\s+(.+)$/);
      if (m) { const y = exactas.get(m[2]) ?? minus.get(m[2].toLowerCase()); if (y != null) r = m[1] + " " + y; }
    }
    if (r == null) {
      // textos hechos de trozos: «Encendido · hace 5 min», varias líneas…
      for (const sep of ["\n", " · ", " — ", " | "]) {
        if (!k.includes(sep.trim()) || !s.includes(sep)) continue;
        const partes = s.split(sep);
        if (partes.length < 2) continue;
        let alguna = false;
        const t = partes.map((x) => { const y = traducir(x); if (y != null) { alguna = true; return y; } return x.trim(); });
        if (alguna) { r = t.join(sep); break; }
      }
    }
    if (cache.size > 5000) cache.clear();
    cache.set(k, r);
    return r;
  }
  // para el código de las páginas que quiera traducir algo a mano (confirmaciones, avisos…)
  window.tr = (s) => (typeof s === "string" ? (traducir(s) ?? s) : s);

  function conEspacios(original, t) {
    const a = original.match(/^\s*/)[0], b = original.match(/\s*$/)[0];
    return a + t + b;
  }
  function noTocar(el) {
    for (let e = el; e; e = e.parentElement) {
      if (NO.has(e.tagName) || e.hasAttribute?.("data-no-traducir") || e.isContentEditable) return true;
    }
    return false;
  }
  function nodoTexto(n) {
    const v = n.nodeValue;
    if (!v || puestos.get(n) === v) return;
    if (n.parentElement && noTocar(n.parentElement)) return;
    const t = traducir(v);
    if (t != null && t !== limpio(v)) { const nv = conEspacios(v, t); puestos.set(n, nv); n.nodeValue = nv; }
  }
  function elemento(el) {
    if (noTocar(el)) return;
    for (const a of ATRIBUTOS) {
      const v = el.getAttribute(a);
      if (!v || el.dataset["tr_" + a.replace("-", "")] === v) continue;
      const t = traducir(v);
      if (t != null) { el.dataset["tr_" + a.replace("-", "")] = t; el.setAttribute(a, t); }
    }
    if (el.tagName === "INPUT" && /^(button|submit|reset)$/i.test(el.type) && el.value) {
      const t = traducir(el.value);
      if (t != null && t !== el.value) el.value = t;
    }
  }
  function recorrer(raiz) {
    if (raiz.nodeType === 3) return nodoTexto(raiz);
    if (raiz.nodeType !== 1 && raiz.nodeType !== 9 && raiz.nodeType !== 11) return;
    if (raiz.nodeType === 1) { if (noTocar(raiz)) return; elemento(raiz); }
    const w = document.createTreeWalker(raiz, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
    for (let n = w.nextNode(); n; n = w.nextNode()) n.nodeType === 3 ? nodoTexto(n) : elemento(n);
  }

  const raiz = document.documentElement;
  raiz.classList.add("idioma-cargando");
  const css = document.createElement("style");
  css.textContent = ".idioma-cargando body{visibility:hidden}";
  document.head.append(css);
  const mostrar = () => raiz.classList.remove("idioma-cargando");
  setTimeout(mostrar, 2500);  // sin diccionario a tiempo, mejor en español que en blanco

  const listo = fetch("/idiomas/" + IDIOMA + ".json", {cache: "no-cache"}).then((r) => r.json()).then(cargar).catch(() => {});

  function empezar() {
    recorrer(document.body);
    if (document.title) { const t = traducir(document.title); if (t) document.title = t; }
    mostrar();
    new MutationObserver((cambios) => {
      for (const c of cambios) {
        if (c.type === "characterData") nodoTexto(c.target);
        else if (c.type === "attributes") elemento(c.target);
        else for (const n of c.addedNodes) recorrer(n);
      }
    }).observe(document.body, {subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ATRIBUTOS.concat(["value"])});
  }
  const dom = new Promise((ok) => (document.readyState === "loading" ? document.addEventListener("DOMContentLoaded", ok) : ok()));
  Promise.all([listo, dom]).then(empezar);

  for (const f of ["alert", "confirm", "prompt"]) {
    const orig = window[f].bind(window);
    window[f] = (m, ...r) => orig(typeof m === "string" ? window.tr(m) : m, ...r);
  }
})();
