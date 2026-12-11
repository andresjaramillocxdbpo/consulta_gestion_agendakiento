from datetime import datetime
from pathlib import Path

import pytest

from app import ajustes, alertas, notificaciones as n
from app.sesion import Pool, SesionUsuario, SinSesion, es_clave_invalida

CFG = {"rep_activo": 1, "rep_sesion_correo_id": 1, "rep_para": "a@b.co", "rep_dias": "0,1,2,3,4",
       "rep_hora": "18:00", "rep_ultimo_envio": None}
LUNES_18 = datetime(2026, 12, 7, 18, 0)


def test_toca_reporte_a_la_hora():
    assert not n.toca_reporte(CFG, datetime(2026, 12, 7, 17, 59))
    assert n.toca_reporte(CFG, LUNES_18)
    assert n.toca_reporte(CFG, datetime(2026, 12, 7, 22, 0))          # servicio apagado a las 18: se envía al volver


def test_toca_reporte_una_vez_por_dia():
    assert not n.toca_reporte({**CFG, "rep_ultimo_envio": datetime(2026, 12, 7, 18, 0, 30)}, datetime(2026, 12, 7, 19, 0))
    assert n.toca_reporte({**CFG, "rep_ultimo_envio": datetime(2026, 12, 6, 18, 0)}, LUNES_18)


def test_toca_reporte_dias_y_activo():
    assert not n.toca_reporte(CFG, datetime(2026, 12, 12, 18, 30))     # sábado, no programado
    assert not n.toca_reporte({**CFG, "rep_activo": 0}, LUNES_18)
    assert not n.toca_reporte({**CFG, "rep_para": None}, LUNES_18)


def test_rango():
    assert n.rango("hoy", LUNES_18) == (datetime(2026, 12, 7), LUNES_18)
    assert n.rango("ayer", LUNES_18) == (datetime(2026, 12, 6), datetime(2026, 12, 7))


def test_reporte_resume(monkeypatch):
    base = dict(total=1, dias_desde_ultimo=1, duracion_ms=5000, desde_cache=0, origen="api", llave="CRM",
                usuario_agenda="u", ip="1.1.1.1", error=None, fecha=datetime(2026, 12, 7, 10))
    filas = [dict(base, cedula="1", puede_crear_venta=1, motivo="ok", http_status=200),
             dict(base, cedula="2", puede_crear_venta=0, motivo="no dice CXD", http_status=200),
             dict(base, cedula="3", puede_crear_venta=1, motivo="Cédula autorizada manualmente por x", http_status=200),
             dict(base, cedula="4", puede_crear_venta=0, motivo="caído", http_status=503)]
    monkeypatch.setattr(n.db, "query", lambda *a, **k: filas)
    asunto, html, archivo = n.generar_reporte(datetime(2026, 12, 6), datetime(2026, 12, 7))
    assert "06/12/2026" in asunto
    assert "no dice CXD" in html and "<b>4</b>" in html and "<b>2</b>" in html
    assert archivo.decode("utf-8").count("\n") == 5                    # encabezado + 4


def test_aviso_no_se_repite(monkeypatch):
    monkeypatch.setattr(ajustes, "leer", lambda forzar=False: {"notif_activa": 1, "notif_sesion_correo_id": 1,
                                                               "notif_para": "a@b.co", "notif_repetir_min": 60})
    enviados = []
    monkeypatch.setattr(n, "_en_segundo_plano", lambda *a, **k: enviados.append(a))
    monkeypatch.setattr(n, "_registrar", lambda *a: 9)
    ya = []
    monkeypatch.setattr(n.db, "one", lambda *a, **k: ya[0] if ya else None)
    assert n.venta_bloqueada({"cedula": "123", "motivo": "x", "escalamientos": []}) == 9
    ya.append({"id": 9})
    assert n.venta_bloqueada({"cedula": "123", "motivo": "x", "escalamientos": []}) is None
    assert len(enviados) == 1


def test_aviso_inactivo(monkeypatch):
    monkeypatch.setattr(ajustes, "leer", lambda forzar=False: {"notif_activa": 0})
    assert n.venta_bloqueada({"cedula": "123"}) is None


def test_clave_invalida_detecta():
    assert es_clave_invalida(RuntimeError("Credenciales incorrectas: el usuario o la contraseña no son válidos."))
    assert es_clave_invalida(RuntimeError("El login no fue aceptado: su clave ha vencido"))
    assert not es_clave_invalida(RuntimeError("No llegó el PIN al correo."))


def test_clave_invalida_no_reintenta(monkeypatch):
    avisos = []
    monkeypatch.setattr(ajustes, "leer", lambda forzar=False: {"consultas_por_usuario": 2})
    monkeypatch.setattr(alertas, "avisar", lambda tipo, *a, **k: avisos.append(tipo))
    monkeypatch.setattr("app.sesion.db.execute", lambda *a, **k: None)
    pool = Pool("https://agenda", Path("."))
    s = SesionUsuario({"id": 1, "usuario": "u1", "clave": "x", "sesion_correo_id": 1}, pool)

    class Ag:
        def login(self, u, c):
            raise RuntimeError("Credenciales incorrectas: el usuario o la contraseña no son válidos.")
    s._nuevo_cliente = lambda: Ag()
    monkeypatch.setattr("app.sesion.crypto.descifrar", lambda c: "clave")
    with pytest.raises(SinSesion):
        s._login()
    assert avisos == ["clave_invalida"] and s.estado == "clave_invalida"
    assert s.info()["reintento_en_s"] is None
    with pytest.raises(SinSesion, match="actualícela"):                # no vuelve a intentar con la misma clave
        s._login()
    assert avisos == ["clave_invalida"]
