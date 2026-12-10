import csv
import io
from datetime import date, timedelta

from flask import Blueprint, Response, render_template, request

from .. import db
from . import paginar, parse_fecha, url_con

bp = Blueprint("consultas", __name__, url_prefix="/consultas")

RESULTADOS = {"si": "Puede crear", "no": "No puede", "error": "Error", "cache": "Desde caché"}


def _filtros():
    a = request.args
    desde = parse_fecha(a.get("desde") or (date.today() - timedelta(days=6)).isoformat())
    hasta = parse_fecha(a.get("hasta"))
    where, params = ["c.fecha >= %s", "c.fecha < %s"], [desde, hasta + timedelta(days=1)]
    if a.get("cedula"):
        where.append("c.cedula LIKE %s")
        params.append(a["cedula"].strip() + "%")
    r = a.get("resultado")
    if r == "si":
        where.append("c.puede_crear_venta = 1")
    elif r == "no":
        where.append("c.puede_crear_venta = 0 AND c.http_status = 200")
    elif r == "error":
        where.append("c.http_status <> 200")
    elif r == "cache":
        where.append("c.desde_cache = 1")
    if a.get("origen") in ("api", "panel"):
        where.append("c.origen = %s")
        params.append(a["origen"])
    return {"desde": desde, "hasta": hasta}, " AND ".join(where), params


SQL = """SELECT c.*, k.nombre AS llave FROM cga_consultas c
         LEFT JOIN cga_api_keys k ON k.id = c.api_key_id WHERE {w} ORDER BY c.id DESC"""


@bp.get("/")
def index():
    f, w, params = _filtros()
    total = db.one(f"SELECT COUNT(*) n FROM cga_consultas c WHERE {w}", params)["n"]
    p = paginar(total)
    filas = db.query(SQL.format(w=w) + " LIMIT %s OFFSET %s", (*params, p["por_pagina"], p["offset"]))
    return render_template("consultas/index.html", filas=filas, p=p, f=f, url_con=url_con, RESULTADOS=RESULTADOS)


@bp.get("/csv")
def exportar():
    _f, w, params = _filtros()
    filas = db.query(SQL.format(w=w) + " LIMIT 100000", params)
    out = io.StringIO()
    cols = ["fecha", "cedula", "puede_crear_venta", "total", "dias_desde_ultimo", "motivo", "http_status",
            "duracion_ms", "desde_cache", "origen", "llave", "usuario_agenda", "ip", "error"]
    wr = csv.writer(out, delimiter=";")
    wr.writerow(cols)
    for r in filas:
        wr.writerow([r.get(c) for c in cols])
    return Response("﻿" + out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=consultas.csv"})
