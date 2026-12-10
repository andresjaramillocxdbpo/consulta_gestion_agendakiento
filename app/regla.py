"""Decide si se puede crear la venta a partir de los escalamientos de la cédula.

Regla:
- Escalamiento "reciente" = de N días o menos (N = dias_minimos, 5 por defecto), contados desde
  FECHA (si viene vacía, FECHA INGRESO). Sin fecha reconocible cuenta como reciente.
- Un escalamiento reciente bloquea la venta, salvo que su OBSERVACION contenga alguna de las
  palabras clave configuradas (p. ej. CXD). Si la observación no se pudo leer, bloquea.
- Sin escalamientos recientes (o todos con palabra clave) se puede crear la venta.
"""

from datetime import date, timedelta

from .escalamientos import parse_fecha


def fecha_de(e: dict) -> date | None:
    return parse_fecha(e.get("fecha")) or parse_fecha(e.get("fecha_ingreso"))


def es_reciente(e: dict, hoy: date, dias_minimos: int) -> bool:
    f = fecha_de(e)
    return f is None or (hoy - f).days <= dias_minimos


def palabra_encontrada(texto: str | None, palabras) -> str | None:
    t = (texto or "").upper()
    return next((p for p in palabras if p and p.upper() in t), None)


def _hace(dias: int) -> str:
    return "hoy" if dias == 0 else ("ayer" if dias == 1 else f"hace {dias} días")


def evaluar(escalamientos: list[dict], hoy: date, dias_minimos: int, palabras_clave=("CXD",)) -> dict:
    """Marca cada escalamiento (dias, reciente, palabra_clave, bloquea) y da el resultado.

    Para los recientes se espera e["observacion"] (texto de OBSERVACION del detalle; None si no se leyó).
    """
    palabras = [p.strip().upper() for p in palabras_clave if p and p.strip()]
    bloqueantes = []
    ultima = None
    recientes = 0
    for e in escalamientos:
        f = fecha_de(e)
        e["dias"] = (hoy - f).days if f else None
        if f and (ultima is None or f > ultima):
            ultima = f
        e["reciente"] = f is None or e["dias"] <= dias_minimos
        e["palabra_clave"] = None
        e["bloquea"] = False
        if e["reciente"]:
            recientes += 1
            e["palabra_clave"] = palabra_encontrada(e.get("observacion"), palabras)
            e["bloquea"] = e["palabra_clave"] is None
            if e["bloquea"]:
                bloqueantes.append((e, f))

    lista = " / ".join(palabras) or "(ninguna configurada)"
    habilita = None
    if not escalamientos:
        puede, motivo = True, "La cédula no tiene escalamientos."
    elif not bloqueantes:
        puede = True
        motivo = (f"Ningún escalamiento es de los últimos {dias_minimos} días." if not recientes else
                  f"Tiene {recientes} escalamiento(s) de los últimos {dias_minimos} días, pero su OBSERVACION "
                  f"dice {lista}.")
    else:
        puede = False
        sin_fecha = [e for e, f in bloqueantes if f is None]
        if sin_fecha:
            motivo = f"El escalamiento {sin_fecha[0].get('consecutivo')} no tiene una fecha reconocible."
        else:
            e, f = max(bloqueantes, key=lambda x: x[1])
            habilita = f + timedelta(days=dias_minimos + 1)
            if e.get("observacion") is None:
                porque = "no se pudo leer su OBSERVACION"
            else:
                porque = f"su OBSERVACION no dice {lista}"
            motivo = (f"Tiene un escalamiento de {_hace(e['dias'])} (consecutivo {e.get('consecutivo')}, "
                      f"{e.get('caso_asignado') or 'sin caso'}) y {porque}. "
                      f"Se podrá crear desde el {habilita.isoformat()}.")

    return {
        "puede_crear_venta": puede,
        "motivo": motivo,
        "dias_desde_ultimo": (hoy - ultima).days if ultima else None,
        "fecha_ultimo_escalamiento": ultima.isoformat() if ultima else None,
        "fecha_habilitacion": habilita.isoformat() if habilita else None,
    }
