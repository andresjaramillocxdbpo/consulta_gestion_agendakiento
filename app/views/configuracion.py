from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from .. import ajustes, db, servicios, validacion
from ..config import Config

bp = Blueprint("configuracion", __name__, url_prefix="/configuracion")


@bp.get("/")
def index():
    cfg = ajustes.leer(forzar=True)
    return render_template("configuracion/index.html", cfg=cfg, hilos_web=Config.HILOS_WEB, max_hilos=_max_hilos(),
                           carga=servicios.pool.carga())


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
    limpiar = lambda v: ", ".join(x.strip().upper() for x in (v or "").split(",") if x.strip()) or None  # noqa: E731
    db.execute(
        """UPDATE cga_config SET keepalive_min=%s, consultas_por_usuario=%s, max_consultas_simultaneas=%s, espera_cola_s=%s,
           dias_minimos=%s, palabras_clave=%s, cache_segundos=%s, retencion_dias=%s,
           url_publica=%s, updated_by=%s WHERE id=1""",
        (_entero("keepalive_min", 1, 30, 4),
         _entero("consultas_por_usuario", 1, 8, 2), _entero("max_consultas_simultaneas", 1, _max_hilos(), 10),
         _entero("espera_cola_s", 5, 300, 60), _entero("dias_minimos", 0, 365, 5),
         limpiar(f.get("palabras_clave")),
         _entero("cache_segundos", 0, 3600, 60), _entero("retencion_dias", 1, 3650, 90),
         (f.get("url_publica") or "").strip().rstrip("/") or None, g.user["usuario"]))
    ajustes.invalidar()
    validacion.cache.vaciar()  # la regla pudo cambiar
    servicios.pool.recargar()
    flash("Configuración guardada.", "success")
    return redirect(url_for(".index"))
