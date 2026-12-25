package com.ialab.ialabtablet

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/** Al encender la tablet (o al actualizar la app) vuelve a abrir el panel. */
class Arranque : BroadcastReceiver() {
    override fun onReceive(ctx: Context, i: Intent) {
        val a = Ajustes(ctx)
        if (!a.arrancar || !a.lista) return
        Vigia.alDia(ctx)
        try {
            ctx.startActivity(Intent(ctx, PanelActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        } catch (_: Exception) {
        }
    }
}
