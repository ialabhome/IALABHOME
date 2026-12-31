// Distribución del panel (Editar → Distribución): dónde va el menú y cómo se colocan las tarjetas.
// Se guarda con el aspecto de la web (/api/aspecto: «distribucion» y «fondo»); tema.js pone <html data-distribucion>
// y sus colores. Aquí: la ventana para elegirla, el fondo según la hora y la cabecera de Aurora con datos de la casa.

const DISTRIBUCIONES = [
  ["", "Como venía", "M0 0h100v9H0z M0 14h31v26H0z M34 14h32v26H34z M69 14h31v26H69z"],
  ["columnas", "Columnas", "M0 0h30v40H0z M35 0h30v40H35z M70 0h30v40H70z"],
  ["panoramica", "Panorámica", "M0 0h65v20H0z M70 0h30v20H70z M0 25h100v15H0z"],
  ["lateral", "Menú lateral", "M0 0h20v40H0z M25 0h75v18H25z M25 23h35v17H25z M65 23h35v17H65z"],
  ["lista", "Lista compacta", "M0 0h100v10H0z M0 15h100v10H0z M0 30h100v10H0z"],
  ["aurora", "Aurora", "M0 0h100v16H0z M0 20h30v20H0z M35 20h30v20H35z M70 20h30v20H70z"],
];
const DIST_FONDOS = [["auto", "Según la hora del día"], ["manana", "Mañana"], ["tarde", "Tarde"], ["noche", "Noche"], ["ninguno", "Sin imagen"]];


// Las cinco rutas corresponden a los dibujos del comparador, en su orden original.
const DIST_ARTE = {columnas:"01_Columnas",panoramica:"02_Panoramica",lateral:"03_Menu_lateral",lista:"04_Lista_compacta",aurora:"05_Aurora"};
function distImagen(clave, dibujo, carpeta="Dibujos", tipo="png") {
  const id = DIST_ARTE[clave];
  return id ? "/Candidatos/" + id + "/" + carpeta + "/" + id + "_" + dibujo + "." + tipo : "";
}
function distIconos(clave) {
  const iconos = {home:"Home",inicio:"Home",casa:"Home",autos:"Autos",automatizaciones:"Autos",solar:"Solar",camaras:"Camaras",salon:"Salon",cocina:"Cocina",dispositivos:"Dispositivos",luces:"Luces",consumo:"Consumo",persianas:"Persianas",scripts:"Scripts",floorplan:"Floorplan",plano:"Floorplan","que pasa":"Que_pasa",neuronas:"Neuronas"};
  const propias = {"-3":"que pasa","-4":"neuronas"};      // las de IALABHOME, por su número: valen en cualquier idioma
  for (const b of document.querySelectorAll("#vistas button")) {
    const k=propias[b.dataset.vista] || b.textContent.trim().normalize("NFD").replace(/[̀-ͯ]/g,"").toLowerCase();
    const src = clave && Object.hasOwn(iconos,k) ? distImagen(clave,"Icono_"+iconos[k],"Dibujos","svg") : "";
    let img=b.querySelector(".dist-icono");
    if(!src){img?.remove();continue}
    if(!img){img=document.createElement("img");img.alt="";img.className="dist-icono";b.prepend(img)}
    if(img.getAttribute("src")!==src)img.src=src;
  }
}

function distFondo(a = TEMA) {
  const f = a?.fondo || "auto";
  if (f === "ninguno") return "";
  if (f !== "auto") return f;
  const h = new Date().getHours();
  return h < 7 || h >= 21 ? "noche" : h < 14 ? "manana" : "tarde";
}

// lo llama tema.js cada vez que aplica el aspecto
function distAplicar(a = TEMA) {
  const f = distFondo(a);
  const id = DISTRIBUCIONES.find(([k]) => k === a?.distribucion)?.[0];
  distIconos(id);
  document.documentElement.style.setProperty("--dist-solar",id ? "url("+distImagen(id,"solar")+")":"none");
  document.documentElement.style.setProperty("--vista", id && ["manana","tarde","noche"].includes(f) ? `url(${distImagen(id,f)})` : "none");
  distCabecera();
}

