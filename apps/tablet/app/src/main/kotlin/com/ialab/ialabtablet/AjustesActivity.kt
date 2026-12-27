package com.ialab.ialabtablet

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.graphics.Color
import android.graphics.Typeface
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.text.InputType
import android.view.View
import android.view.ViewGroup
import android.widget.AdapterView
import android.widget.ArrayAdapter
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.SeekBar
import android.widget.Spinner
import android.widget.Switch
import android.widget.TextView

/** Los ajustes, en llano. Lo primero es encontrar la casa: lo demás se rellena solo. */
class AjustesActivity : Activity() {
    private lateinit var a: Ajustes
    private lateinit var lista: LinearLayout
    private val mano = Handler(Looper.getMainLooper())
    private lateinit var estadoCasa: TextView
    private lateinit var enVivo: TextView
    private lateinit var cNombre: EditText
    private lateinit var cCasa: EditText
    private lateinit var cToken: EditText
    private lateinit var cUrl: EditText
    private lateinit var cZoom: EditText
    private lateinit var cSegundos: EditText
    private lateinit var cCodigo: EditText
    private lateinit var cHost: EditText
    private lateinit var cPuerto: EditText
    private lateinit var cUsuario: EditText
    private lateinit var cClave: EditText
    private lateinit var cBase: EditText
    private lateinit var sCamara: Switch
    private lateinit var sRecargar: Switch
    private lateinit var sWifi: Switch
    private lateinit var sMqtt: Switch
    private lateinit var sArrancar: Switch
    private lateinit var sTenue: Switch
    private lateinit var barra: SeekBar
    private lateinit var esquina: Spinner
    private var buscando = false

    private val ronda = object : Runnable {
        override fun run() {
            val cam = when {
                !a.camara -> Idioma.tr("Cámara: apagada.")
                Vigia.camaraDice.isNotEmpty() -> Idioma.tr("Cámara: ${Vigia.camaraDice}.")
                else -> Idioma.tr("Cámara: ve un movimiento de ${Vigia.nivel} (salta a partir de ${Movimiento.umbral(barra.progress + 1)}).")
            }
            enVivo.text = "$cam\nMQTT de la casa: ${Vigia.mqttDice.ifEmpty { "—" }}."
            mano.postDelayed(this, 700)
        }
    }

