"""API keys para el CRM. Solo se guarda el sha256; la llave completa se muestra una vez al crearla."""

import hashlib
import ipaddress
import secrets
import threading
import time
from datetime import date

from . import db

PREFIJO = "cga_"
_cache = {"t": 0.0, "llaves": {}}
_lock = threading.Lock()
TTL = 30


def _hash(llave: str) -> str:
    return hashlib.sha256(llave.encode("utf-8")).hexdigest()


def crear(nombre: str, ips: str | None, expira: date | None, creado_por: str | None) -> str:
    llave = PREFIJO + secrets.token_urlsafe(32)
    db.execute("INSERT INTO cga_api_keys (nombre, prefijo, hash, ips, expira, creado_por) VALUES (%s,%s,%s,%s,%s,%s)",
               (nombre, llave[:12], _hash(llave), ips or None, expira, creado_por))
    invalidar()
    return llave


def importar(nombre: str, llave: str, creado_por: str | None = None):
    """Registra una llave existente (p. ej. la que ya usa el CRM)."""
    if not db.one("SELECT id FROM cga_api_keys WHERE hash=%s", (_hash(llave),)):
        db.execute("INSERT INTO cga_api_keys (nombre, prefijo, hash, creado_por) VALUES (%s,%s,%s,%s)",
                   (nombre, llave[:12], _hash(llave), creado_por))
        invalidar()


def invalidar():
    with _lock:
        _cache["t"] = 0.0


def _llaves() -> dict:
    with _lock:
        if time.time() - _cache["t"] > TTL:
            _cache["llaves"] = {r["hash"]: r for r in db.query("SELECT * FROM cga_api_keys WHERE activo=1")}
            _cache["t"] = time.time()
        return _cache["llaves"]


def _ip_permitida(ip: str, permitidas: str | None) -> bool:
    reglas = [x.strip() for x in (permitidas or "").split(",") if x.strip()]
    if not reglas:
        return True
    try:
        dir_ip = ipaddress.ip_address(ip)
    except ValueError:
        return False
    for r in reglas:
        try:
            if dir_ip in ipaddress.ip_network(r, strict=False):
                return True
        except ValueError:
            continue
    return False


def validar(llave: str, ip: str) -> tuple[dict | None, str | None]:
    """(fila, None) si la llave sirve; (None, motivo) si no."""
    if not llave:
        return None, "Falta la API key (header X-API-Key o Authorization: Bearer)."
    fila = _llaves().get(_hash(llave))
    if not fila:
        return None, "API key inválida o inactiva."
    if fila["expira"] and fila["expira"] < date.today():
        return None, "La API key está vencida."
    if not _ip_permitida(ip, fila["ips"]):
        return None, f"La IP {ip} no está permitida para esta API key."
    return fila, None


def registrar_uso(key_id: int, ip: str):
    try:
        db.execute("UPDATE cga_api_keys SET usos=usos+1, ultimo_uso=NOW(), ultima_ip=%s WHERE id=%s", (ip, key_id))
    except Exception:
        pass
