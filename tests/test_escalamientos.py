from datetime import date

import pytest

from app import escalamientos as esc
from app.regla import evaluar

LISTADO = """<html><body><table>
<tr><td>#</td><td>CONSECUTIVO</td><td>CEDULA</td><td>NOMBRE</td><td>SERVICIO</td><td>FECHA</td>
<td>FECHA INGRESO</td><td>CASOASIGNADO</td><td>DOCUMENTOSCONSULTADOS</td><td>ESTADO</td><td>ACCIONES</td></tr>
<tr><td><div>1</div></td><td><div>100</div></td><td>123456</td><td>PEPE PEREZ</td><td>TRIPLE PLAY</td>
<td>
  04-DIC-26 </td><td>2026/12/04</td><td> APROBADO </td><td><img alt="x"></td><td>CERRADA</td>
<td><input type="button" onclick="editar('100','cerrar','1')"></td></tr>
<tr><td>2</td><td>99</td><td>123456</td><td>PEPE PEREZ</td><td>TV</td><td>01-MAR-26</td><td>2026/03/01</td>
<td>RECHAZADO</td><td></td><td>CERRADA</td><td></td></tr>
</table></body></html>"""

DETALLE = """<form><table><tr><td class="contenidotablas"><b>NOMBRE COMPLETO</b></td><td>PEPE PEREZ</td>
<td class="contenidotablas"><b>RENTA MENSUAL</b></td><td>COP&nbsp;1000</td></tr></table>
<table><tr><td class="Descripcion">RESPUESTA CASO</td><td><select disabled><option value="1" selected>APROBADO</option></select></td>
<td class="Descripcion">OBSERVACIONES</td><td><textarea> OK </textarea></td></tr></table></form>"""


def test_parse_listado():
    filas = esc.parse_listado(LISTADO)
    assert [f["consecutivo"] for f in filas] == ["100", "99"]
    assert filas[0]["fecha"] == "04-DIC-26"
    assert filas[0]["caso_asignado"] == "APROBADO"
    assert filas[0]["_detalle"] == ("100", "cerrar", "1")
    assert filas[1]["_detalle"] is None


def test_sesion_caida():
    with pytest.raises(esc.SesionCaida):
        esc.parse_listado("<b>Se Ha Denegado El Acceso</b> [La Autenticacion Fallo]")


def test_parse_detalle():
    d = esc.parse_detalle(DETALLE)
    assert d == {"nombre_completo": "PEPE PEREZ", "renta_mensual": "COP 1000",
                 "respuesta_caso": "APROBADO", "observaciones": "OK"}


@pytest.mark.parametrize("valor,esperado", [
    ("2026/03/05", date(2026, 3, 5)), ("05-MAR-26", date(2026, 3, 5)),
    ("05-DIC-26", date(2026, 12, 5)), ("05-DEC-2026", date(2026, 12, 5)), ("", None), ("xx", None)])
def test_parse_fecha(valor, esperado):
    assert esc.parse_fecha(valor) == esperado


def test_regla_sin_escalamientos():
    assert evaluar([], date(2026, 12, 7), 5)["puede_crear_venta"] is True


def _filas(obs_reciente=None):
    filas = esc.parse_listado(LISTADO)   # 04-DIC-26 (reciente) y 01-MAR-26
    filas[0]["observacion"] = obs_reciente
    return filas


def test_regla_reciente_sin_cxd_bloquea():
    r = evaluar(_filas("CLIENTE SOLICITA REVISION"), date(2026, 12, 7), 5)
    assert r["puede_crear_venta"] is False
    assert r["dias_desde_ultimo"] == 3
    assert r["fecha_habilitacion"] == "2026-12-10"   # 5 días o menos bloquea: desde el día 6
    assert "no dice CXD" in r["motivo"]


def test_regla_reciente_con_cxd_permite():
    filas = _filas("venta gestionada por cxd bpo")
    r = evaluar(filas, date(2026, 12, 7), 5)
    assert r["puede_crear_venta"] is True
    assert filas[0]["palabra_clave"] == "CXD" and filas[0]["bloquea"] is False


def test_regla_palabras_configurables():
    assert evaluar(_filas("ALIADO XYZ"), date(2026, 12, 7), 5, ["CXD", "XYZ"])["puede_crear_venta"] is True
    assert evaluar(_filas("CXD"), date(2026, 12, 7), 5, [])["puede_crear_venta"] is False


def test_regla_observacion_no_leida_bloquea():
    r = evaluar(_filas(None), date(2026, 12, 7), 5)
    assert r["puede_crear_venta"] is False and "no se pudo leer" in r["motivo"]


def test_regla_cinco_dias_bloquea_seis_permite():
    assert evaluar(_filas("X"), date(2026, 12, 9), 5)["puede_crear_venta"] is False    # 5 días
    assert evaluar(_filas("X"), date(2026, 12, 10), 5)["puede_crear_venta"] is True    # 6 días


def test_regla_dias_configurables():
    assert evaluar(_filas("X"), date(2026, 12, 7), 2)["puede_crear_venta"] is True     # 3 días > 2


def test_regla_usa_fecha_y_no_fecha_ingreso():
    e = {"consecutivo": "1", "fecha": "01-DIC-26", "fecha_ingreso": "2026/12/06", "observacion": "X"}
    assert evaluar([e], date(2026, 12, 7), 5)["puede_crear_venta"] is True              # FECHA: 6 días


def test_regla_sin_fecha_bloquea():
    r = evaluar([{"consecutivo": "1", "fecha": "", "fecha_ingreso": ""}], date(2026, 12, 7), 5)
    assert r["puede_crear_venta"] is False


def test_solo_cedula_exacta():
    filas = [{"cedula": "999999999"}, {"cedula": "1999999999"}, {"cedula": "0999999999"},
             {"cedula": "999999999999"}]
    assert esc.solo_cedula(filas, "999.999.999") == [{"cedula": "999999999"}, {"cedula": "0999999999"}]
