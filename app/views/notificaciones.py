"""Notificaciones por correo: aviso de venta bloqueada, alertas de agendamiento y reporte programado."""

import re

from flask import Blueprint, flash, g, jsonify, redirect, render_template, request, url_for

from .. import ajustes, alertas, db, notificaciones, servicios
from ..correo import validar_lista

bp = Blueprint("notificaciones", __name__, url_prefix="/notificaciones")


@bp.get("/")
def index():
    cfg = ajustes.leer(forzar=True)
    cfg["rep_dias_lista"] = {int(d) for d in str(cfg.get("rep_dias") or "").split(",") if d.strip().isdigit()}
    outlook = [s for s in servicios.store.list() if s["tipo"] == "outlook"]
    envios, alertas_ = db.multi(
        ("SELECT * FROM cga_envios ORDER BY id DESC LIMIT 30", None),
        ("SELECT * FROM cga_alertas ORDER BY id DESC LIMIT 15", None),
    )
    return render_template("notificaciones/index.html", cfg=cfg, outlook=outlook, envios=envios, alertas=alertas_,
                           DIAS=notificaciones.DIAS, PERIODOS=notificaciones.PERIODOS)


def _entero(nombre, minimo, maximo, defecto):
    try:
        return max(minimo, min(maximo, int(request.form.get(nombre, defecto))))
    except (TypeError, ValueError):
        return defecto


@bp.post("/guardar")
def guardar():
    f = request.form
    try:
        listas = {campo: validar_lista(f.get(campo), etiqueta) for campo, etiqueta in [
            ("notif_para", "Aviso · Para"), ("notif_cc", "Aviso · CC"), ("notif_cco", "Aviso · CCO"),
            ("alerta_destinatarios", "Alertas · Para"), ("alerta_cc", "Alertas · CC"), ("alerta_cco", "Alertas · CCO"),
            ("rep_para", "Reporte · Para"), ("rep_cc", "Reporte · CC"), ("rep_cco", "Reporte · CCO")]}
    except ValueError as e:
        flash(str(e), "danger")
        return redirect(url_for(".index"))
    hora = (f.get("rep_hora") or "18:00").strip()
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", hora):
        flash("Hora del reporte inválida (use HH:MM).", "danger")
        return redirect(url_for(".index"))
    activos = {"notif_activa": ("notif_sesion_correo_id", "notif_para", "el aviso de venta bloqueada"),
               "alertas_activas": ("alerta_sesion_correo_id", "alerta_destinatarios", "las alertas"),
               "rep_activo": ("rep_sesion_correo_id", "rep_para", "el reporte")}
    for switch, (cuenta, para, nombre) in activos.items():
        if f.get(switch) and not (f.get(cuenta, type=int) and listas[para]):
            flash(f"Para activar {nombre} elige la cuenta Outlook que envía y al menos un destinatario.", "danger")
            return redirect(url_for(".index"))
    dias = ",".join(d for d in f.getlist("rep_dias") if d in "0123456" and len(d) == 1)
    periodo = f.get("rep_periodo") if f.get("rep_periodo") in notificaciones.PERIODOS else "hoy"
    db.execute(
        """UPDATE cga_config SET
             notif_activa=%s, notif_sesion_correo_id=%s, notif_para=%s, notif_cc=%s, notif_cco=%s, notif_repetir_min=%s,
             alertas_activas=%s, alerta_sesion_correo_id=%s, alerta_destinatarios=%s, alerta_cc=%s, alerta_cco=%s,
             alerta_repetir_min=%s, alerta_recuperacion=%s,
             rep_activo=%s, rep_sesion_correo_id=%s, rep_para=%s, rep_cc=%s, rep_cco=%s, rep_hora=%s, rep_dias=%s,
             rep_periodo=%s, updated_by=%s
           WHERE id=1""",
        (1 if f.get("notif_activa") else 0, f.get("notif_sesion_correo_id", type=int), listas["notif_para"],
         listas["notif_cc"], listas["notif_cco"], _entero("notif_repetir_min", 0, 10080, 60),
         1 if f.get("alertas_activas") else 0, f.get("alerta_sesion_correo_id", type=int),
         listas["alerta_destinatarios"], listas["alerta_cc"], listas["alerta_cco"],
         _entero("alerta_repetir_min", 5, 1440, 60), 1 if f.get("alerta_recuperacion") else 0,
         1 if f.get("rep_activo") else 0, f.get("rep_sesion_correo_id", type=int), listas["rep_para"],
         listas["rep_cc"], listas["rep_cco"], hora, dias, periodo, g.user["usuario"]))
    ajustes.invalidar()
    flash("Notificaciones guardadas.", "success")
    return redirect(url_for(".index"))


def _respuesta(fn, mensaje):
    try:
        return jsonify({"ok": True, "id": fn(), "mensaje": mensaje})
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400


@bp.post("/probar-aviso")
def probar_aviso():
    return _respuesta(notificaciones.prueba_venta_bloqueada, "Enviando aviso de prueba… revisa el historial en unos segundos.")


@bp.post("/probar-alerta")
def probar_alerta():
    def enviar():
        cfg = ajustes.leer(forzar=True)
        if not (cfg.get("alerta_sesion_correo_id") and cfg.get("alerta_destinatarios")):
            raise ValueError("Guarda primero la cuenta que envía y los destinatarios de las alertas.")
        return alertas.avisar("prueba", f"Correo de prueba enviado por {g.user['nombre']}. Si lo recibes, "
                              "las alertas están bien configuradas.", forzar=True)
    return _respuesta(enviar, "Enviando alerta de prueba… revisa el historial en unos segundos.")


@bp.post("/enviar-reporte")
def enviar_reporte():
    return _respuesta(lambda: notificaciones.enviar_reporte(manual=True),
                      "Enviando el reporte ahora (no cambia el envío programado)… revisa el historial en unos segundos.")
