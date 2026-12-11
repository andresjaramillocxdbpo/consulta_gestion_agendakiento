"""Cédulas autorizadas a mano (pantalla Cédulas autorizadas).

Si la regla dice que no se puede crear la venta (p. ej. el escalamiento reciente no dice CXD
por error de quien lo subió), una cédula de esta lista sí puede. Solo aplica cuando agendamiento
se pudo consultar: con agendamiento caído la respuesta sigue siendo no.
"""

import logging

from . import db
from .escalamientos import normalizar_cedula

log = logging.getLogger("autorizadas")


def buscar(cedula: str) -> dict | None:
    """Autorización activa y vigente para la cédula, o None."""
    return db.one("""SELECT * FROM cga_cedulas_autorizadas
                     WHERE cedula=%s AND activo=1 AND (expira IS NULL OR expira >= CURDATE())""",
                  (normalizar_cedula(cedula),))


def registrar_uso(aid: int):
    try:
        db.execute("UPDATE cga_cedulas_autorizadas SET usos=usos+1, ultimo_uso=NOW() WHERE id=%s", (aid,))
    except Exception as e:  # noqa: BLE001 - no frenar la respuesta por esto
        log.error("No se pudo registrar el uso de la autorización %s: %s", aid, e)


def aplicar(cedula: str, resultado: dict) -> dict:
    """Si la regla bloqueó y la cédula está autorizada, la habilita y deja constancia en la respuesta."""
    resultado["autorizada_manualmente"] = False
    if resultado.get("puede_crear_venta"):
        return resultado
    aut = buscar(cedula)
    if not aut:
        return resultado
    registrar_uso(aut["id"])
    resultado.update(
        puede_crear_venta=True,
        autorizada_manualmente=True,
        motivo_regla=resultado.get("motivo"),
        motivo=f"Cédula autorizada manualmente por {aut['autorizado_por'] or 'un administrador'}: {aut['motivo']}",
        autorizacion={"motivo": aut["motivo"], "autorizado_por": aut["autorizado_por"],
                      "fecha": aut["created_at"].isoformat(sep=" ", timespec="seconds") if aut["created_at"] else None,
                      "expira": aut["expira"].isoformat() if aut["expira"] else None},
    )
    return resultado
