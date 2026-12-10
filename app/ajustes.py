"""Configuración editable (fila cga_config id=1), con caché corto en memoria."""

import threading
import time

from . import db

_cache = {"t": 0.0, "v": None}
_lock = threading.Lock()
TTL = 15  # s


def leer(forzar: bool = False) -> dict:
    with _lock:
        if forzar or not _cache["v"] or time.time() - _cache["t"] > TTL:
            _cache["v"] = db.one("SELECT * FROM cga_config WHERE id=1") or {}
            _cache["t"] = time.time()
        return dict(_cache["v"])


def invalidar():
    with _lock:
        _cache["t"] = 0.0


def lista(texto: str | None) -> list[str]:
    return [x.strip().upper() for x in (texto or "").split(",") if x.strip()]
