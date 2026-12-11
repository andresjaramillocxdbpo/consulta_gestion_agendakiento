"""Alertas por correo (Outlook/Graph): login fallido, agendamiento caído, sin sesiones, recuperación.

Cada alerta queda en cga_alertas. La misma alerta (tipo + clave) no se repite antes de
alerta_repetir_min. El envío va en un hilo aparte para no frenar la API.
"""

import html
import logging
import threading
from datetime import datetime, timedelta

from . import ajustes, db

log = logging.getLogger("alertas")
_lock = threading.Lock()

TITULOS = {
    "login_fallido": "Login fallido en agendamiento",
    "clave_invalida": "Clave vencida o incorrecta en agendamiento",
    "sin_sesiones": "API sin sesiones de agendamiento",
    "agendamiento_caido": "Agendamiento no responde",
    "recuperado": "Agendamiento recuperado",
    "prueba": "Prueba de alertas",
}


def _cuerpo(titulo: str, mensaje: str, datos: dict | None) -> str:
    filas = "".join(f"<tr><td style='padding:4px 10px;color:#666'>{html.escape(str(k))}</td>"
                    f"<td style='padding:4px 10px'><b>{html.escape(str(v))}</b></td></tr>"
                    for k, v in (datos or {}).items())
    return (f"<div style='font-family:Segoe UI,Arial,sans-serif;font-size:14px'>"
            f"<h3 style='margin:0 0 8px'>{html.escape(titulo)}</h3>"
            f"<p>{html.escape(mensaje)}</p>"
            f"{'<table>' + filas + '</table>' if filas else ''}"
            f"<p style='color:#888;font-size:12px;margin-top:20px'>Consulta gestión agendamiento · "
            f"{datetime.now():%d/%m/%Y %H:%M}</p></div>")


def _ultima(tipo: str, clave: str | None):
    return db.one("SELECT fecha, tipo FROM cga_alertas WHERE clave <=> %s AND tipo IN "
                  "('login_fallido','clave_invalida','sin_sesiones','agendamiento_caido','recuperado') ORDER BY id DESC LIMIT 1", (clave,))


def avisar(tipo: str, mensaje: str, clave: str | None = None, datos: dict | None = None,
           forzar: bool = False) -> int | None:
    """Registra la alerta y la envía en segundo plano. Devuelve el id o None si se omitió."""
    try:
        cfg = ajustes.leer()
        if not forzar and not cfg.get("alertas_activas"):
            return None
        with _lock:
            if not forzar:
                ultima = _ultima(tipo, clave)
                if tipo == "recuperado":
                    # solo si lo último avisado para esta clave fue un problema
                    if not ultima or ultima["tipo"] == "recuperado" or not cfg.get("alerta_recuperacion"):
                        return None
                elif ultima and ultima["tipo"] == tipo and \
                        ultima["fecha"] > datetime.now() - timedelta(minutes=int(cfg.get("alerta_repetir_min") or 60)):
                    return None
            asunto = f"[Agendamiento API] {TITULOS.get(tipo, tipo)}" + (f" · {clave}" if clave else "")
            aid = db.execute("INSERT INTO cga_alertas (tipo, clave, asunto, mensaje) VALUES (%s,%s,%s,%s)",
                             (tipo, clave, asunto[:250], mensaje))
        threading.Thread(target=_enviar, args=(aid, asunto, _cuerpo(TITULOS.get(tipo, tipo), mensaje, datos), cfg),
                         daemon=True).start()
        return aid
    except Exception as e:
        log.error("No se pudo registrar la alerta %s: %s", tipo, e)
        return None


def _enviar(aid: int, asunto: str, cuerpo: str, cfg: dict):
    from . import servicios
    from .correo import enviar_outlook
    try:
        enviar_outlook(servicios.store, servicios.msal_cfg, cfg.get("alerta_sesion_correo_id"), asunto, cuerpo,
                       cfg.get("alerta_destinatarios"), cfg.get("alerta_cc"), cfg.get("alerta_cco"))
        db.execute("UPDATE cga_alertas SET enviada=1 WHERE id=%s", (aid,))
        log.info("Alerta %s enviada: %s", aid, asunto)
    except Exception as e:
        log.error("Alerta %s no enviada: %s", aid, e)
        db.execute("UPDATE cga_alertas SET error_envio=%s WHERE id=%s", (str(e)[:500], aid))
