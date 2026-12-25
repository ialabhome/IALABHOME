package com.ialab.ialabtablet

import android.content.Context
import org.json.JSONObject
import java.util.Locale

/**
 * Idioma de la tablet: el de Android (español, inglés o portugués de Brasil).
 * Usa los mismos diccionarios que la página de IALABHOME (assets/idiomas, copiados de web/idiomas)
 * y traduce igual: exacta, sin mayúsculas y plantillas con huecos {}. Lo que no está, tal cual.
 */
object Idioma {
    @Volatile private var cargado = false
    private val exactas = HashMap<String, String>()
    private val minus = HashMap<String, String>()
    private val plantillas = ArrayList<Triple<Regex, String, Int>>()

    private fun limpio(s: String) = s.replace(Regex("\\s+"), " ").trim()

    @Synchronized
    fun cargar(ctx: Context) {
        if (cargado) return
        cargado = true
        val l = Locale.getDefault().language
        val idioma = when (l) { "pt" -> "pt-BR"; "en" -> "en"; else -> return }
        try {
            val txt = ctx.applicationContext.assets.open("idiomas/$idioma.json").bufferedReader(Charsets.UTF_8).use { it.readText() }
            val d = JSONObject(txt)
            for (k in d.keys()) {
                val v = d.optString(k)
                if (v.isEmpty() || k.startsWith("_")) continue
                val kk = limpio(k)
                if (!kk.contains("{}")) {
                    exactas[kk] = v
                    minus.putIfAbsent(kk.lowercase(), v)
                    continue
                }
                val trozos = kk.split("{}")
                if (trozos.maxOf { it.trim().length } < 2) continue
                val patron = trozos.joinToString("(.*?)") { Regex.escape(it).replace(" ", "\\E\\s+\\Q") }
                plantillas.add(Triple(Regex("^$patron$", RegexOption.DOT_MATCHES_ALL), v, trozos.joinToString("").trim().length))
            }
            plantillas.sortByDescending { it.third }
        } catch (_: Exception) {
        }
    }

    fun tr(s: String): String {
        if (exactas.isEmpty() && plantillas.isEmpty()) return s
        val k = limpio(s)
        exactas[k]?.let { return it }
        minus[k.lowercase()]?.let { m ->
            return if (k == k.uppercase()) m.uppercase() else if (k.first().isUpperCase()) m.replaceFirstChar { it.uppercase() } else m
        }
        for ((rx, destino, fijo) in plantillas) {
            if (fijo < 0.15 * k.length) continue
            val m = rx.find(k) ?: continue
            var n = 1
            return Regex("\\{\\}").replace(destino) {
                val g = m.groupValues.getOrElse(n++) { "" }.trim()
                Regex.escapeReplacement(exactas[g] ?: g)
            }
        }
        return s
    }
}
