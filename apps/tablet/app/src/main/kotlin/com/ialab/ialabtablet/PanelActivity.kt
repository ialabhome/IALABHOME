package com.ialab.ialabtablet

import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.app.KeyguardManager
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.webkit.RenderProcessGoneDetail
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.TextView

/** La pantalla de la pared: la página de la casa a pantalla completa, que se recupera sola. */
class PanelActivity : Activity() {
    private lateinit var a: Ajustes
    private lateinit var marco: FrameLayout
    private var web: WebView? = null
    private lateinit var aviso: TextView
    private lateinit var boton: TextView
    private val mano = Handler(Looper.getMainLooper())
    private var cargada = ""
    private var fallo = false
    private var ultimaRecarga = 0L
    private var red: ConnectivityManager.NetworkCallback? = null
    private var huboCorte = false

    private val ronda = object : Runnable {
        override fun run() {
            // La pantalla sigue encendida mientras haya movimiento reciente; luego manda el apagado de la tablet.
            val reciente = a.camara && System.currentTimeMillis() - Vigia.ultimoMovimiento < a.segundos * 1000L
            if (reciente) window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
            else window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
            mano.postDelayed(this, 2000)
        }
    }

    override fun onCreate(b: Bundle?) {
        super.onCreate(b)
        a = Ajustes(this)
        if (Build.VERSION.SDK_INT >= 27) {
            setShowWhenLocked(true); setTurnScreenOn(true)
            (getSystemService(Context.KEYGUARD_SERVICE) as KeyguardManager).requestDismissKeyguard(this, null)
        } else {
            @Suppress("DEPRECATION")
            window.addFlags(WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED or WindowManager.LayoutParams.FLAG_TURN_SCREEN_ON or WindowManager.LayoutParams.FLAG_DISMISS_KEYGUARD)
        }
        marco = FrameLayout(this).apply { setBackgroundColor(Color.BLACK) }
        aviso = TextView(this).apply {
            setTextColor(Color.WHITE); textSize = 22f; gravity = Gravity.CENTER
            setBackgroundColor(Color.argb(235, 15, 20, 30)); setPadding(60, 60, 60, 60); visibility = View.GONE
        }
        boton = TextView(this).apply {
            text = "⚙"; textSize = 26f; gravity = Gravity.CENTER; setTextColor(Color.WHITE)
            setOnClickListener { abrirAjustes() }
        }
        setContentView(marco)
        nuevaWeb()
        if (!a.lista) startActivity(Intent(this, AjustesActivity::class.java).putExtra("primera", true))
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun nuevaWeb() {
        web?.let { marco.removeView(it); it.destroy() }
        marco.removeAllViews()
        val w = WebView(this)
        w.setBackgroundColor(Color.BLACK)
        w.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            databaseEnabled = true
            mediaPlaybackRequiresUserGesture = false
            mixedContentMode = WebSettings.MIXED_CONTENT_ALWAYS_ALLOW
            useWideViewPort = false      // la página se dibuja al ancho real de la tablet, sin encoger ni agrandar
            loadWithOverviewMode = false
            builtInZoomControls = false
        }
        w.webViewClient = object : WebViewClient() {
            override fun onPageFinished(v: WebView, url: String) {
                if (!fallo) aviso.visibility = View.GONE
                if (!fallo && a.zoom == 0) mano.postDelayed({ encajar(url) }, 2500)
            }
            override fun onReceivedError(v: WebView, r: WebResourceRequest, e: WebResourceError) {
                if (r.isForMainFrame) sinPagina()
            }
            override fun onRenderProcessGone(v: WebView, d: RenderProcessGoneDetail): Boolean {
                mano.post { cargada = ""; nuevaWeb(); cargar(true) }   // el navegador de dentro se ha caído: uno nuevo
                return true
            }
            override fun shouldOverrideUrlLoading(v: WebView, r: WebResourceRequest) = false
        }
        web = w
        marco.addView(w, ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
        marco.addView(aviso, ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
        marco.addView(boton)
        ponerBoton()
    }

    /** Si la página es más ancha que la pantalla (paneles de baldosas de medida fija), se encoge lo
     *  justo para que quepa a lo ancho. Se mide UNA vez por página, al tamaño natural, y se recuerda:
     *  medir otra vez ya encogida engaña (estas páginas se estiran con la pantalla). A lo alto no se
     *  toca, que una página normal se baja con el dedo. */
    private fun encajar(url: String) {
        val w = web ?: return
        if (a.zoom != 0 || a.zoomSoloDe == url) return
        w.evaluateJavascript("(function(){var w=0,e=document.querySelectorAll('body *');" +
            "for(var i=0;i<e.length;i++){var r=e[i].getBoundingClientRect();if(r.width>0&&r.height>0&&r.right>w)w=r.right}" +
            "var v=window.visualViewport,vw=v?v.width:window.innerWidth;return (w+window.scrollX)+','+vw})()") { r ->
            val n = r.trim('"').split(',').mapNotNull { it.toDoubleOrNull() }
            if (n.size != 2 || n[0] <= 0 || n[1] <= 0) return@evaluateJavascript
            val cabe = n[1] / n[0]
            a.zoomSoloDe = url
            a.zoomSolo = if (cabe < 0.98) (w.scale * 100.0 * cabe).toInt().coerceIn(30, 400) else 0
            if (a.zoomSolo > 0) cargar(true)
        }
    }

    private fun ponerBoton() {
        val d = resources.displayMetrics.density
        val lado = (56 * d).toInt()
        val g = when (a.esquina) {
            1 -> Gravity.BOTTOM or Gravity.START
            2 -> Gravity.TOP or Gravity.END
            3 -> Gravity.TOP or Gravity.START
            else -> Gravity.BOTTOM or Gravity.END
        }
        boton.layoutParams = FrameLayout.LayoutParams(lado, lado, g)
        boton.alpha = if (a.botonTenue) 0.25f else 0.9f
    }

    private fun sinPagina() {
        fallo = true
        aviso.text = "Sin conexión con la casa.\n\nLo vuelvo a intentar sola cada pocos segundos."
        aviso.visibility = View.VISIBLE
        mano.removeCallbacks(reintento)
        mano.postDelayed(reintento, 8000)
    }

    private val reintento = Runnable { if (fallo) cargar(true) }

    private fun cargar(aLaFuerza: Boolean = false) {
        val url = a.url
        if (url.isEmpty()) return
        if (!aLaFuerza && url == cargada) return
        cargada = url
        fallo = false
        ultimaRecarga = System.currentTimeMillis()
        val w = web ?: return
        w.setInitialScale(if (a.zoom > 0) a.zoom else if (a.zoomSoloDe.startsWith(url)) a.zoomSolo else 0)
        if (a.sesion.isNotEmpty()) android.webkit.CookieManager.getInstance().apply {
            setAcceptCookie(true)
            for (d in listOf(a.casa, url).filter { it.isNotEmpty() }) setCookie(d, "${Casa.COOKIE}=${a.sesion}; path=/")
            flush()
        }
        w.loadUrl(url)
    }

    private fun abrirAjustes() {
        val codigo = a.codigo
        if (codigo.isEmpty()) { startActivity(Intent(this, AjustesActivity::class.java)); return }
        val campo = EditText(this).apply { inputType = InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_VARIATION_PASSWORD }
        AlertDialog.Builder(this).setTitle(Idioma.tr("Código de los ajustes")).setView(campo)
            .setPositiveButton(Idioma.tr("Entrar")) { _, _ ->
                if (campo.text.toString() == codigo) startActivity(Intent(this, AjustesActivity::class.java))
            }.setNegativeButton(Idioma.tr("Volver"), null).show()
    }

    private fun completa() {
        @Suppress("DEPRECATION")
        window.decorView.systemUiVisibility = (View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY or View.SYSTEM_UI_FLAG_FULLSCREEN
            or View.SYSTEM_UI_FLAG_HIDE_NAVIGATION or View.SYSTEM_UI_FLAG_LAYOUT_STABLE
            or View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN or View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION)
    }

    override fun onWindowFocusChanged(tiene: Boolean) {
        super.onWindowFocusChanged(tiene)
        if (tiene) completa()
    }

    override fun onResume() {
        super.onResume()
        completa()
        ponerBoton()
        web?.onResume()
        cargar()
        Vigia.alDia(this)
        Vigia.alOrden = { orden ->
            when {
                orden.equals("recargar", true) -> cargar(true)
                orden.startsWith("url ", true) -> web?.loadUrl(orden.substring(4).trim())
            }
        }
        mano.removeCallbacks(ronda)
        mano.post(ronda)
        vigilarRed()
    }

    /** Cuando la red se va y vuelve, la página se pide otra vez (si no, se queda con datos viejos). */
    private fun vigilarRed() {
        if (red != null) return
        val cm = getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
        val cb = object : ConnectivityManager.NetworkCallback() {
            override fun onLost(n: Network) { huboCorte = true }
            override fun onAvailable(n: Network) {
                if (!huboCorte && !fallo) return
                huboCorte = false
                mano.postDelayed({
                    if ((a.recargarAlVolver || fallo) && System.currentTimeMillis() - ultimaRecarga > 5000) cargar(true)
                }, 4000)
            }
        }
        try {
            cm.registerNetworkCallback(NetworkRequest.Builder().addCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET).build(), cb)
            red = cb
        } catch (_: Exception) {
        }
    }

    override fun onPause() {
        super.onPause()
        mano.removeCallbacks(ronda)
    }

    override fun onDestroy() {
        red?.let { try { (getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager).unregisterNetworkCallback(it) } catch (_: Exception) {} }
        Vigia.alOrden = null
        mano.removeCallbacksAndMessages(null)
        web?.destroy()
        super.onDestroy()
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        val w = web
        if (w != null && w.canGoBack()) w.goBack()   // si no hay atrás, no se sale: es la pantalla de la pared
    }
}