    override fun onCreate(b: Bundle?) {
        super.onCreate(b)
        title = Idioma.tr("Ajustes de la tablet")
        a = Ajustes(this)
        lista = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(24), dp(16), dp(24), dp(40)) }
        setContentView(ScrollView(this).apply { addView(lista) })

        boton(Idioma.tr("Guardar y volver a la pantalla")) { guardar(); finish() }
        titulo(Idioma.tr("Tu casa"))
        estadoCasa = nota("")
        boton(Idioma.tr("Buscar la casa otra vez")) { buscar() }
        cNombre = campo(Idioma.tr("Nombre de esta tablet"), a.nombre.ifEmpty { Build.MODEL ?: Idioma.tr("Tablet") })
        cCasa = campo(Idioma.tr("Dirección de la casa (solo si no la encuentra sola)"), a.casa)
        cToken = campo(Idioma.tr("Token de IALABHOME (solo si la casa pide contraseña)"), "")
        nota(Idioma.tr("Se crea en IALABHOME, Ajustes → Tokens de acceso. Con él no hace falta usuario ni contraseña."))
        boton(Idioma.tr("Usar esta dirección")) { aMano() }

        titulo(Idioma.tr("Qué enseña"))
        cUrl = campo(Idioma.tr("Página que se ve en la tablet"), a.url)
        nota(Idioma.tr("La pone la casa al encontrarla. Puedes escribir aquí otra página cualquiera."))
        cZoom = campo(Idioma.tr("Tamaño de la página en % (0 = que se ajuste sola)"), a.zoom.toString(), numero = true)

        titulo(Idioma.tr("Encender la pantalla al acercarte"))
        sCamara = interruptor(Idioma.tr("Mirar por la cámara y encender la pantalla si ve movimiento"), a.camara)
        nota(Idioma.tr("Sensibilidad (izquierda: hace falta moverse mucho · derecha: salta con poco)"))
        barra = SeekBar(this).apply { max = 9; progress = a.sensibilidad - 1 }
        lista.addView(barra)
        enVivo = nota("")
        cSegundos = campo(Idioma.tr("Segundos que sigue encendida tras el último movimiento"), a.segundos.toString(), numero = true)
        nota(Idioma.tr("Después se apaga cuando le toque según el «tiempo de espera de pantalla» de la tablet."))

        titulo(Idioma.tr("Red y casa"))
        sRecargar = interruptor(Idioma.tr("Volver a pedir la página cuando vuelva el wifi"), a.recargarAlVolver)
        sWifi = interruptor(Idioma.tr("Mantener el wifi despierto con la pantalla apagada"), a.wifiDespierto)
        sMqtt = interruptor(Idioma.tr("Contarle a la casa el movimiento y obedecer sus órdenes (MQTT)"), a.mqtt)
        nota(Idioma.tr("Estos datos los rellena la casa. Solo hace falta tocarlos si usas otro servidor MQTT."))
        cHost = campo(Idioma.tr("Servidor MQTT"), a.mqttHost)
        cPuerto = campo(Idioma.tr("Puerto"), a.mqttPuerto.toString(), numero = true)
        cUsuario = campo(Idioma.tr("Usuario"), a.mqttUsuario)
        cClave = campo(Idioma.tr("Clave"), a.mqttClave, clave = true)
        cBase = campo(Idioma.tr("Tema base"), a.mqttBase)

        titulo(Idioma.tr("Más"))
        sArrancar = interruptor(Idioma.tr("Abrirse sola al encender la tablet"), a.arrancar)
        if (Build.VERSION.SDK_INT >= 29 && !Settings.canDrawOverlays(this)) {
            nota(Idioma.tr("Para abrirse sola, Android pide el permiso «Mostrar sobre otras aplicaciones»."))
            boton(Idioma.tr("Dar ese permiso")) {
                startActivity(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:$packageName")))
            }
        }
        cCodigo = campo(Idioma.tr("Código para entrar en estos ajustes (vacío = sin código)"), a.codigo, numero = true)
        nota(Idioma.tr("Dónde está el botón ⚙ de la pantalla"))
        esquina = Spinner(this).apply {
            adapter = ArrayAdapter(this@AjustesActivity, android.R.layout.simple_spinner_dropdown_item,
                listOf(Idioma.tr("Abajo a la derecha"), Idioma.tr("Abajo a la izquierda"), Idioma.tr("Arriba a la derecha"), Idioma.tr("Arriba a la izquierda")))
            setSelection(a.esquina)
            onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
                override fun onItemSelected(p: AdapterView<*>?, v: View?, i: Int, id: Long) {}
                override fun onNothingSelected(p: AdapterView<*>?) {}
            }
        }
        lista.addView(esquina)
        sTenue = interruptor(Idioma.tr("Botón ⚙ casi transparente"), a.botonTenue)

        boton(Idioma.tr("Guardar y volver a la pantalla")) { guardar(); finish() }

        pintarCasa()
        if (a.casa.isEmpty() && a.url.isEmpty()) buscar()
    }

    private fun dp(n: Int) = (n * resources.displayMetrics.density).toInt()

    private fun titulo(t: String) = lista.addView(TextView(this).apply {
        text = t; textSize = 20f; setTypeface(null, Typeface.BOLD); setTextColor(Color.rgb(20, 90, 160)); setPadding(0, dp(22), 0, dp(6))
    })

    private fun nota(t: String) = TextView(this).apply { text = t; textSize = 15f; setPadding(0, dp(4), 0, dp(4)) }.also { lista.addView(it) }

    private fun campo(etiqueta: String, valor: String, numero: Boolean = false, clave: Boolean = false): EditText {
        nota(etiqueta)
        return EditText(this).apply {
            setText(valor); setSingleLine()
            inputType = when {
                numero -> InputType.TYPE_CLASS_NUMBER
                clave -> InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
                else -> InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
            }
        }.also { lista.addView(it, ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT) }
    }

    private fun interruptor(t: String, puesto: Boolean) = Switch(this).apply {
        text = t; textSize = 16f; isChecked = puesto; setPadding(0, dp(10), 0, dp(10))
    }.also { lista.addView(it, ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT) }

    private fun boton(t: String, hacer: () -> Unit) = Button(this).apply {
        text = t; isAllCaps = false; setOnClickListener { hacer() }
    }.also { lista.addView(it, ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT) }

    private fun pintarCasa(extra: String = "") {
        estadoCasa.text = when {
            extra.isNotEmpty() -> extra
            a.casa.isNotEmpty() -> Idioma.tr("Conectada a «${a.nombreCasa.ifEmpty { "IALABHOME" }}» (${a.casa}).")
            else -> Idioma.tr("Todavía sin casa.")
        }
    }

    private fun rellenar() {
        cCasa.setText(a.casa); cUrl.setText(a.url); cHost.setText(a.mqttHost); cPuerto.setText(a.mqttPuerto.toString())
        cUsuario.setText(a.mqttUsuario); cClave.setText(a.mqttClave); cBase.setText(a.mqttBase)
    }

    /** Busca IALABHOME en la red de casa y, si hay una sola, se presenta sin preguntar nada. */
    private fun buscar() {
        if (buscando) return
        buscando = true
        val primeraVez = a.casa.isEmpty() && a.url.isEmpty()
        pintarCasa(Idioma.tr("Buscando tu casa en la red… (unos segundos)"))
        val nombre = cNombre.text.toString().trim().ifEmpty { Build.MODEL ?: Idioma.tr("Tablet") }
        val token = cToken.text.toString().trim()
        Thread {
            val halladas = Casa.buscar()
            var dice = ""
            var elegida: Casa.Hallada? = null
            if (halladas.isEmpty()) dice = Idioma.tr("No encuentro ninguna IALABHOME en esta red. Mira que la tablet esté en el wifi de casa, o escribe abajo la dirección.")
            else if (halladas.size > 1 && a.casa.isEmpty()) dice = Idioma.tr("Hay varias casas: ") + halladas.joinToString { "${it.nombre} (${it.direccion})" } + ". Escribe abajo la dirección de la tuya."
            else {
                val h = halladas.firstOrNull { it.direccion == a.casa } ?: halladas[0]
                elegida = h
                dice = Casa.emparejar(a, h, nombre, token) ?: ""
            }
            mano.post {
                buscando = false
                if (dice == Casa.TOKEN_MALO) { pintarCasa(Idioma.tr("Ese token no vale: míralo en IALABHOME, Ajustes → Tokens de acceso.")); return@post }
                if (dice == Casa.FALTA_CLAVE) { pedirClave(elegida!!, nombre); return@post }
                if (dice.isEmpty()) { rellenar(); Vigia.alDia(this) }
                pintarCasa(dice)
                // La primera vez, con la casa encontrada no hay nada más que hacer aquí: a la pantalla.
                if (dice.isEmpty() && primeraVez && (!a.camara || Vigia.hayPermiso(this))) finish()
            }
        }.start()
    }

    private fun aMano() {
        val texto = cCasa.text.toString()
        val nombre = cNombre.text.toString().trim().ifEmpty { Build.MODEL ?: Idioma.tr("Tablet") }
        val token = cToken.text.toString().trim()
        pintarCasa(Idioma.tr("Llamando a esa dirección…"))
        Thread {
            val h = Casa.deTexto(texto)
            val dice = if (h == null) Idioma.tr("En esa dirección no contesta ninguna IALABHOME.") else Casa.emparejar(a, h, nombre, token) ?: ""
            mano.post {
                if (dice == Casa.TOKEN_MALO) { pintarCasa(Idioma.tr("Ese token no vale: míralo en IALABHOME, Ajustes → Tokens de acceso.")); return@post }
                if (dice == Casa.FALTA_CLAVE) { pedirClave(h!!, nombre); return@post }
                if (dice.isEmpty()) { rellenar(); Vigia.alDia(this) }; pintarCasa(dice)
            }
        }.start()
    }

    /** La casa pide contraseña: se pregunta una vez, se entra y se vuelve a presentar. */
    private fun pedirClave(h: Casa.Hallada, nombre: String) {
        val caja = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(48, 16, 48, 0) }
        val usu = EditText(this).apply { hint = Idioma.tr("Usuario"); inputType = InputType.TYPE_CLASS_TEXT }
        val cla = EditText(this).apply { hint = Idioma.tr("Contraseña"); inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD }
        caja.addView(usu); caja.addView(cla)
        android.app.AlertDialog.Builder(this)
            .setTitle(h.nombre)
            .setMessage(Idioma.tr("Esta casa pide contraseña. Escribe el usuario y la contraseña de IALABHOME:"))
            .setView(caja)
            .setPositiveButton(Idioma.tr("Entrar")) { _, _ ->
                val u = usu.text.toString(); val c = cla.text.toString()
                pintarCasa(Idioma.tr("Llamando a esa dirección…"))
                Thread {
                    val s = Casa.entrar(h.direccion, u, c)
                    val dice = if (s == null) Idioma.tr("Usuario o contraseña mal.") else { a.sesion = s; Casa.emparejar(a, h, nombre) ?: "" }
                    mano.post {
                        if (dice.isEmpty()) { rellenar(); Vigia.alDia(this) }
                        pintarCasa(if (dice == Casa.FALTA_CLAVE) Idioma.tr("Usuario o contraseña mal.") else dice)
                    }
                }.start()
            }
            .setNegativeButton(Idioma.tr("Cancelar")) { _, _ -> pintarCasa("") }
            .show()
    }

    private fun entero(c: EditText, defecto: Int) = c.text.toString().trim().toIntOrNull() ?: defecto

    private fun guardar() {
        a.nombre = cNombre.text.toString()
        a.url = cUrl.text.toString()
        a.zoom = entero(cZoom, 0)
        a.camara = sCamara.isChecked
        a.sensibilidad = barra.progress + 1
        a.segundos = entero(cSegundos, 30)
        a.recargarAlVolver = sRecargar.isChecked
        a.wifiDespierto = sWifi.isChecked
        a.mqtt = sMqtt.isChecked
        a.mqttHost = cHost.text.toString()
        a.mqttPuerto = entero(cPuerto, 1883)
        a.mqttUsuario = cUsuario.text.toString()
        a.mqttClave = cClave.text.toString()
        a.mqttBase = cBase.text.toString()
        a.arrancar = sArrancar.isChecked
        a.codigo = cCodigo.text.toString()
        a.esquina = esquina.selectedItemPosition
        a.botonTenue = sTenue.isChecked
        Vigia.alDia(this)
    }

    override fun onResume() {
        super.onResume()
        if (a.camara && !Vigia.hayPermiso(this)) requestPermissions(arrayOf(Manifest.permission.CAMERA), 1)
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != android.content.pm.PackageManager.PERMISSION_GRANTED) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 2)
        }
        mano.post(ronda)
    }

    override fun onRequestPermissionsResult(codigo: Int, permisos: Array<out String>, dados: IntArray) {
        super.onRequestPermissionsResult(codigo, permisos, dados)
        if (codigo == 1) {
            Vigia.alDia(this)
            if (a.lista && !buscando && a.casa.isNotEmpty() && intent.getBooleanExtra("primera", false)) finish()
        }
    }

    override fun onPause() {
        super.onPause()
        mano.removeCallbacks(ronda)
    }
}
