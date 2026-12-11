"""Correos de negocio (pantalla Notificaciones), aparte de las alertas técnicas (alertas.py).

- Aviso de venta bloqueada: cuando el CRM consulta una cédula y la regla dice que no se puede
  crear la venta. Una vez por cédula cada notif_repetir_min.
- Reporte programado: resumen de las consultas (hoy o ayer) con el CSV adjunto, los días y a la
  hora configurados. Si el servicio estaba apagado a esa hora, se envía al arrancar ese mismo día.

Todo se envía con una cuenta Outlook de Correos, con Para, CC y CCO, y queda en cga_envios.
"""

import csv
import html
import io
import logging
import threading
from datetime import date, datetime, time as dtime, timedelta

from . import ajustes, db

log = logging.getLogger("notificaciones")
_lock = threading.Lock()

DIAS = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
PERIODOS = {"hoy": "El día del envío (hasta la hora del reporte)", "ayer": "El día anterior completo"}


# ── envío y registro ─────────────────────────────────────────────────────────
def _registrar(tipo, clave, asunto, para) -> int:
    return db.execute("INSERT INTO cga_envios (tipo, clave, asunto, para) VALUES (%s,%s,%s,%s)",
                      (tipo, clave, asunto[:250], (para or "")[:1000]))


def _enviar(eid, sesion_id, asunto, cuerpo, para, cc, cco, adjuntos=None):
    from . import servicios
    from .correo import enviar_outlook
    try:
        enviar_outlook(servicios.store, servicios.msal_cfg, sesion_id, asunto, cuerpo, para, cc, cco, adjuntos)
        db.execute("UPDATE cga_envios SET enviada=1 WHERE id=%s", (eid,))
        log.info("Envío %s hecho: %s", eid, asunto)
        return True
    except Exception as e:  # noqa: BLE001
        log.error("Envío %s falló: %s", eid, e)
        db.execute("UPDATE cga_envios SET error_envio=%s WHERE id=%s", (str(e)[:500], eid))
        return False


def _en_segundo_plano(*args, **kwargs):
    threading.Thread(target=_enviar, args=args, kwargs=kwargs, daemon=True).start()


def _plantilla(titulo: str, cuerpo_html: str) -> str:
    return (f"<div style='font-family:Segoe UI,Arial,sans-serif;font-size:14px;color:#222'>"
            f"<h3 style='margin:0 0 10px'>{html.escape(titulo)}</h3>{cuerpo_html}"
            f"<p style='color:#888;font-size:12px;margin-top:20px'>Consulta gestión agendamiento · "
            f"{datetime.now():%d/%m/%Y %H:%M}</p></div>")


def _tabla(encabezados, filas) -> str:
    th = "".join(f"<th style='text-align:left;padding:4px 8px;border-bottom:1px solid #ccc'>{html.escape(h)}</th>"
                 for h in encabezados)
    trs = "".join("<tr>" + "".join(f"<td style='padding:4px 8px;border-bottom:1px solid #eee;vertical-align:top'>"
                                   f"{html.escape('' if v is None else str(v))}</td>" for v in f) + "</tr>"
                  for f in filas)
    return f"<table style='border-collapse:collapse;font-size:13px'><tr>{th}</tr>{trs}</table>"


# ── aviso de venta bloqueada ─────────────────────────────────────────────────
def _cuerpo_venta_bloqueada(cuerpo: dict, origen_txt: str) -> str:
    escs = cuerpo.get("escalamientos") or []
    nombre = next((e.get("nombre") for e in escs if e.get("nombre")), "")
    datos = [("Cédula", cuerpo.get("cedula")), ("Nombre", nombre), ("Motivo", cuerpo.get("motivo")),
             ("Se podrá crear desde", cuerpo.get("fecha_habilitacion") or "—"), ("Consultado por", origen_txt),
             ("Fecha", cuerpo.get("consultado_en"))]
    resumen = "".join(f"<tr><td style='padding:3px 10px;color:#666'>{html.escape(k)}</td>"
                      f"<td style='padding:3px 10px'><b>{html.escape(str(v or ''))}</b></td></tr>" for k, v in datos)
    recientes = [e for e in escs if e.get("reciente")]
    tabla = _tabla(["Consecutivo", "Fecha", "Días", "Servicio", "Caso", "Estado", "Bloquea", "Observación"],
                   [(e.get("consecutivo"), e.get("fecha"), e.get("dias"), e.get("servicio"), e.get("caso_asignado"),
                     e.get("estado"), "Sí" if e.get("bloquea") else "No", e.get("observacion") or "")
                    for e in recientes]) if recientes else ""
    return _plantilla("Se intentó crear una venta que no se puede crear",
                      f"<table>{resumen}</table>"
                      + (f"<p style='margin-top:14px'><b>Escalamientos recientes</b></p>{tabla}" if tabla else "")
                      + "<p style='color:#666'>Si fue un error (p. ej. falta la marca CXD), la cédula se puede "
                        "autorizar en <i>Cédulas autorizadas</i>.</p>")


