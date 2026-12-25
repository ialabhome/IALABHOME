package com.ialab.ialabtablet

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.wifi.WifiManager
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager

/** Lo que trabaja con la pantalla apagada: mira la cámara, enciende la pantalla al ver
 *  movimiento y se lo cuenta a la casa por MQTT. */
class Vigia : Service() {
    companion object {
        @Volatile var nivel = 0                 // lo que ve la cámara ahora (0-100)
        @Volatile var ultimoMovimiento = 0L
        @Volatile var camaraDice = ""           // por qué no mira, si no mira
        @Volatile var mqttDice = ""
        @Volatile var alOrden: ((String) -> Unit)? = null   // «recargar», «url …» para el panel
        @Volatile private var enMarcha: Vigia? = null

        fun hayPermiso(ctx: Context) = ctx.checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED

        /** Pone el servicio como digan los ajustes (lo arranca, lo rehace o lo para). */
        fun alDia(ctx: Context) {
            val a = Ajustes(ctx)
            val hace = (a.camara && hayPermiso(ctx)) || (a.mqtt && a.mqttHost.isNotEmpty())
            val i = Intent(ctx, Vigia::class.java)
            if (!hace) { ctx.stopService(i); return }
            enMarcha?.let { it.rehacer(); return }
            try {
                if (Build.VERSION.SDK_INT >= 26) ctx.startForegroundService(i) else ctx.startService(i)
            } catch (_: Exception) {
            }
        }

        fun despertar(ctx: Context) {
            val pm = ctx.getSystemService(Context.POWER_SERVICE) as PowerManager
            if (pm.isInteractive) return
            @Suppress("DEPRECATION")
            pm.newWakeLock(PowerManager.SCREEN_BRIGHT_WAKE_LOCK or PowerManager.ACQUIRE_CAUSES_WAKEUP, "ialabtablet:despertar").acquire(3000)
        }
    }

    private val mano = Handler(Looper.getMainLooper())
    private var movimiento: Movimiento? = null
    private var mqtt: Mqtt? = null
    private var cpu: PowerManager.WakeLock? = null
    private var wifi: WifiManager.WifiLock? = null
    private var hayMovimiento = false
    private var pantalla = ""

    private val ronda = object : Runnable {
        override fun run() {
            val a = Ajustes(this@Vigia)
            if (hayMovimiento && System.currentTimeMillis() - ultimoMovimiento > 8000) {
                hayMovimiento = false
                contar()
            }
            val pm = getSystemService(Context.POWER_SERVICE) as PowerManager
            val p = if (pm.isInteractive) "ON" else "OFF"
            if (p != pantalla) { pantalla = p; contar() }
            mqttDice = mqtt?.let { if (it.conectado) "conectado" else it.error.ifEmpty { "conectando…" } } ?: (if (a.mqtt) Idioma.tr("sin datos del MQTT") else "apagado")
            mano.postDelayed(this, 2000)
        }
    }

    override fun onBind(i: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        enMarcha = this
        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        if (Build.VERSION.SDK_INT >= 26) {
            nm.createNotificationChannel(NotificationChannel("vigia", Idioma.tr("Tablet de pared"), NotificationManager.IMPORTANCE_MIN))
        }
        val abrir = PendingIntent.getActivity(this, 0, Intent(this, PanelActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        @Suppress("DEPRECATION")
        val b = if (Build.VERSION.SDK_INT >= 26) Notification.Builder(this, "vigia") else Notification.Builder(this)
        val aviso = b.setContentTitle("IALABTABLET").setContentText(Idioma.tr("Atenta al movimiento y a la casa"))
            .setSmallIcon(android.R.drawable.ic_menu_view).setContentIntent(abrir).setOngoing(true).build()
        try {
            if (Build.VERSION.SDK_INT >= 30 && hayPermiso(this)) {
                startForeground(1, aviso, android.content.pm.ServiceInfo.FOREGROUND_SERVICE_TYPE_CAMERA)
            } else {
                startForeground(1, aviso)
            }
        } catch (_: Exception) {
            startForeground(1, aviso)
        }
        rehacer()
        mano.postDelayed(ronda, 2000)
    }

    override fun onStartCommand(i: Intent?, f: Int, id: Int): Int = START_STICKY

    /** Suelta todo y lo vuelve a montar con los ajustes de ahora. */
    fun rehacer() {
        soltar()
        val a = Ajustes(this)
        val pm = getSystemService(Context.POWER_SERVICE) as PowerManager
        cpu = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "ialabtablet:vigia").also { it.setReferenceCounted(false); it.acquire() }
        if (a.wifiDespierto) {
            val wm = applicationContext.getSystemService(Context.WIFI_SERVICE) as WifiManager
            @Suppress("DEPRECATION")
            wifi = wm.createWifiLock(WifiManager.WIFI_MODE_FULL_HIGH_PERF, "ialabtablet:wifi").also { it.setReferenceCounted(false); it.acquire() }
        }
        if (a.mqtt && a.mqttHost.isNotEmpty() && a.mqttBase.isNotEmpty()) {
            mqtt = Mqtt(a.mqttHost, a.mqttPuerto, a.mqttUsuario, a.mqttClave, "ialabtablet_" + a.id.ifEmpty { "sin_nombre" },
                a.mqttBase + "/conexion", a.mqttBase + "/orden") { orden -> mano.post { obedecer(orden.trim()) } }.also { it.arrancar() }
            contar()
        }
        if (a.camara) {
            if (hayPermiso(this)) mirar() else camaraDice = Idioma.tr("falta el permiso de la cámara")
        } else {
            camaraDice = "apagada"
            nivel = 0
        }
    }

    private fun mirar() {
        camaraDice = ""
        movimiento = Movimiento(this, { n ->
            nivel = n
            if (n >= Movimiento.umbral(Ajustes(this).sensibilidad)) mano.post { movido() }
        }, { que ->
            camaraDice = que
            mano.postDelayed({ if (enMarcha === this && movimiento != null && Ajustes(this).camara) { movimiento?.parar(); mirar() } }, 10000)
        }).also { it.arrancar() }
    }

    private fun movido() {
        ultimoMovimiento = System.currentTimeMillis()
        despertar(this)
        if (!hayMovimiento) { hayMovimiento = true; contar() }
    }

    private fun contar() {
        val a = Ajustes(this)
        mqtt?.publicar(a.mqttBase + "/estado",
            "{\"movimiento\":\"${if (hayMovimiento) "ON" else "OFF"}\",\"pantalla\":\"${pantalla.ifEmpty { "ON" }}\"}")
    }

    private fun obedecer(orden: String) {
        when {
            orden.equals("despertar", true) -> { ultimoMovimiento = System.currentTimeMillis(); despertar(this) }
            else -> alOrden?.invoke(orden)
        }
    }

    private fun soltar() {
        movimiento?.parar(); movimiento = null
        mqtt?.parar(); mqtt = null
        try { cpu?.release() } catch (_: Exception) {}
        try { wifi?.release() } catch (_: Exception) {}
        cpu = null; wifi = null
    }

    override fun onDestroy() {
        mano.removeCallbacksAndMessages(null)
        soltar()
        if (enMarcha === this) enMarcha = null
        super.onDestroy()
    }
}
