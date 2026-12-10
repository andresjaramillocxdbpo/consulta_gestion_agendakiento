"""API para el CRM de ventas hogar. Autenticación por API key (pantalla API keys)."""

from flask import Blueprint, jsonify, request

from . import apikeys, validacion

bp = Blueprint("api", __name__, url_prefix="/api")


def _ip() -> str:
    return (request.headers.get("X-Forwarded-For", "").split(",")[0].strip() or request.remote_addr or "")[:45]


def _llave() -> str:
    auth = request.headers.get("Authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return (request.headers.get("X-API-Key") or "").strip()


@bp.route("/validar", methods=["GET", "POST"])
def validar():
    ip = _ip()
    fila, error = apikeys.validar(_llave(), ip)
    if not fila:
        return jsonify({"puede_crear_venta": False, "validado": False, "error": error}), 401
    apikeys.registrar_uso(fila["id"], ip)
    datos = request.get_json(silent=True) or {}
    cedula = datos.get("cedula") or request.values.get("cedula")
    detalle = str(datos.get("detalle", request.values.get("detalle", "0"))).lower() in ("1", "true", "si", "sí")
    status, cuerpo = validacion.validar(cedula, detalle=detalle, origen="api", api_key_id=fila["id"], ip=ip)
    return jsonify(cuerpo), status


@bp.errorhandler(404)
def _no_existe(_e):
    return jsonify({"error": "Ruta no encontrada. Use /api/validar"}), 404


@bp.errorhandler(405)
def _metodo(_e):
    return jsonify({"error": "Método no permitido. Use GET o POST"}), 405