def venta_bloqueada(cuerpo: dict, origen_txt: str = "API") -> int | None:
    """Avisa (en segundo plano) que se consultó una cédula que no puede crear la venta."""
    try:
        cfg = ajustes.leer()
        if not (cfg.get("notif_activa") and cfg.get("notif_sesion_correo_id") and cfg.get("notif_para")):
            return None
        cedula = cuerpo.get("cedula")
        minutos = int(cfg.get("notif_repetir_min") or 60)
        with _lock:
            if db.one("""SELECT id FROM cga_envios WHERE tipo='venta_bloqueada' AND clave=%s
                         AND fecha > NOW() - INTERVAL %s MINUTE LIMIT 1""", (cedula, minutos)):
                return None
            asunto = f"[Agendamiento API] Venta no permitida · cédula {cedula}"
            eid = _registrar("venta_bloqueada", cedula, asunto, cfg.get("notif_para"))
        _en_segundo_plano(eid, cfg["notif_sesion_correo_id"], asunto, _cuerpo_venta_bloqueada(cuerpo, origen_txt),
                          cfg.get("notif_para"), cfg.get("notif_cc"), cfg.get("notif_cco"))
        return eid
    except Exception as e:  # noqa: BLE001 - nunca frenar la respuesta al CRM
        log.error("No se pudo avisar la venta bloqueada: %s", e)
        return None


def prueba_venta_bloqueada() -> int:
    cfg = ajustes.leer(forzar=True)
    if not (cfg.get("notif_sesion_correo_id") and cfg.get("notif_para")):
        raise ValueError("Guarda primero la cuenta que envía y los destinatarios del aviso.")
    ejemplo = {"cedula": "1234567890", "motivo": "PRUEBA: tiene un escalamiento de ayer y su OBSERVACION no dice CXD.",
               "fecha_habilitacion": (date.today() + timedelta(days=5)).isoformat(),
               "consultado_en": datetime.now().isoformat(timespec="seconds"),
               "escalamientos": [{"consecutivo": "0000000", "nombre": "CLIENTE DE PRUEBA", "fecha": "—", "dias": 1,
                                  "servicio": "TRIPLE PLAY", "caso_asignado": "APROBADO", "estado": "CERRADA",
                                  "reciente": True, "bloquea": True, "observacion": "TEXTO DE EJEMPLO"}]}
    asunto = "[Agendamiento API] PRUEBA · Venta no permitida"
    eid = _registrar("prueba", "venta_bloqueada", asunto, cfg.get("notif_para"))
    _en_segundo_plano(eid, cfg["notif_sesion_correo_id"], asunto, _cuerpo_venta_bloqueada(ejemplo, "prueba"),
                      cfg.get("notif_para"), cfg.get("notif_cc"), cfg.get("notif_cco"))
    return eid


# ── reporte ──────────────────────────────────────────────────────────────────
def rango(periodo: str, ahora: datetime) -> tuple[datetime, datetime]:
    hoy = datetime.combine(ahora.date(), dtime.min)
    if periodo == "ayer":
        return hoy - timedelta(days=1), hoy
    return hoy, ahora


