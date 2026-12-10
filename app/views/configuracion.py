from datetime import datetime

from flask import Blueprint, flash, g, jsonify, redirect, render_template, request, url_for

from .. import ajustes, alertas, db, servicios, validacion
from ..config import Config
from ..correo import validar_lista

bp = Blueprint("configuracion", __name__, url_prefix="/configuracion")


@bp.get("/")
def index():
    cfg = ajustes.leer(forzar=True)
    outlook = [s for s in servicios.store.list() if s["tipo"] == "outlook"]
    ultimas = db.query("SELECT * FROM cga_alertas ORDER BY id DESC LIMIT 15")
    return render_template("configuracion/index.html", cfg=cfg, hilos_web=Config.HILOS_WEB, max_hilos=_max_hilos(),
                           carga=servicios.pool.carga(), outlook=outlook, alertas=ultimas, ahora=datetime.now())


def _max_hilos() -> int:
    """Tope de consultas simultáneas: deja hilos web libres para la interfaz y para encolar."""
    return max(1, Config.HILOS_WEB - 4)


def _entero(nombre, minimo, maximo, defecto):
    try:
        return max(minimo, min(maximo, int(request.form.get(nombre, defecto))))
    except (TypeError, ValueError):
        return defecto


@bp.post("/guardar")
def guardar():
    f = request.form
    try:
        destinatarios = validar_lista(f.get("alerta_destinatarios"), "Para")
        cc = validar_lista(f.get("alerta_cc"), "CC")
    except ValueError as e:
        flash(str(e), "danger")
        return redirect(url_for(".index"))
    limpiar = lambda v: ", ".join(x.strip().upper() for x in (v or "").split(",") if x.strip()) or None  # noqa: E731
    alertas_activas = 1 if f.get("alertas_activas") else 0
    sesion_alerta = f.get("alerta_sesion_correo_id", type=int)
    if alertas_activas and not (destinatarios and sesion_alerta):
        flash("Para activar las alertas elige la cuenta Outlook que envía y al menos un destinatario.", "danger")
        return redirect(url_for(".index"))
    db.execute(
        """UPDATE cga_config SET keepalive_min=%s, consultas_por_usuario=%s, max_consultas_simultaneas=%s, espera_cola_s=%s,
           dias_minimos=%s, palabras_clave=%s, cache_segundos=%s, retencion_dias=%s,
           url_publica=%s, alertas_activas=%s, alerta_sesion_correo_id=%s, alerta_destinatarios=%s, alerta_cc=%s,
           alerta_repetir_min=%s, alerta_recuperacion=%s, updated_by=%s WHERE id=1""",
        (_entero("keepalive_min", 1, 30, 4),
         _entero("consultas_por_usuario", 1, 8, 2), _entero("max_consultas_simultaneas", 1, _max_hilos(), 10),
         _entero("espera_cola_s", 5, 300, 60), _entero("dias_minimos", 0, 365, 5),
         limpiar(f.get("palabras_clave")),
         _entero("cache_segundos", 0, 3600, 60), _entero("retencion_dias", 1, 3650, 90),
         (f.get("url_publica") or "").strip().rstrip("/") or None, alertas_activas, sesion_alerta,
         destinatarios, cc, _entero("alerta_repetir_min", 5, 1440, 60), 1 if f.get("alerta_recuperacion") else 0,
         g.user["usuario"]))
    ajustes.invalidar()
    validacion.cache.vaciar()  # la regla pudo cambiar
    servicios.pool.recargar()
    flash("Configuración guardada.", "success")
    return redirect(url_for(".index"))


@bp.post("/probar-alerta")
def probar_alerta():
    cfg = ajustes.leer(forzar=True)
    if not (cfg.get("alerta_sesion_correo_id") and cfg.get("alerta_destinatarios")):
        return jsonify({"ok": False, "error": "Guarda primero la cuenta que envía y los destinatarios."}), 400
    aid = alertas.avisar("prueba", f"Correo de prueba enviado por {g.user['nombre']}. Si lo recibes, "
                         "las alertas están bien configuradas.", forzar=True)
    return jsonify({"ok": bool(aid), "id": aid,
                    "mensaje": "Enviando… revisa la tabla de alertas en unos segundos."})
