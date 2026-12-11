"""Pool de sesiones de moduloagenda: abiertas, refrescadas y reabiertas solas.

- Usuarios activos de cga_usuarios (pantalla Usuarios); cada uno lee el PIN de su sesión de correo.
- Cookies en instance/sesiones/<usuario>.pkl: al reiniciar se reutiliza la sesión sin PIN.
- Siempre (24/7) se visita indexadmin.php cada keepalive_min; si la sesión cayó, se reabre.
- Si agendamiento no responde (red, timeout, HTTP 5xx) se marca "caído": se revisa cada TICK
  hasta que vuelva y, mientras tanto, la API responde que no se puede crear la venta.
- Reparto: cada consulta va al usuario activo con sesión abierta y menos consultas en curso. Límites:
  consultas_por_usuario (cupos de cada uno) y max_consultas_simultaneas (total). Si todo está lleno,
  la consulta espera en cola hasta espera_cola_s; si se agota -> Ocupado (la API responde false/503).
- Los logins van de a uno. Tras un login rechazado el usuario espera 1, 5, 15, 30 min
  (si el fallo fue porque agendamiento no respondía, solo ESPERA_AGENDA_CAIDA).
- Login fallido / agendamiento caído / sin sesiones / recuperación -> alertas por correo.
"""

import logging
import pickle
import threading
import time
from datetime import date, datetime

import requests

from . import ajustes, alertas, crypto, db
from .agendamiento import Agendamiento
from .escalamientos import SesionCaida, sesion_caida

log = logging.getLogger("sesion")

_LOGIN_LOCK = threading.Lock()
ESPERA_TRAS_FALLO = [60, 300, 900, 1800]
ESPERA_AGENDA_CAIDA = 30  # s entre intentos de login mientras agendamiento no responde


def es_clave_invalida(e: BaseException) -> bool:
    """moduloagenda rechazó usuario/clave (lo normal cuando la clave venció)."""
    t = str(e).lower()
    return any(x in t for x in ("credenciales incorrectas", "contraseña no son", "vencid", "caducad", "expirad"))


class SinSesion(Exception):
    """Ningún usuario tiene sesión disponible."""


class AgendaCaida(SinSesion):
    """moduloagenda no responde (red, timeout o HTTP 5xx)."""


class Ocupado(SinSesion):
    """Todos los cupos ocupados y se agotó la espera en cola."""


def es_falla_red(e: BaseException | None) -> bool:
    """True si el error (o su causa) es de red / timeout / 5xx: agendamiento no está respondiendo."""
    vistos = 0
    while e is not None and vistos < 10:
        if isinstance(e, AgendaCaida):
            return True
        if isinstance(e, (requests.ConnectionError, requests.Timeout)):
            return True
        if isinstance(e, requests.HTTPError) and e.response is not None and e.response.status_code >= 500:
            return True
        e = e.__cause__ or e.__context__
        vistos += 1
    return False


def _falla_5xx(r, *args, **kwargs):
    """Hook de requests: un 5xx de moduloagenda es "agendamiento caído", no un login rechazado."""
    if r.status_code >= 500:
        r.raise_for_status()


def _con_hook_5xx(ag: Agendamiento) -> Agendamiento:
    ag.session.hooks["response"].append(_falla_5xx)
    original = ag._nueva_session

    def nueva():
        s = original()
        s.hooks["response"].append(_falla_5xx)
        return s
    ag._nueva_session = nueva
    return ag


