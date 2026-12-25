// Aspecto de toda la web: colores, redondeo y tamaño elegidos en «Editar → Colores». Lo cargan todas las páginas.
const TEMA_CLAVES = {bg: "Fondo", surf: "Tarjetas", surf2: "Botones y pestañas", borde: "Bordes",
                     texto: "Letra", muted: "Letra suave", acento: "Color principal", on: "Encendido"};
const TEMAS = {
  "Noche":     {bg: "#0b1220", surf: "#15213a", surf2: "#1b2a48", borde: "#243556", texto: "#eaf1fb", muted: "#8ea3bf", acento: "#38bdf8", on: "#fbbf24"},
  "Océano":    {bg: "#06202b", surf: "#0d3442", surf2: "#124556", borde: "#1c5a6e", texto: "#e8f7fb", muted: "#8fb8c4", acento: "#22d3ee", on: "#fbbf24"},
  "Bosque":    {bg: "#0c1a13", surf: "#163024", surf2: "#1c3d2e", borde: "#2a5540", texto: "#ecf7ef", muted: "#93b3a0", acento: "#4ade80", on: "#facc15"},
  "Atardecer": {bg: "#1f1013", surf: "#35191d", surf2: "#452026", borde: "#5e2c33", texto: "#fdf0ea", muted: "#c9a39a", acento: "#fb923c", on: "#fde047"},
  "Violeta":   {bg: "#140f24", surf: "#231a3d", surf2: "#2d2250", borde: "#40316e", texto: "#f1ecfd", muted: "#a79bc9", acento: "#a78bfa", on: "#fbbf24"},
  "Grafito":   {bg: "#111315", surf: "#1d2024", surf2: "#272b30", borde: "#383d44", texto: "#eef0f2", muted: "#9aa1a9", acento: "#60a5fa", on: "#fbbf24"},
  "Cristal":   {bg: "#06131f", surf: "#0b2233", surf2: "#0f3045", borde: "#1c6d85", texto: "#eafcff", muted: "#8fb9c7", acento: "#2ee6d6", on: "#fbbf24"},
  "Claro":     {bg: "#eef2f7", surf: "#ffffff", surf2: "#e3e9f2", borde: "#c9d3e0", texto: "#17212f", muted: "#5b6b80", acento: "#0369a1", on: "#d97706"},
};
const TEMA_BASE = "Noche";
let TEMA = {};
// la página que se está viendo: «ajustes», «entrar»… por su dirección; en el panel la pone app.js (temaPagina)
let TEMA_PAGINA = location.pathname.replace(/^\/|\.html$/g, "");

// los colores de una página: los generales y, encima, los suyos si los tiene
function temaColores(a, pagina = TEMA_PAGINA) {
  const p = a?.paginas?.[pagina] || {};
  return {...TEMAS[TEMA_BASE], ...(TEMAS[a?.tema] || {}), ...(a?.colores || {}), ...(TEMAS[p.tema] || {}), ...(p.colores || {})};
}
function temaPagina(clave) { TEMA_PAGINA = clave; temaAplicar(TEMA); }
function temaAplicar(a, pagina = TEMA_PAGINA) {
  TEMA = a && typeof a === "object" ? a : {};
  const r = document.documentElement.style, c = temaColores(TEMA, pagina);
  for (const k in TEMA_CLAVES) r.setProperty("--" + k, c[k]);
  // el tema que manda en esta página (el suyo o el general): los temas con efectos propios se enganchan a este nombre
  const raiz = document.documentElement.dataset;
  raiz.tema = TEMA?.paginas?.[pagina]?.tema || TEMA.tema || "";
  // agujas y bordes: lo que se eligió en Colores; sin elegir, los del tema
  raiz.agujas = TEMA.agujas || (raiz.tema === "Cristal" ? "cristal" : "clasica");
  raiz.bordes = TEMA.bordes || (raiz.tema === "Cristal" ? "doble" : "normal");
  if (TEMA.radio != null) r.setProperty("--radio", TEMA.radio + "px"); else r.removeProperty("--radio");
  r.zoom = TEMA.tamano && TEMA.tamano !== 100 ? TEMA.tamano / 100 : "";
}
async function temaGuardar(a) {
  const r = await fetch("/api/aspecto/guardar", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(a)});
  const j = await r.json();
  if (j.ok) { temaAplicar(j.aspecto); try { localStorage.setItem("ialabhome_aspecto", JSON.stringify(j.aspecto)); } catch (e) {} }
  return j;
}
(() => {
  try { temaAplicar(JSON.parse(localStorage.getItem("ialabhome_aspecto") || "{}")); } catch (e) {}   // al momento, sin parpadeo
  fetch("/api/aspecto").then(r => r.json()).then(a => {
    temaAplicar(a); try { localStorage.setItem("ialabhome_aspecto", JSON.stringify(a)); } catch (e) {}
  }).catch(() => {});
})();
