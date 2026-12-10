import pymysql
from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for

from .. import crypto, db, servicios
from ..agendamiento import Agendamiento
from ..correo import pin_provider
from ..sesion import SinSesion

bp = Blueprint("usuarios", __name__, url_prefix="/usuarios")


@bp.get("/")
def index():
    usuarios, sesiones = db.multi(
        ("""SELECT u.id, u.usuario, u.isactive, u.sesion_correo_id, u.ultimo_login_ok, u.ultimo_error,
                   u.ultimo_error_at, u.created_at, s.nombre AS sesion_nombre, s.tipo AS sesion_tipo
            FROM cga_usuarios u LEFT JOIN cga_sesiones_correo s ON s.id = u.sesion_correo_id
            ORDER BY u.isactive DESC, u.usuario""", None),
        (servicios.store.SQL_LIST, None),
    )
    estado = {s["id"]: s for s in servicios.pool.info()}
    return render_template("usuarios/index.html", usuarios=usuarios, estado=estado,
                           sesiones=servicios.store.list(sesiones))


@bp.post("/guardar")
def guardar():
    f = request.form
    uid = f.get("id", type=int)
    usuario = (f.get("usuario") or "").strip()
    clave = f.get("clave") or ""
    sesion = f.get("sesion_correo_id", type=int)
    activo = 1 if f.get("isactive") else 0
    if not usuario:
        flash("El usuario es obligatorio.", "danger")
        return redirect(url_for(".index"))
    if not uid and not clave:
        flash("La clave es obligatoria para un usuario nuevo.", "danger")
        return redirect(url_for(".index"))
    try:
        if uid:
            sql, params = "UPDATE cga_usuarios SET usuario=%s, sesion_correo_id=%s, isactive=%s", [usuario, sesion, activo]
            if clave:
                sql += ", clave=%s"
                params.append(crypto.cifrar(clave))
            db.execute(sql + " WHERE id=%s", (*params, uid))
        else:
            db.execute("INSERT INTO cga_usuarios (usuario, clave, sesion_correo_id, isactive) VALUES (%s,%s,%s,%s)",
                       (usuario, crypto.cifrar(clave), sesion, activo))
        flash(f"Usuario {usuario} guardado.", "success")
    except pymysql.err.IntegrityError:
        flash(f"Ya existe el usuario {usuario}.", "danger")
    servicios.pool.recargar()
    return redirect(url_for(".index"))


@bp.post("/<int:uid>/activo")
def cambiar_activo(uid):
    db.execute("UPDATE cga_usuarios SET isactive = 1 - isactive WHERE id=%s", (uid,))
    servicios.pool.recargar()
    return redirect(url_for(".index"))


@bp.post("/<int:uid>/eliminar")
def eliminar(uid):
    db.execute("DELETE FROM cga_usuarios WHERE id=%s", (uid,))
    servicios.pool.recargar()
    flash("Usuario eliminado.", "success")
    return redirect(url_for(".index"))


@bp.post("/<int:uid>/probar")
def probar(uid):
    """Login real (pide y lee el PIN). Si el usuario está activo, la sesión queda en el pool."""
    u = db.one("SELECT * FROM cga_usuarios WHERE id=%s", (uid,))
    if not u:
        return jsonify({"ok": False, "error": "Usuario no existe."}), 404
    if not u["sesion_correo_id"]:
        return jsonify({"ok": False, "error": "Asigna una sesión de correo al usuario."}), 400
    pasos = []
    s = servicios.pool.obtener(uid)
    try:
        if s:
            s.reconectar(pasos)
            return jsonify({"ok": True, "pasos": pasos, "pool": True})
        provider = pin_provider(servicios.store, servicios.msal_cfg, u["sesion_correo_id"], logger=pasos.append)
        ag = Agendamiento(servicios.pool.base_url, logger=pasos.append, pin_provider=provider, hilos=1)
        if not ag.login(u["usuario"], crypto.descifrar(u["clave"])):
            raise RuntimeError("No se obtuvo el PIN.")
        db.execute("UPDATE cga_usuarios SET ultimo_login_ok=NOW(), ultimo_error=NULL WHERE id=%s", (uid,))
        return jsonify({"ok": True, "pasos": pasos, "pool": False})
    except (SinSesion, Exception) as e:
        if not s:
            db.execute("UPDATE cga_usuarios SET ultimo_error=%s, ultimo_error_at=NOW() WHERE id=%s",
                       (str(e)[:500], uid))
        return jsonify({"ok": False, "error": str(e), "pasos": pasos})