def generar_reporte(desde: datetime, hasta: datetime) -> tuple[str, str, bytes]:
    """(asunto, html, csv) de las consultas entre desde y hasta."""
    filas = db.query("""SELECT c.fecha, c.cedula, c.puede_crear_venta, c.total, c.dias_desde_ultimo, c.motivo,
                               c.http_status, c.duracion_ms, c.desde_cache, c.origen, k.nombre AS llave,
                               c.usuario_agenda, c.ip, c.error
                        FROM cga_consultas c LEFT JOIN cga_api_keys k ON k.id=c.api_key_id
                        WHERE c.fecha >= %s AND c.fecha < %s ORDER BY c.id""", (desde, hasta))
    ok = [f for f in filas if f["http_status"] == 200]
    si = [f for f in ok if f["puede_crear_venta"]]
    autorizadas = [f for f in si if (f["motivo"] or "").startswith("Cédula autorizada manualmente")]
    no = [f for f in ok if not f["puede_crear_venta"]]
    errores = [f for f in filas if f["http_status"] >= 500]
    tiempos = [f["duracion_ms"] for f in ok if not f["desde_cache"] and f["duracion_ms"]]
    kpis = [("Consultas", len(filas)), ("Pueden crear la venta", len(si)),
            ("…de ellas autorizadas a mano", len(autorizadas)), ("No pueden", len(no)),
            ("Sin validar (agendamiento caído / error)", len(errores)),
            ("Cédulas distintas", len({f["cedula"] for f in filas})),
            ("Tiempo promedio", f"{sum(tiempos) / len(tiempos) / 1000:.1f} s" if tiempos else "—")]
    resumen = "".join(f"<tr><td style='padding:3px 10px;color:#666'>{html.escape(k)}</td>"
                      f"<td style='padding:3px 10px'><b>{v}</b></td></tr>" for k, v in kpis)
    vistos, bloqueadas = set(), []
    for f in reversed(no):  # una fila por cédula, la última consulta
        if f["cedula"] not in vistos:
            vistos.add(f["cedula"])
            bloqueadas.append((f["fecha"].strftime("%d/%m %H:%M"), f["cedula"], f["motivo"]))
    if hasta - desde == timedelta(days=1):           # día completo (ayer)
        titulo_periodo = f"{desde:%d/%m/%Y}"
    elif desde.date() == hasta.date():               # hoy, hasta la hora del envío
        titulo_periodo = f"{desde:%d/%m/%Y} hasta las {hasta:%H:%M}"
    else:
        titulo_periodo = f"{desde:%d/%m/%Y %H:%M} a {hasta:%d/%m/%Y %H:%M}"
    cuerpo = _plantilla(f"Reporte de consultas · {titulo_periodo}",
                        f"<p style='color:#666'>Desde {desde:%d/%m/%Y %H:%M} hasta {hasta:%d/%m/%Y %H:%M}.</p>"
                        f"<table>{resumen}</table>"
                        + (f"<p style='margin-top:14px'><b>Cédulas que no pueden crear la venta</b></p>"
                           f"{_tabla(['Hora', 'Cédula', 'Motivo'], bloqueadas[:200])}" if bloqueadas else "")
                        + "<p style='color:#666'>Detalle completo en el archivo adjunto.</p>")
    out = io.StringIO()
    cols = ["fecha", "cedula", "puede_crear_venta", "total", "dias_desde_ultimo", "motivo", "http_status",
            "duracion_ms", "desde_cache", "origen", "llave", "usuario_agenda", "ip", "error"]
    wr = csv.writer(out, delimiter=";")
    wr.writerow(cols)
    for f in filas:
        wr.writerow([f.get(c) for c in cols])
    return f"[Agendamiento API] Reporte de consultas · {titulo_periodo}", cuerpo, ("﻿" + out.getvalue()).encode("utf-8")


def enviar_reporte(manual: bool = False, ahora: datetime | None = None, esperar: bool = False) -> int:
    cfg = ajustes.leer(forzar=True)
    if not (cfg.get("rep_sesion_correo_id") and cfg.get("rep_para")):
        raise ValueError("Guarda primero la cuenta que envía y los destinatarios del reporte.")
    ahora = ahora or datetime.now()
    desde, hasta = rango(cfg.get("rep_periodo") or "hoy", ahora)
    asunto, cuerpo, archivo = generar_reporte(desde, hasta)
    eid = _registrar("reporte", f"{desde:%Y-%m-%d}" + (" manual" if manual else ""), asunto, cfg.get("rep_para"))
    if not manual:
        db.execute("UPDATE cga_config SET rep_ultimo_envio=%s WHERE id=1", (ahora,))
        ajustes.invalidar()
    args = (eid, cfg["rep_sesion_correo_id"], asunto, cuerpo, cfg.get("rep_para"), cfg.get("rep_cc"),
            cfg.get("rep_cco"), [(f"consultas_{desde:%Y%m%d}.csv", archivo, "text/csv")])
    if esperar:
        _enviar(*args)
    else:
        _en_segundo_plano(*args)
    return eid


def toca_reporte(cfg: dict, ahora: datetime) -> bool:
    """¿Hay que enviar el reporte programado ahora? (una vez por día programado, desde la hora fijada)."""
    if not (cfg.get("rep_activo") and cfg.get("rep_sesion_correo_id") and cfg.get("rep_para")):
        return False
    dias = {int(d) for d in str(cfg.get("rep_dias") or "").split(",") if d.strip().isdigit()}
    if ahora.weekday() not in dias:
        return False
    try:
        hh, mm = (int(x) for x in str(cfg.get("rep_hora") or "18:00").split(":")[:2])
    except ValueError:
        return False
    programado = datetime.combine(ahora.date(), dtime(hh % 24, mm % 60))
    ultimo = cfg.get("rep_ultimo_envio")
    return ahora >= programado and (ultimo is None or ultimo < programado)


class Programador:
    """Hilo que revisa cada 30 s si toca enviar el reporte."""
    TICK = 30

    def __init__(self):
        self._parar = threading.Event()
        self._hilo = None

    def iniciar(self):
        self._hilo = threading.Thread(target=self._bucle, name="reporte", daemon=True)
        self._hilo.start()

    def vivo(self) -> bool:
        return bool(self._hilo and self._hilo.is_alive())

    def _bucle(self):
        while not self._parar.is_set():
            try:
                if toca_reporte(ajustes.leer(forzar=True), datetime.now()):
                    log.info("Enviando reporte programado")
                    enviar_reporte(esperar=True)
            except Exception as e:  # noqa: BLE001
                log.error("Reporte programado: %s", e)
            self._parar.wait(self.TICK)
