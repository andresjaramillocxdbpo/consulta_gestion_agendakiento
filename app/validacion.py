"""Validación de una cédula: consulta en agendamiento, regla y registro en cga_consultas.

La usan la API (/api/validar) y el botón "Probar" de la pantalla Conexión.

Si no se pudo consultar (agendamiento caído, sin sesión, error), la respuesta es
puede_crear_venta=false con validado=false: no se crea la venta sin haber consultado.
"""

import logging
import re
import threading
import time
from datetime import date, datetime

from . import ajustes, autorizadas, db, notificaciones, servicios
from . import escalamientos as esc
from .regla import es_reciente, evaluar
from .sesion import AgendaCaida, Ocupado, SinSesion, es_falla_red

log = logging.getLogger("validacion")
RE_CEDULA = re.compile(r"^[0-9A-Za-z]{4,15}$")


class _Cache:
    def __init__(self):
        self._datos: dict = {}
        self._lock = threading.Lock()

    def get(self, clave, segundos):
        if segundos <= 0:
            return None
        with self._lock:
            v = self._datos.get(clave)
            if v and time.time() - v[0] < segundos:
                return v[1]
            self._datos.pop(clave, None)
        return None

    def put(self, clave, valor):
        with self._lock:
            if len(self._datos) > 5000:
                self._datos.clear()
            self._datos[clave] = (time.time(), valor)

    def vaciar(self):
        with self._lock:
            self._datos.clear()


cache = _Cache()


def limpiar_cedula(valor) -> str:
    return re.sub(r"[\s.\-]", "", str(valor or "")).strip()


