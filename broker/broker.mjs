// Broker MQTT de IALABHOME (sustituye al Mosquitto del HASS).
// Puerto 1883 en toda la red de casa. Usuario/clave: los mismos que tenía el Mosquitto
// del HASS (usuario «mqtt»); IALABHOME los pasa por variables de entorno al arrancarlo,
// nunca quedan escritos en disco.
import net from "node:net";
import { Aedes } from "aedes";

const aedes = await Aedes.createBroker();

const PUERTO = Number(process.env.IALABHOME_MQTT_PUERTO || 1883);
const USUARIOS = JSON.parse(process.env.IALABHOME_MQTT_USUARIOS || "{}"); // {"mqtt": "clave"}

aedes.authenticate = (cliente, usuario, clave, hecho) => {
  const ok = usuario in USUARIOS && clave && clave.toString() === USUARIOS[usuario];
  if (!ok) console.log(`rechazado ${cliente ? cliente.id : "?"} usuario=${usuario}`);
  hecho(null, ok);
};
// Mosquitto deja que un puente publique su estado en $SYS/broker/connection/… (el puente del
// HASS de arriba lo hace al conectar). aedes por defecto lo prohíbe y corta la conexión:
// aquí se deja pasar, como en Mosquitto.
aedes.authorizePublish = (cliente, paquete, hecho) => hecho(null);
aedes.on("client", (c) => console.log(`conectado ${c.id}`));
aedes.on("clientDisconnect", (c) => console.log(`desconectado ${c.id}`));
aedes.on("clientError", (c, e) => console.log(`error de ${c ? c.id : "?"}: ${e.message}`));
aedes.on("connectionError", (c, e) => console.log(`conexión rota ${c ? c.id : "?"}: ${e.message}`));
aedes.on("subscribe", (subs, c) => { if (c && /puente|bridge/i.test(c.id)) console.log(`${c.id} se suscribe a ${subs.map((s) => s.topic + " q" + s.qos).join(", ")}`); });

const servidor = net.createServer(aedes.handle);
servidor.on("error", (e) => {
  console.log(`no puedo abrir el puerto ${PUERTO}: ${e.message}`);
  process.exit(1);
});
servidor.listen(PUERTO, "0.0.0.0", () => console.log(`broker MQTT escuchando en ${PUERTO}`));
