package com.ialab.ialabtablet

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.ImageFormat
import android.hardware.camera2.CameraCaptureSession
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraDevice
import android.hardware.camera2.CameraManager
import android.media.ImageReader
import android.os.Handler
import android.os.HandlerThread
import kotlin.math.abs

/** Mira por la cámara de delante y dice cuánto se mueve lo que ve (0-100).
 *  Compara cada imagen con la anterior en una rejilla de 32×24 trozos, quitando antes
 *  el cambio general de luz (una nube, la cámara ajustando) para que eso no cuente. */
class Movimiento(private val ctx: Context, private val alNivel: (Int) -> Unit, private val alFallo: (String) -> Unit) {
    private var hilo: HandlerThread? = null
    private var mano: Handler? = null
    private var camara: CameraDevice? = null
    private var lector: ImageReader? = null
    private var antes: IntArray? = null
    private var ultima = 0L
    private var descartar = 8
    @Volatile private var vivo = false

    companion object {
        const val ANCHO = 32
        const val ALTO = 24
        const val CADA_MS = 120L

        /** Tanto por ciento de trozos que han cambiado, quitada la diferencia general de luz. */
        fun nivel(a: IntArray, b: IntArray): Int {
            var suma = 0
            for (i in a.indices) suma += b[i] - a[i]
            val media = suma / a.size
            var cambian = 0
            for (i in a.indices) if (abs(b[i] - a[i] - media) > 18) cambian++
            return cambian * 100 / a.size
        }

        /** Con cuánto nivel salta, según la sensibilidad (1 poco sensible … 10 muy sensible). */
        fun umbral(sensibilidad: Int): Int = intArrayOf(40, 30, 22, 16, 11, 8, 6, 4, 3, 2)[sensibilidad.coerceIn(1, 10) - 1]
    }

    @SuppressLint("MissingPermission")
    fun arrancar() {
        if (vivo) return
        vivo = true
        descartar = 8
        antes = null
        val h = HandlerThread("camara").also { it.start() }
        hilo = h
        val m = Handler(h.looper)
        mano = m
        try {
            val cm = ctx.getSystemService(Context.CAMERA_SERVICE) as CameraManager
            val id = cm.cameraIdList.firstOrNull {
                cm.getCameraCharacteristics(it).get(CameraCharacteristics.LENS_FACING) == CameraCharacteristics.LENS_FACING_FRONT
            } ?: cm.cameraIdList.firstOrNull() ?: throw IllegalStateException(Idioma.tr("esta tablet no tiene cámara"))
            val mapa = cm.getCameraCharacteristics(id).get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP)
            val tam = mapa?.getOutputSizes(ImageFormat.YUV_420_888)?.filter { it.width >= 160 }?.minByOrNull { it.width * it.height }
                ?: throw IllegalStateException(Idioma.tr("la cámara no da imagen"))
            val l = ImageReader.newInstance(tam.width, tam.height, ImageFormat.YUV_420_888, 2)
            lector = l
            l.setOnImageAvailableListener({ r -> imagen(r) }, m)
            cm.openCamera(id, object : CameraDevice.StateCallback() {
                override fun onOpened(c: CameraDevice) {
                    camara = c
                    try {
                        val pet = c.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW).apply { addTarget(l.surface) }
                        // Que no baje de imágenes por segundo con poca luz: si no, tarda en ver que te acercas.
                        cm.getCameraCharacteristics(id).get(CameraCharacteristics.CONTROL_AE_AVAILABLE_TARGET_FPS_RANGES)
                            ?.filter { it.upper <= 30 }?.maxWithOrNull(compareBy({ it.lower }, { it.upper }))
                            ?.let { pet.set(android.hardware.camera2.CaptureRequest.CONTROL_AE_TARGET_FPS_RANGE, it) }
                        @Suppress("DEPRECATION")
                        c.createCaptureSession(listOf(l.surface), object : CameraCaptureSession.StateCallback() {
                            override fun onConfigured(s: CameraCaptureSession) {
                                try { s.setRepeatingRequest(pet.build(), null, m) } catch (e: Exception) { fallo(e.message ?: Idioma.tr("la cámara no arranca")) }
                            }
                            override fun onConfigureFailed(s: CameraCaptureSession) = fallo(Idioma.tr("la cámara no se deja preparar"))
                        }, m)
                    } catch (e: Exception) {
                        fallo(e.message ?: Idioma.tr("la cámara no arranca"))
                    }
                }
                override fun onDisconnected(c: CameraDevice) = fallo(Idioma.tr("otra app ha cogido la cámara"))
                override fun onError(c: CameraDevice, e: Int) = fallo(Idioma.tr("la cámara ha dado el error $e"))
            }, m)
        } catch (e: Exception) {
            fallo(e.message ?: Idioma.tr("no se puede abrir la cámara"))
        }
    }

    private fun fallo(que: String) {
        if (!vivo) return
        parar()
        alFallo(que)
    }

    private fun imagen(r: ImageReader) {
        val img = try { r.acquireLatestImage() } catch (_: Exception) { null } ?: return
        try {
            val ahora = System.currentTimeMillis()
            if (ahora - ultima < CADA_MS) return
            ultima = ahora
            val plano = img.planes[0]
            val buf = plano.buffer
            val fila = plano.rowStride
            val w = img.width; val h = img.height
            val ahoraG = IntArray(ANCHO * ALTO)
            val pw = w / ANCHO; val ph = h / ALTO
            for (y in 0 until ALTO) for (x in 0 until ANCHO) {
                var s = 0
                for (dy in 0 until 3) for (dx in 0 until 3) {   // nueve puntos por trozo: quita el grano de poca luz
                    val px = x * pw + (dx * pw) / 3
                    val py = y * ph + (dy * ph) / 3
                    s += buf.get(py * fila + px).toInt() and 255
                }
                ahoraG[y * ANCHO + x] = s / 9
            }
            val a = antes
            antes = ahoraG
            if (descartar > 0) { descartar--; return }       // las primeras salen oscuras mientras ajusta
            if (a != null) alNivel(nivel(a, ahoraG))
        } catch (_: Exception) {
        } finally {
            img.close()
        }
    }

    fun parar() {
        vivo = false
        try { camara?.close() } catch (_: Exception) {}
        try { lector?.close() } catch (_: Exception) {}
        camara = null; lector = null
        hilo?.quitSafely(); hilo = null; mano = null
    }
}
