"""Agendamiento caído: se detecta y la API responde que no se puede crear la venta."""

from pathlib import Path

import pytest
import requests

from app import ajustes, alertas, servicios, validacion
from app.sesion import AgendaCaida, Pool, SesionUsuario, SinSesion, es_falla_red


@pytest.fixture(autouse=True)
def sin_base(monkeypatch):
    avisos = []
    monkeypatch.setattr(ajustes, "leer", lambda forzar=False: {"consultas_por_usuario": 2, "cache_segundos": 0,
                                                               "dias_minimos": 5})
    monkeypatch.setattr(alertas, "avisar", lambda tipo, *a, **k: avisos.append(tipo))
    monkeypatch.setattr(validacion, "_registrar", lambda *a, **k: None)
    return avisos


def _http(status):
    r = requests.Response()
    r.status_code = status
    return requests.HTTPError(response=r)


def test_es_falla_red():
    assert es_falla_red(requests.ConnectionError("x"))
    assert es_falla_red(requests.ReadTimeout("x"))
    assert es_falla_red(_http(503))
    assert not es_falla_red(_http(404))
    assert not es_falla_red(ValueError("CSRF token not found"))
    try:
        try:
            raise requests.ConnectTimeout("x")
        except Exception as e:
            raise RuntimeError("envuelto") from e
    except RuntimeError as e:
        assert es_falla_red(e)


def _pool_con_usuario(fallo):
    pool = Pool("https://agenda", Path("."))
    s = SesionUsuario({"id": 1, "usuario": "u1", "clave": "x", "sesion_correo_id": 1}, pool)

    class Ag:
        base_url = "https://agenda"
        def session_hilo(self):
            return None
    s.asegurar = lambda *a, **k: Ag()
    pool.sesiones[1] = s

    def fn(session, base):
        if fallo:
            raise fallo
        return ["ok"]
    return pool, s, fn


def test_pool_marca_caida_y_recupera(sin_base):
    pool, s, fn = _pool_con_usuario(requests.ConnectionError("no route"))
    with pytest.raises(AgendaCaida):
        pool.ejecutar(fn)
    assert pool.agenda_caida and s.estado == "agenda_caida"
    assert sin_base == ["agendamiento_caido"]
    with pytest.raises(AgendaCaida):  # sigue caído: no se repite la alerta
        pool.ejecutar(fn)
    assert sin_base == ["agendamiento_caido"]

    _, _, fn_ok = _pool_con_usuario(None)
    usuario, res = pool.ejecutar(fn_ok)
    assert res == ["ok"] and not pool.agenda_caida and s.estado == "activa"
    assert sin_base == ["agendamiento_caido", "recuperado"]


def test_error_de_aplicacion_no_es_caida():
    pool, _, fn = _pool_con_usuario(ValueError("html raro"))
    with pytest.raises(ValueError):
        pool.ejecutar(fn)
    assert not pool.agenda_caida


@pytest.mark.parametrize("error,status", [
    (AgendaCaida("timeout"), 503),
    (SinSesion("sin usuarios"), 503),
    (ValueError("html raro"), 502),
])
def test_api_no_deja_crear_venta_si_no_pudo_consultar(monkeypatch, error, status):
    class PoolFalla:
        agenda_caida = False
        def ejecutar(self, fn):
            raise error
    monkeypatch.setattr(servicios, "pool", PoolFalla())
    st, cuerpo = validacion.validar("1234567890")
    assert st == status
    assert cuerpo["puede_crear_venta"] is False and cuerpo["validado"] is False
    assert cuerpo["motivo"]


def test_cedula_invalida_no_deja_crear():
    st, cuerpo = validacion.validar("12")
    assert st == 400 and cuerpo["puede_crear_venta"] is False
