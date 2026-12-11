"""Cédulas autorizadas a mano: excepciones a la regla de escalamientos."""

from datetime import date

from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from .. import db, validacion
from ..escalamientos import normalizar_cedula

bp = Blueprint("autorizadas", __name__, url_prefix="/cedulas-autorizadas")


@bp.get("/")
def index():
    buscar = normalizar_cedula(request.args.get("q") or "")
    if buscar:
        filas = db.query("SELECT * FROM cga_cedulas_autorizadas WHERE cedula LIKE %s ORDER BY id DESC",
                         (buscar + "%",))
    else:
        filas = db.query("SELECT * FROM cga_cedulas_autorizadas ORDER BY activo DESC, id DESC")
    return render_template("autorizadas/index.html", filas=filas, hoy=date.today(), q=request.args.get("q", ""))


def _datos():
    f = request.form
    cedula = normalizar_cedula(validacion.limpiar_cedula(f.get("cedula")))
    motivo = (f.get("motivo") or "").strip()[:500]
    if not validacion.RE_CEDULA.match(cedula):
        raise ValueError("Cédula inválida (4 a 15 letras o números).")
    if not motivo:
        raise ValueError("Escribe el motivo de la autorización.")
    expira = date.fromisoformat(f["expira"]) if f.get("expira") else None
    return cedula, motivo, expira


@bp.post("/crear")
def crear():
    try:
        cedula, motivo, expira = _datos()
    except ValueError as e:
        flash(str(e) if "fromisoformat" not in str(e) else "Fecha inválida.", "danger")
        return redirect(url_for(".index"))
    if db.one("SELECT id FROM cga_cedulas_autorizadas WHERE cedula=%s", (cedula,)):
        flash(f"La cédula {cedula} ya está en la lista: edítala.", "warning")
        return redirect(url_for(".index", q=cedula))
    db.execute("""INSERT INTO cga_cedulas_autorizadas (cedula, motivo, expira, autorizado_por)
                  VALUES (%s,%s,%s,%s)""", (cedula, motivo, expira, g.user["usuario"]))
    validacion.cache.vaciar()
    flash(f"Cédula {cedula} autorizada.", "success")
    return redirect(url_for(".index"))


@bp.post("/<int:aid>/editar")
def editar(aid):
    try:
        cedula, motivo, expira = _datos()
    except ValueError as e:
        flash(str(e) if "fromisoformat" not in str(e) else "Fecha inválida.", "danger")
        return redirect(url_for(".index"))
    otra = db.one("SELECT id FROM cga_cedulas_autorizadas WHERE cedula=%s AND id<>%s", (cedula, aid))
    if otra:
        flash(f"La cédula {cedula} ya está en la lista.", "warning")
        return redirect(url_for(".index"))
    db.execute("""UPDATE cga_cedulas_autorizadas SET cedula=%s, motivo=%s, expira=%s, autorizado_por=%s
                  WHERE id=%s""", (cedula, motivo, expira, g.user["usuario"], aid))
    validacion.cache.vaciar()
    flash("Autorización actualizada.", "success")
    return redirect(url_for(".index"))


@bp.post("/<int:aid>/activo")
def cambiar_activo(aid):
    db.execute("UPDATE cga_cedulas_autorizadas SET activo = 1 - activo WHERE id=%s", (aid,))
    validacion.cache.vaciar()
    return redirect(url_for(".index"))


@bp.post("/<int:aid>/eliminar")
def eliminar(aid):
    db.execute("DELETE FROM cga_cedulas_autorizadas WHERE id=%s", (aid,))
    validacion.cache.vaciar()
    flash("Autorización eliminada: la cédula vuelve a depender de la regla.", "warning")
    return redirect(url_for(".index"))