def _registrar(cedula, status, cuerpo, *, detalle, origen, api_key_id, ip):
    try:
        db.execute(
            """INSERT INTO cga_consultas (cedula, puede_crear_venta, total, dias_desde_ultimo, motivo, http_status,
               duracion_ms, desde_cache, detalle, origen, api_key_id, usuario_agenda, ip, error)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (cedula[:20], cuerpo.get("puede_crear_venta"), cuerpo.get("total_escalamientos"),
             cuerpo.get("dias_desde_ultimo"), (cuerpo.get("motivo") or "")[:500] or None, status,
             cuerpo.get("duracion_ms"), 1 if cuerpo.get("desde_cache") else 0, 1 if detalle else 0, origen,
             api_key_id, cuerpo.get("usuario_agendamiento"), ip,
             (cuerpo.get("detalle_error") or cuerpo.get("error") or "")[:500] or None))
    except Exception as e:
        log.error("No se pudo registrar la consulta: %s", e)


def validar(cedula_cruda, detalle=False, origen="api", api_key_id=None, ip=None) -> tuple[int, dict]:
    """(http_status, cuerpo JSON)."""
    cedula = limpiar_cedula(cedula_cruda)
    if not RE_CEDULA.match(cedula):
        cuerpo = {"cedula": cedula, "puede_crear_venta": False, "validado": False,
                  "motivo": "Cédula inválida.", "error": "Cédula inválida (4 a 15 letras o números)."}
        _registrar(cedula or "-", 400, cuerpo, detalle=detalle, origen=origen, api_key_id=api_key_id, ip=ip)
        return 400, cuerpo

    cfg = ajustes.leer()
    clave = (cedula.upper(), bool(detalle))
    en_cache = cache.get(clave, int(cfg.get("cache_segundos") or 0))
    if en_cache:
        cuerpo = {**en_cache, "desde_cache": True}
        _registrar(cedula, 200, cuerpo, detalle=detalle, origen=origen, api_key_id=api_key_id, ip=ip)
        return 200, cuerpo

    inicio = time.perf_counter()
    dias_min = int(cfg["dias_minimos"]) if cfg.get("dias_minimos") is not None else 5
    hoy = date.today()

    # si ya se sabe que agendamiento está caído, no hacer esperar al CRM los 60 s completos
    timeout = (5, 20) if servicios.pool.agenda_caida else (10, 60)

    def consulta(session, base_url):
        filas = esc.consultar(session, base_url, cedula, timeout=timeout)
        # el detalle (OBSERVACION) se abre para los recientes, o para todos si se pidió detalle.
        # moduloagenda atiende de a una por sesión: en paralelo no gana nada
        for f in filas:
            reciente = es_reciente(f, hoy, dias_min)
            if not (reciente or detalle):
                continue
            det = None
            if f.get("_detalle"):
                try:
                    det = esc.consultar_detalle(session, base_url, f["_detalle"], timeout=timeout)
                except esc.SesionCaida:
                    raise
                except Exception as e:
                    if es_falla_red(e):
                        raise
                    log.warning("cedula=%s detalle %s: %s", cedula, f.get("consecutivo"), e)
                    det = {"error": str(e)}
            if reciente:
                f["observacion"] = det.get("observacion") if det and "error" not in det else None
            if detalle:
                f["detalle"] = det or {"error": "sin enlace al detalle"}
        return filas

    def no_validado(status, error, detalle_error):
        cuerpo = {"cedula": cedula, "puede_crear_venta": False, "validado": False,
                  "motivo": f"{error} No se puede crear la venta sin validar la cédula; intente de nuevo en unos minutos.",
                  "error": error, "detalle_error": detalle_error,
                  "consultado_en": datetime.now().isoformat(timespec="seconds"),
                  "duracion_ms": int((time.perf_counter() - inicio) * 1000), "desde_cache": False}
        _registrar(cedula, status, cuerpo, detalle=detalle, origen=origen, api_key_id=api_key_id, ip=ip)
        return status, cuerpo

    try:
        sesion, filas = servicios.pool.ejecutar(consulta)
    except AgendaCaida as e:
        log.error("cedula=%s agendamiento no responde: %s", cedula, e)
        return no_validado(503, "Agendamiento no está respondiendo.", str(e))
    except Ocupado as e:
        log.error("cedula=%s servicio saturado: %s", cedula, e)
        return no_validado(503, "El servicio está atendiendo muchas consultas a la vez.", str(e))
    except SinSesion as e:
        log.error("cedula=%s sin sesión: %s", cedula, e)
        return no_validado(503, "No hay sesión disponible en agendamiento.", str(e))
    except Exception as e:
        log.exception("cedula=%s error consultando", cedula)
        return no_validado(502, "Error consultando agendamiento.", str(e))

    for f in filas:
        f.pop("_detalle", None)
    resultado = evaluar(filas, hoy, dias_min, ajustes.lista(cfg.get("palabras_clave")))
    resultado = autorizadas.aplicar(cedula, resultado)   # excepción manual a la regla
    filas.sort(key=lambda f: (f["dias"] is None, f["dias"] if f["dias"] is not None else 0))
    cuerpo = {
        "cedula": cedula,
        **resultado,
        "validado": True,
        "dias_minimos": dias_min,
        "palabras_clave": ajustes.lista(cfg.get("palabras_clave")),
        "total_escalamientos": len(filas),
        "escalamientos": filas,
        "consultado_en": datetime.now().isoformat(timespec="seconds"),
        "duracion_ms": int((time.perf_counter() - inicio) * 1000),
        "usuario_agendamiento": sesion.usuario,
        "desde_cache": False,
    }
    log.info("cedula=%s puede=%s escalamientos=%d %dms usuario=%s origen=%s", cedula,
             cuerpo["puede_crear_venta"], len(filas), cuerpo["duracion_ms"], sesion.usuario, origen)
    cache.put(clave, cuerpo)
    _registrar(cedula, 200, cuerpo, detalle=detalle, origen=origen, api_key_id=api_key_id, ip=ip)
    if origen == "api" and not cuerpo["puede_crear_venta"]:   # las pruebas desde la web no avisan
        notificaciones.venta_bloqueada(cuerpo, _origen_txt(api_key_id, ip))
    return 200, cuerpo


def _origen_txt(api_key_id, ip) -> str:
    try:
        k = db.one("SELECT nombre FROM cga_api_keys WHERE id=%s", (api_key_id,)) if api_key_id else None
    except Exception:  # noqa: BLE001
        k = None
    return f"API{' · ' + k['nombre'] if k else ''}{' · ' + ip if ip else ''}"
