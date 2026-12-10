from flask import Blueprint, jsonify, render_template, request

from .. import ajustes, validacion
from ..auth import ip

bp = Blueprint("conexion", __name__, url_prefix="/conexion")


@bp.get("/")
def index():
    cfg = ajustes.leer()
    base = cfg.get("url_publica") or request.host_url.rstrip("/")
    return render_template("conexion/index.html", base=base, cfg=cfg, sin_url=not cfg.get("url_publica"))


@bp.post("/probar")
def probar():
    """Prueba desde la web (con el login de la web, no con API key)."""
    d = request.get_json(silent=True) or {}
    status, cuerpo = validacion.validar(d.get("cedula"), detalle=bool(d.get("detalle")), origen="panel", ip=ip())
    return jsonify({"status": status, "respuesta": cuerpo})
