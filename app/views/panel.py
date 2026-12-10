from flask import Blueprint, jsonify, render_template

from .. import db, servicios
from ..sesion import SinSesion

bp = Blueprint("panel", __name__, url_prefix="/panel")


def _datos():
    hoy, ultimas, alertas = db.multi(
        ("""SELECT COUNT(*) total,
                   SUM(http_status=200) ok,
                   SUM(puede_crear_venta=1) si,
                   SUM(http_status=200 AND puede_crear_venta=0) no,
                   SUM(http_status>=500) errores,
                   SUM(desde_cache) cache,
                   ROUND(AVG(CASE WHEN http_status=200 AND desde_cache=0 THEN duracion_ms END)) ms_prom,
                   MAX(CASE WHEN http_status=200 AND desde_cache=0 THEN duracion_ms END) ms_max
            FROM cga_consultas WHERE fecha >= CURDATE()""", None),
        ("""SELECT c.*, k.nombre AS llave FROM cga_consultas c LEFT JOIN cga_api_keys k ON k.id=c.api_key_id
            ORDER BY c.id DESC LIMIT 15""", None),
        ("SELECT * FROM cga_alertas WHERE tipo <> 'prueba' ORDER BY id DESC LIMIT 5", None),
    )
    return {"hoy": hoy[0], "ultimas": ultimas, "alertas": alertas, "sesiones": servicios.pool.info(),
            "agenda": servicios.pool.estado_agenda(), "carga": servicios.pool.carga(),
            "mantenimiento": servicios.pool.vivo()}


@bp.get("/")
def index():
    return render_template("panel/index.html", **_datos())


@bp.get("/estado")
def estado():
    return jsonify({"sesiones": servicios.pool.info(), "agendamiento": servicios.pool.estado_agenda(),
                    "carga": servicios.pool.carga()})


@bp.post("/usuario/<int:uid>/reconectar")
def reconectar(uid):
    s = servicios.pool.obtener(uid)
    if not s:
        return jsonify({"ok": False, "error": "El usuario no está activo."}), 404
    try:
        s.reconectar()
        return jsonify({"ok": True})
    except (SinSesion, Exception) as e:
        return jsonify({"ok": False, "error": str(e)})
