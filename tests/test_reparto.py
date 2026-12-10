"""Reparto de consultas entre usuarios: cupos por usuario, máximo total y cola."""

import threading
import time
from pathlib import Path

import pytest

from app import ajustes, alertas
from app.sesion import Ocupado, Pool, SesionUsuario

CFG = {"consultas_por_usuario": 2, "max_consultas_simultaneas": 10, "espera_cola_s": 5}


@pytest.fixture(autouse=True)
def sin_base(monkeypatch):
    monkeypatch.setattr(ajustes, "leer", lambda forzar=False: dict(CFG))
    monkeypatch.setattr(alertas, "avisar", lambda *a, **k: None)


def _pool(n_usuarios, **cfg):
    CFG.update({"consultas_por_usuario": 2, "max_consultas_simultaneas": 10, "espera_cola_s": 5}, **cfg)
    pool = Pool("https://agenda", Path("."))

    class Ag:
        base_url = "https://agenda"
        def session_hilo(self):
            return None
    for i in range(1, n_usuarios + 1):
        s = SesionUsuario({"id": i, "usuario": f"u{i}", "clave": "x", "sesion_correo_id": 1}, pool)
        s.asegurar = lambda *a, **k: Ag()
        s.estado = "activa"
        pool.sesiones[i] = s
    return pool


def _lanzar(pool, n, dura):
    """n consultas a la vez; devuelve (usuarios que atendieron, pico de concurrencia, errores)."""
    usados, errores = [], []
    activo, pico, lock = [0], [0], threading.Lock()

    def fn(session, base):
        with lock:
            activo[0] += 1
            pico[0] = max(pico[0], activo[0])
        time.sleep(dura)
        with lock:
            activo[0] -= 1

    def una():
        try:
            s, _ = pool.ejecutar(fn)
            usados.append(s.usuario)
        except Exception as e:
            errores.append(e)
    hilos = [threading.Thread(target=una) for _ in range(n)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    return usados, pico[0], errores


def test_usa_todos_los_usuarios():
    pool = _pool(3)
    usados, pico, errores = _lanzar(pool, 6, 0.3)
    assert not errores
    assert sorted(set(usados)) == ["u1", "u2", "u3"]
    assert pico == 6                       # 3 usuarios × 2 cupos, todo en paralelo


def test_respeta_maximo_total_y_encola():
    pool = _pool(3, max_consultas_simultaneas=4)
    usados, pico, errores = _lanzar(pool, 8, 0.2)
    assert not errores and len(usados) == 8
    assert pico == 4                       # nunca más de 4 a la vez; el resto esperó turno
    assert pool.en_curso_total == 0 and pool.en_cola == 0


def test_cupos_por_usuario():
    pool = _pool(1, consultas_por_usuario=1)
    usados, pico, errores = _lanzar(pool, 3, 0.1)
    assert not errores and pico == 1


def test_cola_agotada_da_ocupado():
    pool = _pool(1, consultas_por_usuario=1, espera_cola_s=1)
    usados, pico, errores = _lanzar(pool, 2, 1.5)
    assert len(usados) == 1 and len(errores) == 1 and isinstance(errores[0], Ocupado)


def test_prefiere_sesion_abierta():
    pool = _pool(2)
    pool.sesiones[1].estado = "sin_sesion"
    s, _ = pool.ejecutar(lambda session, base: None)
    assert s.usuario == "u2"
