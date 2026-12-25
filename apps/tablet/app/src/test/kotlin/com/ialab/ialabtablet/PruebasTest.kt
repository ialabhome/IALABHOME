package com.ialab.ialabtablet

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.DataInputStream
import java.net.ServerSocket
import java.net.Socket
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit

/** Un servidor MQTT de mentira: apunta lo que le llega y deja cortar la conexión a propósito. */
class Falso(private val aceptar: Boolean = true) {
    val servidor = ServerSocket(0)
    val llegado = LinkedBlockingQueue<String>()
    @Volatile var actual: Socket? = null
    @Volatile var conexiones = 0
    private val hilo = Thread {
        try {
            while (true) {
                val s = servidor.accept()
                actual = s
                conexiones++
                Thread { atender(s) }.start()
            }
        } catch (_: Exception) {
        }
    }.also { it.isDaemon = true; it.start() }

    private fun largo(e: DataInputStream): Int {
        var n = 0; var m = 1
        while (true) { val d = e.readUnsignedByte(); n += (d and 127) * m; if (d and 128 == 0) return n; m *= 128 }
    }

    private fun atender(s: Socket) {
        try {
            val e = DataInputStream(s.getInputStream()); val o = s.getOutputStream()
            while (true) {
                val c = e.readUnsignedByte(); val n = largo(e); val b = ByteArray(n); e.readFully(b)
                when (c shr 4) {
                    1 -> { llegado.add("CONECTA " + String(b, Charsets.ISO_8859_1).filter { it.code in 32..126 }); o.write(byteArrayOf(0x20, 2, 0, if (aceptar) 0 else 5)); o.flush() }
                    3 -> { val lt = ((b[0].toInt() and 255) shl 8) or (b[1].toInt() and 255); llegado.add("PUBLICA " + String(b, 2, lt) + " " + String(b, 2 + lt, n - 2 - lt) + (if (c and 1 == 1) " R" else "")) }
                    8 -> { llegado.add("OYE " + String(b, 4, n - 5)); o.write(byteArrayOf(0x90.toByte(), 3, b[0], b[1], 0)); o.flush() }
                    12 -> { o.write(byteArrayOf(0xD0.toByte(), 0)); o.flush() }
                }
            }
        } catch (_: Exception) {
        }
    }

    fun manda(tema: String, carga: String) {
        val t = tema.toByteArray(); val c = carga.toByteArray()
        val o = actual!!.getOutputStream()
        o.write(byteArrayOf(0x30, (2 + t.size + c.size).toByte(), 0, t.size.toByte()) + t + c); o.flush()
    }

    fun espera(empieza: String, seg: Long = 12): String {
        val fin = System.currentTimeMillis() + seg * 1000
        while (System.currentTimeMillis() < fin) {
            val x = llegado.poll(200, TimeUnit.MILLISECONDS) ?: continue
            if (x.startsWith(empieza)) return x
        }
        throw AssertionError("no ha llegado «$empieza»")
    }
}

class PruebasTest {
    @Test fun mqtt_conecta_publica_oye_y_vuelve_sola_tras_un_corte() {
        val f = Falso()
        val ordenes = LinkedBlockingQueue<String>()
        val m = Mqtt("127.0.0.1", f.servidor.localPort, "usu", "cla", "tablet_1", "t/conexion", "t/orden") { ordenes.add(it) }
        m.publicar("t/estado", "{\"movimiento\":\"OFF\"}")     // antes de conectar: se guarda y sale al entrar
        m.arrancar()
        val c = f.espera("CONECTA")
        assertTrue(c, c.contains("tablet_1") && c.contains("usu") && c.contains("cla") && c.contains("t/conexion"))
        assertEquals("PUBLICA t/conexion {\"conectada\":\"ON\"} R", f.espera("PUBLICA t/conexion"))
        assertEquals("OYE t/orden", f.espera("OYE"))
        assertEquals("PUBLICA t/estado {\"movimiento\":\"OFF\"} R", f.espera("PUBLICA t/estado"))
        f.manda("t/orden", "despertar")
        assertEquals("despertar", ordenes.poll(5, TimeUnit.SECONDS))
        m.publicar("t/estado", "{\"movimiento\":\"ON\"}")
        assertEquals("PUBLICA t/estado {\"movimiento\":\"ON\"} R", f.espera("PUBLICA t/estado"))

        // Tres cortes seguidos (como el wifi que va y viene): vuelve cada vez y repite lo último
        for (i in 1..3) {
            f.actual!!.close()
            f.espera("CONECTA", 40)
            assertEquals("PUBLICA t/estado {\"movimiento\":\"ON\"} R", f.espera("PUBLICA t/estado"))
            f.manda("t/orden", "recargar")
            assertEquals("recargar", ordenes.poll(5, TimeUnit.SECONDS))
        }
        assertEquals(4, f.conexiones)
        val hilos = Thread.getAllStackTraces().keys.count { it.name == "mqtt" }
        assertEquals("un solo hilo de MQTT, no uno por reconexión", 1, hilos)
        m.parar()
    }

    @Test fun mqtt_dice_claro_si_la_clave_no_vale() {
        val f = Falso(aceptar = false)
        val m = Mqtt("127.0.0.1", f.servidor.localPort, "usu", "mala", "t", "t/conexion", "") {}
        m.arrancar()
        f.espera("CONECTA")
        Thread.sleep(500)
        assertEquals("el MQTT no acepta el usuario o la clave", m.error)
        assertTrue(!m.conectado)
        m.parar()
    }

    @Test fun movimiento_no_confunde_un_cambio_de_luz_con_alguien() {
        val n = Movimiento.ANCHO * Movimiento.ALTO
        val quieto = IntArray(n) { 100 + (it % 7) }
        assertEquals(0, Movimiento.nivel(quieto, quieto))
        assertEquals("toda la imagen más clara = la luz, no una persona", 0, Movimiento.nivel(quieto, IntArray(n) { quieto[it] + 40 }))
        val persona = quieto.copyOf().also { for (i in 0 until n / 5) it[i] += 60 }   // una quinta parte cambia
        assertTrue(Movimiento.nivel(quieto, persona) in 15..25)
        assertTrue(Movimiento.umbral(1) > Movimiento.umbral(5) && Movimiento.umbral(5) > Movimiento.umbral(10))
        assertTrue(Movimiento.nivel(quieto, persona) >= Movimiento.umbral(5))
    }
}