class SesionUsuario:
    def __init__(self, fila: dict, pool: "Pool"):
        self.pool = pool
        self.id = fila["id"]
        self.usuario = fila["usuario"]
        self.ag: Agendamiento | None = None
        self.lock = threading.Lock()
        self.en_curso = 0
        self.estado = "sin_sesion"   # sin_sesion | activa | error | clave_invalida | agenda_caida
        self.ultimo_error = fila.get("ultimo_error")
        self.ultimo_login = fila.get("ultimo_login_ok")
        self.ultima_verificacion = None
        self.fallos = 0
        self.no_antes_de = 0.0
        self.consultas = 0
        self.pasos: list | None = None  # captura del log durante "Probar login"
        self.actualizar(fila)

    def actualizar(self, fila: dict):
        self.clave_cifrada = fila["clave"]
        self.sesion_correo_id = fila["sesion_correo_id"]
        # consultas simultáneas de este usuario (el pool reparte y controla los cupos)
        self.cupos = max(1, int(ajustes.leer().get("consultas_por_usuario") or 2))
        self._n_cupos = self.cupos

    @property
    def _cookies(self):
        return self.pool.dir_sesiones / f"{self.usuario}.pkl"

    def _log(self, m):
        log.info("[%s] %s", self.usuario, m)
        if self.pasos is not None:
            self.pasos.append(str(m))

    # ── sesión ────────────────────────────────────────────────────────────────
    def _nuevo_cliente(self) -> Agendamiento:
        from . import servicios
        from .correo import pin_provider
        if not self.sesion_correo_id:
            raise RuntimeError("El usuario no tiene sesión de correo para el PIN.")
        pin = pin_provider(servicios.store, servicios.msal_cfg, self.sesion_correo_id, logger=self._log)
        return _con_hook_5xx(Agendamiento(self.pool.base_url, pin_provider=pin, hilos=self._n_cupos,
                                          logger=self._log))

    def _verificar(self, ag: Agendamiento) -> bool:
        r = ag.session.get(f"{ag.base_url}/indexadmin.php", timeout=(10, 30))  # 5xx: el hook lanza
        self.ultima_verificacion = datetime.now()
        self.pool.marcar_ok()
        if self.estado == "agenda_caida":
            self.estado, self.ultimo_error = "sin_sesion", None
        return r.status_code == 200 and not sesion_caida(r.text) and "logout.php" in r.text.lower()

    def _guardar_cookies(self, ag):
        self.pool.dir_sesiones.mkdir(parents=True, exist_ok=True)
        self._cookies.write_bytes(pickle.dumps(ag.session.cookies))

    def _cargar_cookies(self) -> Agendamiento | None:
        if not self._cookies.exists():
            return None
        try:
            ag = self._nuevo_cliente()
            ag.session.cookies.update(pickle.loads(self._cookies.read_bytes()))
            return ag if self._verificar(ag) else None
        except Exception as e:
            if es_falla_red(e):
                self.estado = "agenda_caida"
                self.ultimo_error = f"Agendamiento no responde: {e}"
                self.pool.marcar_caida(e)
                raise AgendaCaida(str(e)) from e
            log.warning("[%s] no se pudo reutilizar la sesión guardada: %s", self.usuario, e)
            return None

    def _login(self) -> Agendamiento:
        if self.no_antes_de == float("inf"):
            raise SinSesion(f"{self.usuario}: clave rechazada; actualícela en Usuarios ({self.ultimo_error})")
        if time.time() < self.no_antes_de:
            espera = int(self.no_antes_de - time.time())
            raise SinSesion(f"{self.usuario} en espera {espera}s tras fallo: {self.ultimo_error}")
        with _LOGIN_LOCK:
            self._log("iniciando login")
            try:
                ag = self._nuevo_cliente()
                if not ag.login(self.usuario, crypto.descifrar(self.clave_cifrada)):
                    raise RuntimeError("No llegó el PIN al correo.")
            except Exception as e:
                if es_falla_red(e):
                    self.estado = "agenda_caida"
                    self.ultimo_error = f"Agendamiento no responde: {e}"
                    self.no_antes_de = time.time() + ESPERA_AGENDA_CAIDA
                    log.error("[%s] login: agendamiento no responde: %s", self.usuario, e)
                    self.pool.marcar_caida(e)
                    raise AgendaCaida(str(e)) from e
                self.fallos += 1
                self.estado, self.ultimo_error = "error", str(e)
                db.execute("UPDATE cga_usuarios SET ultimo_error=%s, ultimo_error_at=NOW() WHERE id=%s",
                           (str(e)[:500], self.id))
                if es_clave_invalida(e):
                    # reintentar con la misma clave solo arriesga bloquear la cuenta:
                    # se espera a que la actualicen en Usuarios (o a "Reconectar ahora")
                    self.estado = "clave_invalida"
                    self.no_antes_de = float("inf")
                    log.error("[%s] clave rechazada (¿vencida?): %s", self.usuario, e)
                    alertas.avisar("clave_invalida", f"moduloagenda rechazó la clave del usuario {self.usuario}; "
                                   "lo más probable es que haya vencido. Cámbiela en moduloagenda y actualícela en "
                                   "la pantalla Usuarios. Mientras tanto este usuario no se usa ni se reintenta.",
                                   clave=self.usuario, datos={"Usuario": self.usuario, "Error": e})
                else:
                    espera = ESPERA_TRAS_FALLO[min(self.fallos, len(ESPERA_TRAS_FALLO)) - 1]
                    self.no_antes_de = time.time() + espera
                    log.error("[%s] login fallido (%s): %s", self.usuario, self.fallos, e)
                    alertas.avisar("login_fallido", f"El usuario {self.usuario} no pudo iniciar sesión en "
                                   f"moduloagenda. Se reintentará en {espera // 60} min.", clave=self.usuario,
                                   datos={"Usuario": self.usuario, "Error": e, "Intentos seguidos": self.fallos})
                raise SinSesion(str(e)) from e
        self._guardar_cookies(ag)
        recuperado = self.fallos > 0
        self.fallos, self.ultimo_error, self.no_antes_de = 0, None, 0.0
        self.ultimo_login = datetime.now()
        self.pool.marcar_ok()
        db.execute("UPDATE cga_usuarios SET ultimo_login_ok=NOW(), ultimo_error=NULL WHERE id=%s", (self.id,))
        self._log("sesión abierta")
        if recuperado:
            alertas.avisar("recuperado", f"El usuario {self.usuario} volvió a iniciar sesión.", clave=self.usuario)
        return ag

    def asegurar(self, forzar_login=False, ag_caido=None) -> Agendamiento:
        with self.lock:
            if self.ag is not None and not forzar_login and (ag_caido is None or self.ag is not ag_caido):
                return self.ag
            ag = None if (forzar_login or ag_caido) else self._cargar_cookies()
            if ag is None:
                ag = self._login()
            else:
                self._log("sesión guardada reutilizada")
            self.ag, self.estado = ag, "activa"
            if self.fallos == 0:
                self.ultimo_error = None
            return ag

    def mantener(self):
        try:
            with self.lock:
                ag = self.ag
            if ag is None:
                self.asegurar()
            elif self._verificar(ag):
                self.estado = "activa"
                self._guardar_cookies(ag)
            else:
                log.warning("[%s] la sesión se cerró; reabriendo", self.usuario)
                self.estado = "sin_sesion"
                self.asegurar(ag_caido=ag)
        except SinSesion as e:
            if es_falla_red(e):
                self.estado = "agenda_caida"
                self.ultimo_error = f"Agendamiento no responde: {e}"
                self.pool.marcar_caida(e)
        except Exception as e:
            if es_falla_red(e):
                self.estado = "agenda_caida"
                self.ultimo_error = f"Agendamiento no responde: {e}"
                self.pool.marcar_caida(e)
            log.warning("[%s] keepalive: %s", self.usuario, e)

    def reconectar(self, pasos: list | None = None) -> Agendamiento:
        """Login nuevo a pedido (botones Reconectar / Probar login): ignora la espera tras fallo."""
        self.no_antes_de = 0.0
        self.pasos = pasos
        try:
            return self.asegurar(forzar_login=True)
        finally:
            self.pasos = None

    # ── uso ───────────────────────────────────────────────────────────────────
    def ejecutar(self, fn):
        """Corre fn con la sesión de este usuario. El cupo lo reserva y libera el Pool."""
        ag = self.asegurar()
        try:
            try:
                resultado = fn(ag.session_hilo(), ag.base_url)
            except SesionCaida:
                log.warning("[%s] sesión caída durante la consulta; reabriendo", self.usuario)
                self.estado = "sin_sesion"
                ag = self.asegurar(ag_caido=ag)
                resultado = fn(ag.session_hilo(), ag.base_url)
        except SinSesion:
            raise
        except Exception as e:
            if es_falla_red(e):
                self.estado = "agenda_caida"
                self.ultimo_error = f"Agendamiento no responde: {e}"
                self.pool.marcar_caida(e)
                raise AgendaCaida(str(e)) from e
            raise
        self.estado, self.ultimo_error = "activa", None
        self.pool.marcar_ok()
        return resultado

    def info(self) -> dict:
        espera = (0 if self.no_antes_de == float("inf")
                  else max(0, int(self.no_antes_de - time.time())))
        return {
            "id": self.id,
            "usuario": self.usuario,
            "estado": self.estado,
            "en_curso": self.en_curso,
            "cupos": self.cupos,
            "consultas": self.consultas,
            "ultimo_login": self.ultimo_login.isoformat(sep=" ", timespec="seconds") if self.ultimo_login else None,
            "ultima_verificacion": (self.ultima_verificacion.isoformat(sep=" ", timespec="seconds")
                                    if self.ultima_verificacion else None),
            "ultimo_error": self.ultimo_error,
            "reintento_en_s": espera or None,
        }


