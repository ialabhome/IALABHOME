package com.ialab.ialabtablet

import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.Inet4Address
import java.net.NetworkInterface
import java.net.URL
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

/** Buscar la casa (IALABHOME) en la red y presentarse a ella. */
object Casa {
    /** Puertos donde suele estar IALABHOME (los mismos que mira la app del móvil). */
    val PUERTOS = intArrayOf(8123, 8124)

    data class Hallada(val direccion: String, val nombre: String)

    private fun pedir(url: String, cuerpo: String? = null, espera: Int = 1500): String? = try {
        val c = URL(url).openConnection() as HttpURLConnection
        c.connectTimeout = espera
        c.readTimeout = espera * 3
        if (cuerpo != null) {
            c.requestMethod = "POST"
            c.doOutput = true
            c.setRequestProperty("Content-Type", "application/json")
            c.outputStream.use { it.write(cuerpo.toByteArray()) }
        }
        val t = (if (c.responseCode in 200..299) c.inputStream else c.errorStream)?.bufferedReader()?.use { it.readText() }
        c.disconnect()
        t
    } catch (_: Exception) {
        null
    }

    fun saluda(direccion: String, espera: Int = 1500): Hallada? {
        val t = pedir("$direccion/api/hola", espera = espera) ?: return null
        return try {
            val j = JSONObject(t)
            if (j.optInt("ialabhome") == 1) Hallada(direccion, j.optString("nombre", "IALABHOME")) else null
        } catch (_: Exception) {
            null
        }
    }

    /** Las redes de casa de esta tablet: «192.168.0», «10.0.0»… */
    fun redes(): List<String> {
        val r = LinkedHashSet<String>()
        try {
            for (ni in NetworkInterface.getNetworkInterfaces()) {
                if (!ni.isUp || ni.isLoopback) continue
                for (a in ni.inetAddresses) {
                    if (a is Inet4Address && a.isSiteLocalAddress) r.add(a.hostAddress!!.substringBeforeLast('.'))
                }
            }
        } catch (_: Exception) {
        }
        return r.toList()
    }

    /** Mira las 254 direcciones de cada red de casa. Tarda unos segundos. */
    fun buscar(): List<Hallada> {
        val halladas = java.util.Collections.synchronizedList(ArrayList<Hallada>())
        val hilos = Executors.newFixedThreadPool(64)
        for (red in redes()) for (i in 1..254) for (p in PUERTOS) {
            hilos.execute { saluda("http://$red.$i:$p", 700)?.let { halladas.add(it) } }
        }
        hilos.shutdown()
        hilos.awaitTermination(40, TimeUnit.SECONDS)
        return halladas.distinctBy { it.direccion }
    }

    /** Lo que escribe a mano: con http y puerto se usa tal cual; una IP sola se prueba en los puertos de siempre. */
    fun deTexto(texto: String): Hallada? {
        var d = texto.trim().trimEnd('/')
        if (d.isEmpty()) return null
        if (!d.startsWith("http")) d = "http://$d"
        saluda(d, 3000)?.let { return it }
        val sinPuerto = Regex("^(https?://[^:/]+)$").find(d)?.groupValues?.get(1) ?: return null
        for (p in PUERTOS) saluda("$sinPuerto:$p", 3000)?.let { return it }
        return null
    }

    /** La tablet se presenta: la casa le da la página que tiene que enseñar y su MQTT. */
    fun emparejar(a: Ajustes, casa: Hallada, nombre: String): String? {
        val cuerpo = JSONObject().put("nombre", nombre).put("id", a.id).toString()
        val t = pedir("${casa.direccion}/api/tablet/emparejar", cuerpo, 4000) ?: return Idioma.tr("La casa no contesta.")
        return try {
            val j = JSONObject(t)
            if (!j.optBoolean("ok")) return j.optString("error", Idioma.tr("La casa no ha querido."))
            a.casa = casa.direccion
            a.nombreCasa = j.optString("nombre_casa", casa.nombre)
            a.nombre = nombre
            a.id = j.optString("id")
            a.url = j.optString("panel").ifEmpty { casa.direccion + "/" }
            val m = j.optJSONObject("mqtt")
            if (m != null) {
                a.mqttHost = m.optString("host").ifEmpty { URL(casa.direccion).host }
                a.mqttPuerto = m.optInt("puerto", 1883)
                a.mqttUsuario = m.optString("usuario")
                a.mqttClave = m.optString("clave")
                a.mqttBase = j.optString("base")
            }
            null
        } catch (e: Exception) {
            Idioma.tr("La casa ha contestado algo que no entiendo (¿IALABHOME sin actualizar?).")
        }
    }
}
