package com.ialab.ialabtablet

import java.io.ByteArrayOutputStream
import java.io.DataInputStream
import java.io.OutputStream
import java.net.InetSocketAddress
import java.net.Socket

/** Un MQTT 3.1.1 pequeño y propio: conectar, publicar, oír un tema y volver a conectar sola
 *  las veces que haga falta. Un solo hilo y un solo enchufe: si la red se va, se cierra todo y
 *  se empieza de cero (nada se acumula entre intentos). */
class Mqtt(
    private val host: String, private val puerto: Int, private val usuario: String, private val clave: String,
    private val cliente: String, private val temaVida: String, private val temaOrdenes: String,
    private val alOrden: (String) -> Unit,
) {
    @Volatile private var vivo = true
    @Volatile private var salida: OutputStream? = null
    @Volatile var conectado = false
        private set
    @Volatile var error = ""
        private set
    private val ultimo = LinkedHashMap<String, String>()   // lo último de cada tema, para repetirlo al volver
    private var hilo: Thread? = null
    private var enchufe: Socket? = null

    fun arrancar() {
        hilo = Thread({ bucle() }, "mqtt").also { it.isDaemon = true; it.start() }
    }

    fun parar() {
        vivo = false
        try { enchufe?.close() } catch (_: Exception) {}
        hilo?.interrupt()
    }

    fun publicar(tema: String, carga: String) {
        synchronized(ultimo) { ultimo[tema] = carga }
        if (conectado) Thread { try { manda(paquetePublicar(tema, carga, true)) } catch (_: Exception) {} }.start()
    }

    private fun bucle() {
        var espera = 3000L
        while (vivo) {
            try {
                sesion()
                espera = 3000L
            } catch (e: Exception) {
                error = e.message ?: e.javaClass.simpleName
            }
            conectado = false
            salida = null
            try { enchufe?.close() } catch (_: Exception) {}
            if (!vivo) break
            try { Thread.sleep(espera) } catch (_: InterruptedException) { break }
            espera = (espera * 2).coerceAtMost(30000L)
        }
    }

    private fun sesion() {
        val s = Socket()
        enchufe = s
        s.connect(InetSocketAddress(host, puerto), 8000)
        s.soTimeout = 20000
        val entra = DataInputStream(s.getInputStream())
        salida = s.getOutputStream()
        manda(paqueteConectar())
        val cab = entra.readUnsignedByte()
        val largo = leeLargo(entra)
        val cuerpo = ByteArray(largo); entra.readFully(cuerpo)
        if (cab shr 4 != 2 || largo < 2 || cuerpo[1].toInt() != 0) {
            throw IllegalStateException(if (largo >= 2 && (cuerpo[1].toInt() == 4 || cuerpo[1].toInt() == 5)) Idioma.tr("el MQTT no acepta el usuario o la clave") else Idioma.tr("el MQTT ha rechazado la conexión"))
        }
        error = ""
        conectado = true
        manda(paquetePublicar(temaVida, "{\"conectada\":\"ON\"}", true))
        if (temaOrdenes.isNotEmpty()) manda(paqueteSuscribir(temaOrdenes))
        val pendientes = synchronized(ultimo) { ultimo.toMap() }
        for ((t, c) in pendientes) manda(paquetePublicar(t, c, true))
        var ultimoPing = System.currentTimeMillis()
        while (vivo) {
            val c = try { entra.readUnsignedByte() } catch (_: java.net.SocketTimeoutException) { -1 }
            if (c >= 0) {
                val n = leeLargo(entra)
                val b = ByteArray(n); entra.readFully(b)
                if (c shr 4 == 3 && n >= 2) {   // PUBLISH que llega (calidad 0)
                    val lt = ((b[0].toInt() and 255) shl 8) or (b[1].toInt() and 255)
                    if (2 + lt <= n) alOrden(String(b, 2 + lt, n - 2 - lt, Charsets.UTF_8))
                }
            }
            if (System.currentTimeMillis() - ultimoPing > 25000) {
                manda(byteArrayOf(0xC0.toByte(), 0))
                ultimoPing = System.currentTimeMillis()
            }
        }
    }

    @Synchronized private fun manda(b: ByteArray) {
        val o = salida ?: throw IllegalStateException(Idioma.tr("sin conexión"))
        o.write(b); o.flush()
    }

    private fun leeLargo(e: DataInputStream): Int {
        var n = 0; var mult = 1
        while (true) {
            val d = e.readUnsignedByte()
            n += (d and 127) * mult
            if (d and 128 == 0) return n
            mult *= 128
            if (mult > 128 * 128 * 128) throw IllegalStateException("paquete MQTT mal formado")
        }
    }

    private fun texto(o: ByteArrayOutputStream, t: String) {
        val b = t.toByteArray(Charsets.UTF_8)
        o.write(b.size shr 8); o.write(b.size and 255); o.write(b)
    }

    private fun paquete(tipo: Int, cuerpo: ByteArray): ByteArray {
        val o = ByteArrayOutputStream()
        o.write(tipo)
        var n = cuerpo.size
        do {
            var d = n % 128
            n /= 128
            if (n > 0) d = d or 128
            o.write(d)
        } while (n > 0)
        o.write(cuerpo)
        return o.toByteArray()
    }

    private fun paqueteConectar(): ByteArray {
        val o = ByteArrayOutputStream()
        texto(o, "MQTT"); o.write(4)
        var banderas = 0x02 or 0x04 or 0x20            // sesión limpia + testamento retenido
        if (usuario.isNotEmpty()) banderas = banderas or 0x80
        if (clave.isNotEmpty()) banderas = banderas or 0x40
        o.write(banderas); o.write(0); o.write(60)     // «sigo aquí» cada 60 s
        texto(o, cliente)
        texto(o, temaVida); texto(o, "{\"conectada\":\"OFF\"}")
        if (usuario.isNotEmpty()) texto(o, usuario)
        if (clave.isNotEmpty()) texto(o, clave)
        return paquete(0x10, o.toByteArray())
    }

    private fun paquetePublicar(tema: String, carga: String, retenido: Boolean): ByteArray {
        val o = ByteArrayOutputStream()
        texto(o, tema); o.write(carga.toByteArray(Charsets.UTF_8))
        return paquete(0x30 or (if (retenido) 1 else 0), o.toByteArray())
    }

    private fun paqueteSuscribir(tema: String): ByteArray {
        val o = ByteArrayOutputStream()
        o.write(0); o.write(1); texto(o, tema); o.write(0)
        return paquete(0x82, o.toByteArray())
    }
}
