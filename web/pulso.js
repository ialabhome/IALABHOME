"use strict";

const pulso = (() => {
  const canales = {
    movimiento: {nombre: "Movimiento", icono: "motion-sensor", color: "#52e3bd", x: .20, y: .29},
    comunicaciones: {nombre: "Comunicaciones", icono: "access-point", color: "#58c9ff", x: .78, y: .25},
    energia: {nombre: "Consumo", icono: "flash-outline", color: "#ffcb79", x: .83, y: .63},
    dispositivos: {nombre: "Dispositivos", icono: "power-plug-outline", color: "#ae9dff", x: .24, y: .76},
    autos: {nombre: "Automatizaciones", icono: "robot-outline", color: "#ff93bd", x: .62, y: .83},
  };
  const movimiento = /^(motion|occupancy|presence|door|window|opening|garage_door|vibration)$/;
  const aparatos = new Set(["light", "switch", "fan", "cover", "climate", "lock", "media_player", "siren", "humidifier", "vacuum"]);
  const formato = new Intl.NumberFormat(IDIOMA_LOCALE, {maximumFractionDigits: 1});
  const reloj = new Intl.DateTimeFormat(IDIOMA_LOCALE, {hour: "2-digit", minute: "2-digit", second: "2-digit"});
  const reducida = matchMedia("(prefers-reduced-motion: reduce)");
  const historial = [];
  const segundos = new Map();
  const destellos = new Map();
  let vista, filtro = "", estadoConexion = "Conectando";

  function clasificar(m, anterior) {
    if (m.tipo === "traza") {
      const auto = m.linea.match(/^\d\d:\d\d:\d\d AUTOS · «(.+?)» salta: (.+)$/);
      if (auto) return ["autos", auto[1], auto[2]];
      if (/\b(conectad[oa]|desconectad[oa]|sin conexión|reintento)\b/i.test(m.linea)) {
        return ["comunicaciones", "Conexión", m.linea.slice(9)];
      }
      return null;
    }
    if (m.tipo !== "estado" || ["copia", "nada", "zigbee-espera"].includes(m.fuente)) return null;
    const dominio = m.id.split(".")[0];
    const clase = m.attrs?.device_class || "";
    const cambio = anterior?.estado !== m.estado;
    const texto = {on: "Activado", off: "Desactivado", unavailable: "No disponible", unknown: "Desconocido"}[m.estado]
      || String(m.estado ?? "Sin estado");
    const nombre = m.nombre || m.id;
    if (dominio === "automation" && anterior && m.attrs?.last_triggered && m.attrs.last_triggered !== anterior.attrs?.last_triggered) {
      return ["autos", nombre, "Automatización ejecutada"];
    }
    if (dominio === "binary_sensor" && movimiento.test(clase) && cambio) {
      const abierto = /door|window|opening/.test(clase);
      const detalle = m.estado === "on" ? (abierto ? "Apertura detectada" : "Actividad detectada")
        : m.estado === "off" ? (abierto ? "Cierre detectado" : "Sensor en reposo") : texto;
      return ["movimiento", nombre, detalle];
    }
    if (dominio === "sensor" && (clase === "power" || /^(w|kw)$/i.test(m.attrs?.unit_of_measurement || "")) && cambio) {
      return ["energia", nombre, `${texto} ${m.attrs?.unit_of_measurement || ""}`.trim()];
    }
    if (aparatos.has(dominio) && cambio) return ["dispositivos", nombre, texto];
    return ["comunicaciones", nombre, m.fuente === "zigbee" ? "Datos recibidos por Zigbee" : "Datos recibidos"];
  }

  function recibir(m, anterior) {
    const datos = clasificar(m, anterior);
    if (!datos) return;
    const [canal, nombre, detalle] = datos;
    const marca = Date.now();
    const segundo = Math.floor(marca / 1000);
    segundos.set(segundo, (segundos.get(segundo) || 0) + 1);
    for (const anterior of segundos.keys()) {
      if (anterior > segundo - 60) break;
      segundos.delete(anterior);
    }
    historial.unshift({canal, nombre, detalle, marca});
    recortar(canal);
    destellos.set(canal, performance.now());
    if (vista && !vista.actualizacion) {
      const actual = vista;
      actual.actualizacion = setTimeout(() => {
        actual.actualizacion = null;
        if (vista === actual) actualizarLista();
      }, 150);
    }
  }

  // cada canal guarda los suyos: los «datos recibidos» (cientos por minuto) no echan a los de movimiento
  const POR_CANAL = 40;
  function recortar(canal) {
    let n = 0;
    for (let i = 0; i < historial.length; i++) {
      if (historial[i].canal === canal && ++n > POR_CANAL) historial.splice(i--, 1);
    }
  }

  // al abrir, lo último que ya pasó (lo guarda la casa): la lista no empieza vacía
  let cargado = false;
  async function cargarReciente() {
    if (cargado) return;
    cargado = true;
    try {
      const j = await (await fetch("/api/pulso/reciente")).json();
      for (const s of j.sucesos || []) {
        const marca = Math.round((s.t || 0) * 1000);
        if (!canales[s.canal] || historial.some(e => e.canal === s.canal && e.nombre === s.nombre && Math.abs(e.marca - marca) < 2000)) continue;
        historial.push({canal: s.canal, nombre: s.nombre, detalle: s.detalle, marca});
      }
      historial.sort((a, b) => b.marca - a.marca);
      for (const canal of Object.keys(canales)) recortar(canal);
      if (vista) actualizarLista();
    } catch (_) { cargado = false; }
  }

  function conexion(estado) {
    estadoConexion = estado;
    if (vista) {
      vista.estado.textContent = estado;
      vista.estado.dataset.conectado = String(estado === "En directo");
    }
  }

  function actualizarLista() {
    const {lista, contador} = vista;
    const recientes = historial.filter(e => !filtro || e.canal === filtro).slice(0, 9);
    const desde = Math.floor(Date.now() / 1000) - 60;
    contador.textContent = [...segundos].reduce((total, [segundo, valor]) => segundo > desde ? total + valor : total, 0);
    lista.replaceChildren();
    if (!recientes.length) {
      const vacio = document.createElement("li");
      vacio.className = "pulso-vacio";
      vacio.textContent = filtro ? `Sin actividad de «${canales[filtro].nombre}» en las últimas 24 horas.` : "Esperando actividad…";
      lista.append(vacio);
    }
    for (const evento of recientes) {
      const canal = canales[evento.canal];
      const fila = document.createElement("li");
      fila.style.setProperty("--canal", canal.color);
      const icono = document.createElement("i");
      icono.className = `mdi mdi-${canal.icono}`;
      icono.setAttribute("aria-hidden", "true");
      const texto = document.createElement("div");
      const nombre = document.createElement("strong");
      const detalle = document.createElement("span");
      nombre.textContent = evento.nombre;
      detalle.textContent = evento.detalle;
      texto.append(nombre, detalle);
      const hora = document.createElement("time");
      hora.dateTime = new Date(evento.marca).toISOString();
      const otroDia = new Date(evento.marca).toDateString() !== new Date().toDateString();
      hora.textContent = (otroDia ? "ayer " : "") + reloj.format(evento.marca);
      fila.append(icono, texto, hora);
      lista.append(fila);
    }
    for (const boton of vista.botones) boton.setAttribute("aria-pressed", String(boton.dataset.canal === filtro));
  }

  async function leerPotencia(actual) {
    if (actual.solicitud) return;
    const solicitud = actual.solicitud = new AbortController();
    try {
      const r = await fetch("/api/solar/ahora", {signal: solicitud.signal});
      if (!r.ok) throw new Error("Sin telemetría");
      const datos = await r.json();
      if (vista !== actual) return;
      for (const [clave, nodo] of Object.entries(actual.medidas)) {
        const n = datos[clave];
        nodo.textContent = Number.isFinite(n) ? `${formato.format(n)} W` : "—";
      }
    } catch (_) {
      if (vista === actual) for (const nodo of Object.values(actual.medidas)) nodo.textContent = "—";
    } finally {
      actual.solicitud = null;
    }
  }

  // ---------- el centro: una red de neuronas. Cada aviso de la casa entra por su canal,
  // enciende una neurona y la señal salta de neurona en neurona por las sinapsis.
  function azar(semilla) {
    return () => {
      semilla |= 0; semilla = semilla + 0x6D2B79F5 | 0;
      let x = Math.imul(semilla ^ semilla >>> 15, 1 | semilla);
      x = x + Math.imul(x ^ x >>> 7, 61 | x) ^ x;
      return ((x ^ x >>> 14) >>> 0) / 4294967296;
    };
  }
  const red = (() => {
    const al = azar(20261213), neuronas = [];
    neuronas.push({x: 0, y: 0, base: 1.6});                 // la del centro: la casa
    while (neuronas.length < 80) {
      const a = al() * Math.PI * 2, d = Math.sqrt(al()) * 1.18;
      const x = Math.cos(a) * d * 1.45, y = Math.sin(a) * d;
      if (neuronas.every(n => Math.hypot(n.x - x, n.y - y) > .17)) neuronas.push({x, y, base: .7 + al() * .6});
    }
    const sinapsis = [], vecinos = neuronas.map(() => []);
    neuronas.forEach((n, i) => {
      neuronas.map((m, k) => [k, Math.hypot(n.x - m.x, n.y - m.y)]).filter(([k]) => k !== i)
        .sort((a, b) => a[1] - b[1]).slice(0, 3).forEach(([k]) => {
          if (!vecinos[i].includes(k)) { vecinos[i].push(k); vecinos[k].push(i); sinapsis.push([i, k]); }
        });
    });
    return {neuronas, sinapsis, vecinos, al};
  })();
  const disparos = new Map();       // neurona → {t, color}
  const senales = [];               // {de, a, t0, dur, color, saltos} (de = -1: entra desde un canal)
  const ultimaEntrada = new Map();

  function puntoNeurona(i, cx, cy, r) {
    const n = red.neuronas[i];
    return [cx + n.x * r, cy + n.y * r];
  }

  function entrada(clave, t) {
    if (t - (ultimaEntrada.get(clave) ?? -1e9) < 260 || senales.length > 90) return;   // muchas a la vez: no se satura
    ultimaEntrada.set(clave, t);
    const c = canales[clave];
    if (!vista) return;
    const {ancho, alto} = vista, cx = ancho / 2, cy = alto * .47, r = Math.min(ancho, alto) * .27;
    const x = ancho * c.x, y = alto * c.y;
    let mejor = 1, dist = 1e9;
    red.neuronas.forEach((n, i) => {
      const [nx, ny] = puntoNeurona(i, cx, cy, r);
      const d = Math.hypot(nx - x, ny - y);
      if (d < dist) { dist = d; mejor = i; }
    });
    senales.push({de: -1, ox: c.x, oy: c.y, a: mejor, t0: t, dur: 650, color: c.color, saltos: 4});
  }

  function dibujar(t) {
    if (!vista) return;
    const {lienzo, ctx, ancho, alto} = vista;
    if (!ctx || !ancho || !alto) return;
    const quieto = reducida.matches;
    const cx = ancho / 2, cy = alto * .47;
    const r = Math.min(ancho, alto) * .27;
    ctx.clearRect(0, 0, ancho, alto);

    // lo que ha llegado de la casa desde el último dibujo
    for (const [clave, marca] of destellos) if (!vista.vistos?.has(clave + marca)) {
      (vista.vistos ??= new Set()).add(clave + marca);
      entrada(clave, t);
    }
    if (vista.vistos?.size > 400) vista.vistos.clear();
    // en reposo, la red «piensa» sola, flojito
    if (!quieto && red.al() < .025) disparos.set(Math.floor(red.al() * red.neuronas.length), {t, color: "#7fdcff", suave: true});

    // los canales, unidos a la red con un hilo
    for (const [clave, canal] of Object.entries(canales)) {
      const x = ancho * canal.x, y = alto * canal.y;
      const edad = (t - (destellos.get(clave) ?? -10000)) / 2300;
      const brillo = edad >= 0 && edad < 1 ? 1 - edad : 0;
      ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(cx + (x - cx) * .55, cy + (y - cy) * .55);
      ctx.strokeStyle = canal.color; ctx.globalAlpha = .12 + brillo * .4; ctx.lineWidth = 1; ctx.stroke();
    }

    // sinapsis
    ctx.lineWidth = 1;
    for (const [i, k] of red.sinapsis) {
      const [x1, y1] = puntoNeurona(i, cx, cy, r), [x2, y2] = puntoNeurona(k, cx, cy, r);
      const fi = disparos.get(i), fk = disparos.get(k);
      const vivo = Math.max(fi ? 1 - (t - fi.t) / 900 : 0, fk ? 1 - (t - fk.t) / 900 : 0, 0);
      ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2);
      ctx.strokeStyle = vivo ? (fi?.color || fk?.color) : "#5f86b4";
      ctx.globalAlpha = .2 + vivo * .55;
      ctx.stroke();
    }

    // señales que viajan
    for (let n = senales.length - 1; n >= 0; n--) {
      const s = senales[n], p = (t - s.t0) / s.dur;
      const [xa, ya] = puntoNeurona(s.a, cx, cy, r);
      const [xo, yo] = s.de < 0 ? [ancho * s.ox, alto * s.oy] : puntoNeurona(s.de, cx, cy, r);
      if (p >= 1 || quieto) {
        senales.splice(n, 1);
        disparos.set(s.a, {t, color: s.color});
        if (s.saltos > 0) {
          const v = red.vecinos[s.a].filter(k => k !== s.de);
          for (let m = 0; m < Math.min(v.length, s.saltos > 2 ? 2 : 1); m++) {
            const k = v[Math.floor(red.al() * v.length)];
            senales.push({de: s.a, a: k, t0: t + red.al() * 80, dur: 260 + red.al() * 220, color: s.color, saltos: s.saltos - 1});
          }
        }
        continue;
      }
      if (p < 0) continue;
      const x = xo + (xa - xo) * p, y = yo + (ya - yo) * p;
      ctx.globalAlpha = 1;
      ctx.beginPath(); ctx.arc(x, y, 2.6, 0, Math.PI * 2);
      ctx.fillStyle = s.color; ctx.shadowColor = s.color; ctx.shadowBlur = 12; ctx.fill(); ctx.shadowBlur = 0;
    }

    // neuronas
    red.neuronas.forEach((nn, i) => {
      const [x, y] = puntoNeurona(i, cx, cy, r);
      const f = disparos.get(i);
      let vivo = f ? 1 - (t - f.t) / (f.suave ? 1400 : 1100) : 0;
      if (vivo <= 0) { vivo = 0; if (f) disparos.delete(i); }
      if (f?.suave) vivo *= .45;
      const radio = (i === 0 ? 7 : 2.3 * nn.base) + vivo * 3.5;
      ctx.globalAlpha = .55 + vivo * .45;
      ctx.beginPath(); ctx.arc(x, y, radio, 0, Math.PI * 2);
      ctx.fillStyle = vivo ? f.color : (i === 0 ? "#9affea" : "#8fb4dd");
      if (vivo || i === 0) { ctx.shadowColor = ctx.fillStyle; ctx.shadowBlur = 8 + vivo * 18; }
      ctx.fill(); ctx.shadowBlur = 0;
    });
    ctx.globalAlpha = 1;
    if (!quieto && lienzo.isConnected) vista.frame = requestAnimationFrame(dibujar);
  }

  function ajustar(actual) {
    if (vista !== actual || !actual.ctx) return;
    const caja = actual.lienzo.getBoundingClientRect();
    const escala = Math.min(devicePixelRatio || 1, 2);
    actual.ancho = caja.width;
    actual.alto = caja.height;
    actual.lienzo.width = Math.round(caja.width * escala);
    actual.lienzo.height = Math.round(caja.height * escala);
    actual.ctx.setTransform(escala, 0, 0, escala, 0, 0);
    reiniciarDibujo();
  }

  function reiniciarDibujo() {
    if (!vista) return;
    cancelAnimationFrame(vista.frame);
    dibujar(performance.now());
  }

  function abrir(main) {
    if (vista && vista.raiz.isConnected) return;
    const raiz = document.createElement("section");
    raiz.className = "pulso";
    raiz.innerHTML = `
      <div class="pulso-cabecera">
        <div><h1>Las neuronas de la casa</h1><p>La actividad de IALABHOME, en tiempo real.</p></div>
        <span class="pulso-conexion" role="status"></span>
      </div>
      <div class="pulso-rejilla">
        <div class="pulso-mapa">
          <canvas aria-hidden="true"></canvas>
                    <div class="pulso-nodos" aria-label="Filtrar por tipo de actividad"></div>
        </div>
        <section class="pulso-canal" aria-labelledby="pulso-actividad-titulo">
          <div class="pulso-canal-cab"><h2 id="pulso-actividad-titulo">Actividad reciente</h2>
            <button type="button" class="pulso-todas" data-canal="">Todas</button></div>
          <ol class="pulso-lista"></ol>
        </section>
      </div>
      <div class="pulso-medidas">
        <div><i class="mdi mdi-flash-outline" aria-hidden="true"></i><span>Consumo de la casa</span><strong data-medida="casa_w">—</strong></div>
        <div><i class="mdi mdi-solar-power" aria-hidden="true"></i><span>Producción solar</span><strong data-medida="placas_w">—</strong></div>
        <div><i class="mdi mdi-access-point" aria-hidden="true"></i><span>Eventos registrados · último minuto</span><strong class="pulso-contador">0</strong></div>
      </div>`;
    main.className = "panel tablero-pulso";
    main.removeAttribute("aria-live");
    main.replaceChildren(raiz);
    const nodos = raiz.querySelector(".pulso-nodos");
    for (const [clave, canal] of Object.entries(canales)) {
      const boton = document.createElement("button");
      boton.type = "button";
      boton.className = "pulso-nodo";
      boton.dataset.canal = clave;
      boton.style.setProperty("--x", `${canal.x * 100}%`);
      boton.style.setProperty("--y", `${canal.y * 100}%`);
      boton.style.setProperty("--canal", canal.color);
      boton.innerHTML = `<i class="mdi mdi-${canal.icono}" aria-hidden="true"></i><span>${canal.nombre}</span>`;
      nodos.append(boton);
    }
    const lienzo = raiz.querySelector("canvas");
    const botones = [...raiz.querySelectorAll("button[data-canal]")];
    const actual = vista = {
      raiz, lienzo, ctx: lienzo.getContext("2d"), botones,
      estado: raiz.querySelector(".pulso-conexion"), lista: raiz.querySelector(".pulso-lista"),
      contador: raiz.querySelector(".pulso-contador"),
      medidas: Object.fromEntries([...raiz.querySelectorAll("[data-medida]")].map(n => [n.dataset.medida, n])),
    };
    for (const boton of botones) boton.onclick = () => {
      filtro = filtro === boton.dataset.canal ? "" : boton.dataset.canal;
      actualizarLista();
    };
    conexion(estadoConexion);
    actualizarLista();
    cargarReciente();
    actual.observador = new ResizeObserver(() => ajustar(actual));
    actual.observador.observe(lienzo);
    reducida.addEventListener("change", reiniciarDibujo);
    actual.reloj = setInterval(() => {
      actualizarLista();
      leerPotencia(actual);
    }, 5000);
    leerPotencia(actual);
  }

  function cerrar() {
    if (!vista) return;
    const anterior = vista;
    vista = null;
    anterior.raiz.parentElement?.setAttribute("aria-live", "polite");
    anterior.observador.disconnect();
    clearInterval(anterior.reloj);
    clearTimeout(anterior.actualizacion);
    cancelAnimationFrame(anterior.frame);
    anterior.solicitud?.abort();
    reducida.removeEventListener("change", reiniciarDibujo);
  }

  return {abrir, cerrar, recibir, conexion};
})();