// ---------- la cabecera de Aurora: la pestaña, la hora, el tiempo, las luces encendidas y lo que gasta la casa
let DIST_CASA_W = null;
function distResumen() {
  const ids = typeof E === "object" ? Object.keys(E) : [];
  const ahora = new Date().toLocaleTimeString(document.documentElement.lang || "es", {hour: "2-digit", minute: "2-digit"});
  const l1 = [ahora], l2 = [];
  const tiempo = ids.find(id => id.startsWith("weather.") && E[id] && E[id].estado && !["unavailable", "unknown"].includes(E[id].estado));
  if (tiempo) {
    const t = E[tiempo], at = t.attrs || {};
    if (at.temperature != null) l1.push(`${String(at.temperature).replace(".", ",")} ${at.temperature_unit || "°C"}`);
    l1.push(typeof T_TIEMPO === "object" && T_TIEMPO[t.estado] ? T_TIEMPO[t.estado] : t.estado);
  }
  const esLuz = id => E[id] && (id.startsWith("light.") || (typeof icono === "function" && /lightbulb/.test(icono(id))));
  const todas = ids.filter(esLuz), luces = todas.filter(id => E[id].estado === "on").length;
  if (todas.length) l2.push(luces === 1 ? "1 luz encendida" : `${luces} luces encendidas`);
  if (DIST_CASA_W != null) l2.push(`${Math.round(DIST_CASA_W).toLocaleString(IDIOMA_LOCALE)} W`);
  return l1.join(" · ") + (l2.length ? "\n" + l2.join(" · ") : "");
}
function distCabecera() {
  let c = document.getElementById("dist-cabecera");
  const main = document.getElementById("tablero");
  if (!TEMA?.distribucion || !distFondo() || !main) { if (c) c.remove(); return; }
  if (!c) {
    c = document.createElement("section"); c.id = "dist-cabecera"; c.setAttribute("aria-live", "polite");
    c.append(document.createElement("h1"), document.createElement("p"));
    main.before(c);
  }
  const pest = document.querySelector("#vistas button[aria-selected=true]");
  c.querySelector("h1").textContent = pest ? pest.textContent.trim() : "IALABHOME";
  c.querySelector("p").textContent = distResumen();
}
async function distConsumo() {
  if ((TEMA?.distribucion || "") !== "aurora") return;
  try {
    const s = await (await fetch("/api/solar")).json();
    DIST_CASA_W = s && s.ahora && typeof s.ahora.casa_w === "number" ? s.ahora.casa_w : null;
  } catch (e) { DIST_CASA_W = null; }
  distCabecera();
}

