import re

import pymysql
from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for

from .. import ajustes, servicios
from ..correo import ultimo_pin as leer_ultimo_pin

bp = Blueprint("correos", __name__, url_prefix="/correos")


@bp.get("/")
def index():
    cfg = ajustes.leer()
    return render_template("correos/index.html", sesiones=servicios.store.list(),
                           alerta_id=cfg.get("alerta_sesion_correo_id"))


@bp.post("/guardar")
def guardar():
    f = request.form
    sid = f.get("id", type=int)
    d = {k: (f.get(k) or "").strip() for k in
         ("nombre", "tipo", "carpeta", "remitente", "correo", "imap_host", "imap_puerto")}
    d["imap_clave"] = f.get("imap_clave") or ""
    d["nombre"] = re.sub(r"[^A-Za-z0-9_.@ -]+", "_", d["nombre"])[:60]
    if d["tipo"] not in ("outlook", "mail"):
        d["tipo"] = "outlook"
    d["carpeta"] = d["carpeta"] or ("TOKENS_AGENDAMIENTO" if d["tipo"] == "outlook" else "INBOX")
    d["remitente"] = d["remitente"] or "no-reply@gpin.com.co"
    if not d["nombre"]:
        flash("El nombre es obligatorio.", "danger")
        return redirect(url_for(".index"))
    if d["tipo"] == "mail" and not (d["imap_host"] and d["correo"] and (sid or d["imap_clave"])):
        flash("Para tipo mail se requieren servidor, usuario y clave.", "danger")
        return redirect(url_for(".index"))
    try:
        servicios.store.save(sid, d)
        flash(f"Correo '{d['nombre']}' guardado.", "success")
    except pymysql.err.IntegrityError:
        flash(f"Ya existe un correo llamado '{d['nombre']}'.", "danger")
    servicios.pool.recargar()
    return redirect(url_for(".index"))


@bp.post("/<int:sid>/eliminar")
def eliminar(sid):
    servicios.store.delete(sid)
    servicios.pool.recargar()
    flash("Correo eliminado. Los usuarios que lo usaban quedaron sin correo para el PIN.", "warning")
    return redirect(url_for(".index"))


@bp.post("/<int:sid>/cerrar")
def cerrar(sid):
    servicios.store.clear_cache(sid)
    return jsonify({"ok": True})


@bp.post("/<int:sid>/login")
def login(sid):
    s = servicios.store.get(sid)
    if not s or s["tipo"] != "outlook":
        return jsonify({"status": "error", "error": "Solo las cuentas Outlook usan inicio de sesión."}), 400
    return jsonify(servicios.login_manager.start(sid))


@bp.get("/login/<login_id>")
def poll_login(login_id):
    state = servicios.login_manager.get(login_id)
    if state is None:
        return jsonify({"status": "error", "error": "Login no encontrado o expirado."}), 404
    return jsonify(state)


@bp.get("/<int:sid>/pin")
def ultimo_pin(sid):
    try:
        r = leer_ultimo_pin(servicios.store, servicios.msal_cfg, sid)
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 502
    if not r:
        return jsonify({"ok": False, "error": "No hay correos con PIN del remitente en esa carpeta."}), 404
    r.pop("message_id", None)
    return jsonify({"ok": True, **r})
