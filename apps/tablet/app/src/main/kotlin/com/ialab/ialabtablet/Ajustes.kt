package com.ialab.ialabtablet

import android.content.Context
import android.content.SharedPreferences

/** Todo lo que se puede cambiar desde la pantalla de ajustes. Nada viene puesto de fábrica:
 *  la casa, la página y el MQTT se rellenan al encontrar la casa (o a mano). */
class Ajustes(ctx: Context) {
    init { Idioma.cargar(ctx) }
    private val p: SharedPreferences = ctx.applicationContext.getSharedPreferences("ajustes", Context.MODE_PRIVATE)

    private fun t(k: String, d: String = "") = p.getString(k, d) ?: d
    private fun pon(k: String, v: Any) {
        val e = p.edit()
        when (v) {
            is String -> e.putString(k, v)
            is Boolean -> e.putBoolean(k, v)
            is Int -> e.putInt(k, v)
        }
        e.apply()
    }

    var casa: String get() = t("casa"); set(v) = pon("casa", v.trim().trimEnd('/'))
    var nombreCasa: String get() = t("nombre_casa"); set(v) = pon("nombre_casa", v)
    var url: String get() = t("url"); set(v) = pon("url", v.trim())
    /** La sesión de IALABHOME (cuando la casa pide contraseña): se entra una vez y se queda. */
    var sesion: String get() = t("sesion"); set(v) = pon("sesion", v.trim())
    var nombre: String get() = t("nombre"); set(v) = pon("nombre", v.trim())
    var id: String get() = t("id"); set(v) = pon("id", v)

    var mqtt: Boolean get() = p.getBoolean("mqtt", true); set(v) = pon("mqtt", v)
    var mqttHost: String get() = t("mqtt_host"); set(v) = pon("mqtt_host", v.trim())
    var mqttPuerto: Int get() = p.getInt("mqtt_puerto", 1883); set(v) = pon("mqtt_puerto", v)
    var mqttUsuario: String get() = t("mqtt_usuario"); set(v) = pon("mqtt_usuario", v.trim())
    var mqttClave: String get() = t("mqtt_clave"); set(v) = pon("mqtt_clave", v)
    var mqttBase: String get() = t("mqtt_base"); set(v) = pon("mqtt_base", v.trim().trim('/'))

    var camara: Boolean get() = p.getBoolean("camara", true); set(v) = pon("camara", v)
    /** 1 = hace falta moverse mucho · 10 = salta con muy poco. */
    var sensibilidad: Int get() = p.getInt("sensibilidad", 5); set(v) = pon("sensibilidad", v.coerceIn(1, 10))
    /** Cuánto sigue encendida la pantalla desde el último movimiento. */
    var segundos: Int get() = p.getInt("segundos", 30); set(v) = pon("segundos", v.coerceIn(5, 3600))
    var recargarAlVolver: Boolean get() = p.getBoolean("recargar_red", true); set(v) = pon("recargar_red", v)
    var wifiDespierto: Boolean get() = p.getBoolean("wifi_despierto", true); set(v) = pon("wifi_despierto", v)
    var arrancar: Boolean get() = p.getBoolean("arrancar", true); set(v) = pon("arrancar", v)
    var codigo: String get() = t("codigo"); set(v) = pon("codigo", v.trim())
    /** Dónde está el botón de ajustes: 0 abajo-derecha, 1 abajo-izquierda, 2 arriba-derecha, 3 arriba-izquierda. */
    var esquina: Int get() = p.getInt("esquina", 0); set(v) = pon("esquina", v.coerceIn(0, 3))
    var botonTenue: Boolean get() = p.getBoolean("boton_tenue", true); set(v) = pon("boton_tenue", v)
    /** 0 = que la página se ajuste sola al ancho. */
    var zoom: Int get() = p.getInt("zoom", 0); set(v) = pon("zoom", v.coerceIn(0, 400))

    /** El tamaño que la app ha calculado sola para que la página quepa entera (y para qué página). */
    var zoomSolo: Int get() = p.getInt("zoom_solo2", 0); set(v) = pon("zoom_solo2", v)
    var zoomSoloDe: String get() = t("zoom_solo_de2"); set(v) = pon("zoom_solo_de2", v)

    val lista: Boolean get() = url.isNotEmpty()
}