// ---------- Editar → Distribución
function editarDistribucion() {
  const antes = JSON.parse(JSON.stringify(TEMA || {})), a = JSON.parse(JSON.stringify(TEMA || {}));
  let m = document.getElementById("ed-distribucion");
  if (!m) { m = el("div", "ed-modal"); m.id = "ed-distribucion"; m.setAttribute("role", "dialog"); m.setAttribute("aria-label", "Distribución"); document.body.append(m); }
  let muestra="Meteo";
  const salir = () => { temaAplicar(antes); pintarVista(); m.remove(); };
  let mantener = false, conservarMedidores = true;
  const pintar = () => {
    temaAplicar(a);
    if (typeof pintarVista === "function") pintarVista();
    m.innerHTML = "";
    const caja = el("div", "ed-caja aspecto");
    caja.append(el("b", "", "Distribución"),
      el("small", "", "Dónde va el menú y cómo se colocan las tarjetas. Cada una trae sus colores; luego se pueden cambiar en «Colores»."));
    const selector=el("select");
    const capturas=["Home","Medidores","Floorplan","Solar","Camaras","Autos","Dispositivos"];
    for(const n of ["Meteo","Home","Medidores","Termostato","Consumo","Luces","Persianas","Multimedia","Floorplan","Solar","Camaras","Autos","Dispositivos","manana","tarde","noche"]){
      const o=document.createElement("option");o.value=n;o.textContent=({Camaras:"Cámaras",manana:"Mañana",tarde:"Tarde",noche:"Noche"})[n]||n;
      o.selected=n===muestra;selector.append(o);
    }
    const actualizar=()=>{for(const img of caja.querySelectorAll("img[data-dibujo]")){
      img.src=distImagen(img.dataset.dibujo,muestra,capturas.includes(muestra)?"Capturas":"Dibujos");
    }};
    selector.onchange=()=>{muestra=selector.value;actualizar()};
    caja.append(campo("Comparar dibujos",selector),el("small","","Imágenes de ejemplo. Elige un diseño para aplicarlo a tus datos."));
    const ops = el("div", "dist-opciones");
    for (const [clave, nombre, dibujo] of DISTRIBUCIONES) {
      const b = el("button", "", `<svg viewBox="0 0 100 40" aria-hidden="true"><path d="${dibujo}"/></svg><span>${esc(nombre)}</span>`);
      b.type = "button"; b.setAttribute("aria-pressed", String((a.distribucion || "") === clave));
      b.onclick = () => {
        if (clave) a.distribucion = clave; else delete a.distribucion;
        // con una distribución, sus colores; sin ella, vuelven los colores sueltos que había
        a.colores = clave && !mantener ? {} : JSON.parse(JSON.stringify(antes.colores || {}));
        pintar();
      };
      if(clave){
        const img=document.createElement("img");img.alt="";img.dataset.dibujo=clave;
        b.querySelector("svg").replaceWith(img);
        ops.append(b);
      }else{b.classList.add("dist-original");b.querySelector("svg").remove();caja.append(b)}

    }
    caja.append(ops);actualizar();
    if (a.distribucion && Object.keys(antes.colores || {}).length) {
      const l = el("label", "ed-campo"), c = el("input"); c.type = "checkbox"; c.checked = mantener;
      c.onchange = () => { mantener = c.checked; a.colores = mantener ? JSON.parse(JSON.stringify(antes.colores || {})) : {}; pintar(); };
      l.append(c, el("span", "", "Mantener mis colores sueltos (los que puse a mano en «Colores»)"));
      caja.append(l);
    }
    if (Object.keys(antes.medidores || {}).length) {
      const l = el("label", "ed-campo"), c = el("input");
      c.type = "checkbox"; c.checked = conservarMedidores;
      c.onchange = () => {
        conservarMedidores = c.checked;
        a.medidores = c.checked ? JSON.parse(JSON.stringify(antes.medidores)) : {};
        pintar();
      };
      l.append(c, document.createTextNode("Mantener mis medidores personalizados"));
      caja.append(l);
    }
    if (a.distribucion) {
      const q = el("select");
      for (const [v, t] of DIST_FONDOS) { const o = el("option", "", esc(t)); o.value = v; o.selected = (a.fondo || "auto") === v; q.append(o); }
      q.onchange = () => { if (q.value === "auto") delete a.fondo; else a.fondo = q.value; pintar(); };
      caja.append(campo("Foto de fondo", q));
    }
    const pie = el("div", "as-pie");
    const boton = (txt, cls, fn) => { const b = el("button", "btn " + cls, txt); b.type = "button"; b.onclick = fn; pie.append(b); };
    boton("Cancelar", "", salir);
    boton("Guardar", "primario", async () => {
      const j = await temaGuardar(a);
      if (j.ok) { m.remove(); aviso("Distribución guardada", true); distConsumo(); }
      else aviso("No se pudo guardar: " + (j.error || ""));
    });
    caja.append(pie); m.append(caja);
  };
  m.onclick = ev => { if (ev.target === m) salir(); };
  pintar();
}

(() => {
  distAplicar();
  distConsumo();
  setInterval(() => distAplicar(), 15000);
  setInterval(distConsumo, 60000);
  const nav = document.getElementById("vistas");
  if(nav)new MutationObserver(()=>distIconos(TEMA?.distribucion)).observe(nav,{childList:true});
  if (nav) nav.addEventListener("click", () => setTimeout(distCabecera, 0));
})();