class Pool:
    TICK = 20  # s

    def __init__(self, base_url: str, dir_sesiones):
        self.base_url = base_url
        self.dir_sesiones = dir_sesiones
        self.sesiones: dict[int, SesionUsuario] = {}
        self._lock = threading.Lock()
        self._parar = threading.Event()
        self._hilo = None
        self._ultima_limpieza = None
        self._sin_sesiones = False
        self.caida_desde: datetime | None = None   # agendamiento no responde desde...
        self.caida_error: str | None = None
        self._caida_lock = threading.Lock()
        self._cond = threading.Condition()   # cupos: reservar / liberar
        self.en_curso_total = 0
        self.en_cola = 0

    # ── estado de agendamiento ───────────────────────────────────────────────
    @property
    def agenda_caida(self) -> bool:
        return self.caida_desde is not None

    def marcar_caida(self, error):
        with self._caida_lock:
            self.caida_error = str(error)[:300]
            if self.caida_desde is not None:
                return
            self.caida_desde = datetime.now()
        log.error("Agendamiento no responde: %s", error)
        alertas.avisar("agendamiento_caido", "moduloagenda no está respondiendo. Mientras siga así, la API "
                       "responde que NO se puede crear la venta (no puede validar la cédula). Se reintenta cada "
                       f"{self.TICK} s.", clave="agendamiento", datos={"Error": error})

    def marcar_ok(self):
        with self._caida_lock:
            if self.caida_desde is None:
                return
            desde, self.caida_desde, self.caida_error = self.caida_desde, None, None
        minutos = int((datetime.now() - desde).total_seconds() // 60)
        log.info("Agendamiento volvió a responder (caído %s min)", minutos)
        alertas.avisar("recuperado", f"moduloagenda volvió a responder después de {minutos} min. "
                       "La API vuelve a validar cédulas.", clave="agendamiento")

    def estado_agenda(self) -> dict:
        return {"caido": self.agenda_caida,
                "desde": self.caida_desde.isoformat(sep=" ", timespec="seconds") if self.caida_desde else None,
                "error": self.caida_error}

    def recargar(self):
        """Sincroniza con cga_usuarios (activos). Conserva las sesiones abiertas de los que siguen."""
        ajustes.invalidar()
        filas = {f["id"]: f for f in db.query("SELECT * FROM cga_usuarios WHERE isactive=1")}
        with self._lock:
            for uid in list(self.sesiones):
                s = self.sesiones[uid]
                f = filas.get(uid)
                if not f or f["usuario"] != s.usuario:
                    del self.sesiones[uid]
                elif f["clave"] != s.clave_cifrada or f["sesion_correo_id"] != s.sesion_correo_id:
                    s.actualizar(f)
                    s.ag, s.estado, s.no_antes_de, s.fallos = None, "sin_sesion", 0.0, 0  # credenciales nuevas
                else:
                    s.actualizar(f)
            for uid, f in filas.items():
                if uid not in self.sesiones:
                    self.sesiones[uid] = SesionUsuario(f, self)

    def obtener(self, uid: int) -> SesionUsuario | None:
        with self._lock:
            return self.sesiones.get(uid)

    def iniciar(self):
        self.recargar()
        self._hilo = threading.Thread(target=self._mantenimiento, name="keepalive", daemon=True)
        self._hilo.start()

    def vivo(self) -> bool:
        return bool(self._hilo and self._hilo.is_alive())

    def detener(self):
        self._parar.set()

    def _mantenimiento(self):
        ultima = {}
        ultima_recarga = time.time()
        while not self._parar.is_set():
            try:
                cfg = ajustes.leer()
                if time.time() - ultima_recarga > 300:
                    self.recargar()
                    ultima_recarga = time.time()
                # caído: revisar en cada tick para notar rápido que volvió
                cada = self.TICK if self.agenda_caida else max(1, int(cfg.get("keepalive_min") or 4)) * 60
                with self._lock:
                    sesiones = list(self.sesiones.values())
                for s in sesiones:
                    if self._parar.is_set():
                        break
                    if s.ag is None or s.estado != "activa" or time.time() - ultima.get(s.id, 0) >= cada:
                        if s.ag is None and time.time() < s.no_antes_de:
                            continue
                        s.mantener()
                        ultima[s.id] = time.time()
                self._limpiar(cfg)
            except Exception as e:
                log.error("mantenimiento: %s", e)
            self._parar.wait(self.TICK)

    def _limpiar(self, cfg):
        hoy = date.today()
        if self._ultima_limpieza == hoy:
            return
        self._ultima_limpieza = hoy
        dias = int(cfg.get("retencion_dias") or 90)
        n = db.execute("DELETE FROM cga_consultas WHERE fecha < NOW() - INTERVAL %s DAY", (dias,))
        db.execute("DELETE FROM cga_alertas WHERE fecha < NOW() - INTERVAL %s DAY", (dias,))
        db.execute("DELETE FROM cga_envios WHERE fecha < NOW() - INTERVAL %s DAY", (dias,))
        log.info("Limpieza: registros de más de %s días eliminados (%s consultas)", dias, n)

    # ── reparto de consultas ─────────────────────────────────────────────────
    @staticmethod
    def _limites() -> tuple[int, int]:
        cfg = ajustes.leer()
        return (max(1, int(cfg.get("max_consultas_simultaneas") or 10)),
                max(1, int(cfg.get("espera_cola_s") or 60)))

    def _reservar(self, excluir: set, hasta: float, maximo: int) -> "SesionUsuario | None":
        """Reserva un cupo en el usuario menos cargado; si todos están llenos espera en cola.

        None si no queda ningún usuario utilizable (todos excluidos o en espera tras fallo).
        Ocupado si se agotó la espera.
        """
        with self._cond:
            self.en_cola += 1
            try:
                while True:
                    ahora = time.time()
                    with self._lock:
                        usables = [s for s in self.sesiones.values()
                                   if s.id not in excluir and s.no_antes_de <= ahora]
                    if not usables:
                        return None
                    libres = ([s for s in usables if s.en_curso < s.cupos]
                              if self.en_curso_total < maximo else [])
                    if libres:
                        # primero los que tienen sesión abierta, luego el menos cargado, luego el menos usado
                        s = min(libres, key=lambda s: (s.estado != "activa", s.en_curso, s.consultas))
                        s.en_curso += 1
                        self.en_curso_total += 1
                        return s
                    if ahora >= hasta:
                        raise Ocupado(f"{self.en_curso_total} consultas en curso y {self.en_cola - 1} más en cola")
                    self._cond.wait(min(hasta - ahora, 5))
            finally:
                self.en_cola -= 1

    def _liberar(self, s: SesionUsuario):
        with self._cond:
            s.en_curso -= 1
            s.consultas += 1
            self.en_curso_total -= 1
            self._cond.notify()

    def ejecutar(self, fn):
        maximo, espera = self._limites()
        hasta = time.time() + espera
        errores, excluir = [], set()
        while True:
            s = self._reservar(excluir, hasta, maximo)   # puede lanzar Ocupado
            if s is None:
                break
            try:
                resultado = s.ejecutar(fn)
                if self._sin_sesiones:
                    self._sin_sesiones = False
                    alertas.avisar("recuperado", f"La API vuelve a responder (usuario {s.usuario}).", clave="api")
                return s, resultado
            except AgendaCaida as e:
                # agendamiento no responde: con otro usuario pasaría lo mismo
                raise AgendaCaida(f"{s.usuario}: {e}") from e
            except SinSesion as e:
                errores.append(f"{s.usuario}: {e}")
                excluir.add(s.id)   # probar con el siguiente usuario
            finally:
                self._liberar(s)
        if self.agenda_caida:
            raise AgendaCaida(self.caida_error or "agendamiento no responde")
        with self._lock:
            hay = bool(self.sesiones)
        motivo = ("; ".join(errores) or
                  ("todos los usuarios están en espera tras fallos de login" if hay
                   else "no hay usuarios de agendamiento activos"))
        self._sin_sesiones = True
        alertas.avisar("sin_sesiones", "La API recibió una consulta y no hubo ningún usuario de agendamiento "
                       "con sesión disponible. El CRM recibió que no se puede crear la venta (503).", clave="api",
                       datos={"Detalle": motivo})
        raise SinSesion(motivo)

    def carga(self) -> dict:
        maximo, espera = self._limites()
        with self._lock:
            sesiones = list(self.sesiones.values())
        capacidad = sum(s.cupos for s in sesiones if s.no_antes_de <= time.time())
        return {"en_curso": self.en_curso_total, "en_cola": self.en_cola, "maximo": maximo,
                "capacidad": min(maximo, capacidad), "espera_cola_s": espera}

    def info(self) -> list[dict]:
        with self._lock:
            return [s.info() for s in self.sesiones.values()]
