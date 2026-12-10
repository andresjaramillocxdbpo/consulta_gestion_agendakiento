import ipaddress
from datetime import date

from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for

from .. import apikeys, db

bp = Blueprint("apikeys", __name__, url_prefix="/api-keys")


@bp.get("/")
def index():
    llaves = db.query("SELECT * FROM cga_api_keys ORDER BY activo DESC, id DESC")
    nueva = session.pop("llave_nueva", None)  # se muestra una sola vez
    return render_template("apikeys/index.html", llaves=llaves, nueva=nueva, hoy=date.today())


def _ips(texto: str) -> str | None:
    ips = [x.strip() for x in (texto or "").replace(";", ",").split(",") if x.strip()]
    for ip in ips:
        ipaddress.ip_network(ip, strict=False)  # ValueError si no es válida
    return ", ".join(ips) or None


def _expira(texto: str) -> date | None:
    return date.fromisoformat(texto) if texto else None


@bp.post("/crear")
def crear():
    nombre = (request.form.get("nombre") or "").strip()[:80]
    if not nombre:
        flash("Ponle un nombre a la llave (ej. CRM producción).", "danger")
        return redirect(url_for(".index"))
    try:
        llave = apikeys.crear(nombre, _ips(request.form.get("ips")), _expira(request.form.get("expira")),
                              g.user["usuario"])
    except ValueError:
        flash("IP o fecha inválida.", "danger")
        return redirect(url_for(".index"))
    session["llave_nueva"] = {"nombre": nombre, "llave": llave}
    return redirect(url_for(".index"))


@bp.post("/<int:kid>/editar")
def editar(kid):
    try:
        db.execute("UPDATE cga_api_keys SET nombre=%s, ips=%s, expira=%s WHERE id=%s",
                   ((request.form.get("nombre") or "").strip()[:80] or "sin nombre",
                    _ips(request.form.get("ips")), _expira(request.form.get("expira")), kid))
    except ValueError:
        flash("IP o fecha inválida.", "danger")
        return redirect(url_for(".index"))
    apikeys.invalidar()
    flash("Llave actualizada.", "success")
    return redirect(url_for(".index"))


@bp.post("/<int:kid>/activo")
def cambiar_activo(kid):
    db.execute("UPDATE cga_api_keys SET activo = 1 - activo WHERE id=%s", (kid,))
    apikeys.invalidar()
    return redirect(url_for(".index"))


@bp.post("/<int:kid>/eliminar")
def eliminar(kid):
    db.execute("DELETE FROM cga_api_keys WHERE id=%s", (kid,))
    apikeys.invalidar()
    flash("Llave eliminada: quien la use recibirá 401.", "warning")
    return redirect(url_for(".index"))
