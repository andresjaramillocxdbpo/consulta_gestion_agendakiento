"""Consulta y lectura de escalamientos de cartera (Cartera > Escalamiento::Consultar)."""

import re
from datetime import date, datetime

from lxml import html as lhtml

RUTA = "/Interfaces/DataCredito/Excepciones/Ascesor/"
RE_EDITAR = re.compile(r"editar\('([^']*)'\s*,\s*'([^']*)'\s*,\s*'([^']*)'\)")
RE_ESPACIOS = re.compile(r"\s+")

MESES = {"ENE": 1, "JAN": 1, "FEB": 2, "MAR": 3, "ABR": 4, "APR": 4, "MAY": 5, "JUN": 6,
         "JUL": 7, "AGO": 8, "AUG": 8, "SEP": 9, "SET": 9, "OCT": 10, "NOV": 11, "DIC": 12, "DEC": 12}

# Encabezado de la tabla -> clave en la respuesta
COLUMNAS = {
    "CONSECUTIVO": "consecutivo",
    "CEDULA": "cedula",
    "NOMBRE": "nombre",
    "SERVICIO": "servicio",
    "FECHA": "fecha",
    "FECHA INGRESO": "fecha_ingreso",
    "CASOASIGNADO": "caso_asignado",
    "CASO ASIGNADO": "caso_asignado",
    "ESTADO": "estado",
}


class SesionCaida(Exception):
    """moduloagenda respondió el login o la página de acceso denegado."""


def sesion_caida(texto: str) -> bool:
    t = texto.lower()
    return ("autenticacion fallo" in t or "autenticación falló" in t
            or "logincsrf" in t or "id='registro'" in t or 'id="registro"' in t)


def _texto(el) -> str:
    return RE_ESPACIOS.sub(" ", el.text_content()).strip()


def parse_fecha(valor: str) -> date | None:
    """'2026/03/05', '2026-03-05', '05/03/2026' o '05-MAR-26'."""
    v = (valor or "").strip().upper()
    if not v:
        return None
    for fmt in ("%Y/%m/%d", "%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(v, fmt).date()
        except ValueError:
            pass
    m = re.fullmatch(r"(\d{1,2})-([A-Z]{3})-(\d{2}|\d{4})", v)
    if m and m.group(2) in MESES:
        anio = int(m.group(3))
        anio = anio + 2000 if anio < 100 else anio
        try:
            return date(anio, MESES[m.group(2)], int(m.group(1)))
        except ValueError:
            return None
    return None


def parse_listado(texto: str) -> list[dict]:
    """Filas de la tabla de resultados de consulta.php."""
    if sesion_caida(texto):
        raise SesionCaida("sesión no autenticada")
    root = lhtml.fromstring(texto)
    filas = []
    for tabla in root.iter("table"):
        trs = tabla.xpath("./tr|./tbody/tr|./thead/tr")
        encabezado = None
        for tr in trs:
            celdas = tr.xpath("./td|./th")
            textos = [_texto(c).upper() for c in celdas]
            if encabezado is None:
                if "CONSECUTIVO" in textos and "CEDULA" in textos:
                    encabezado = textos
                continue
            if len(celdas) != len(encabezado):
                continue
            fila = {}
            for nombre, celda in zip(encabezado, celdas):
                clave = COLUMNAS.get(nombre)
                if clave:
                    fila[clave] = _texto(celda)
            if not fila.get("consecutivo"):
                continue
            m = RE_EDITAR.search(lhtml.tostring(tr, encoding="unicode"))
            fila["_detalle"] = m.groups() if m else None
            filas.append(fila)
        if encabezado:
            break
    return filas


def parse_detalle(texto: str) -> dict:
    """Pares etiqueta/valor del detalle (Ajx_tipoConsulta.php)."""
    if sesion_caida(texto):
        raise SesionCaida("sesión no autenticada")
    root = lhtml.fromstring(texto)
    datos = {}
    for td in root.xpath("//td[contains(@class,'contenidotablas') or contains(@class,'Descripcion')]"):
        etiqueta = _texto(td).rstrip(":").strip()
        valor_td = td.getnext()
        if not etiqueta or valor_td is None or etiqueta in datos:
            continue
        opcion = valor_td.xpath(".//select//option[@selected]")
        if opcion:
            valor = _texto(opcion[0])
        elif valor_td.xpath(".//textarea"):
            valor = _texto(valor_td.xpath(".//textarea")[0])
        else:
            valor = re.sub(r"&nbsp;?|\xa0", " ", _texto(valor_td)).strip()
        clave = re.sub(r"[^a-z0-9]+", "_", etiqueta.lower()).strip("_")
        datos[clave] = valor
    datos.pop("paginas_consultadas", None)
    return datos


def normalizar_cedula(valor: str) -> str:
    """Sin espacios/puntos/guiones, en mayúsculas y sin ceros a la izquierda."""
    return re.sub(r"[\s.\-]", "", valor or "").upper().lstrip("0")


def solo_cedula(filas: list[dict], cedula: str) -> list[dict]:
    """moduloagenda busca por coincidencia parcial (999 trae 1999, 9990...): deja solo la exacta."""
    objetivo = normalizar_cedula(cedula)
    return [f for f in filas if normalizar_cedula(f.get("cedula", "")) == objetivo]


def consultar(session, base_url: str, cedula: str, timeout=(10, 60)) -> list[dict]:
    url = base_url + RUTA + "consulta.php"
    r = session.post(url, data={"opcion": "2", "seacrch": cedula.upper(), "btn22": "Buscar",
                                "anio": "", "mes": "", "fecha_inicio": "", "fecha_fin": ""},
                     headers={"Origin": base_url, "Referer": url,
                              "Content-Type": "application/x-www-form-urlencoded"},
                     timeout=timeout)
    r.raise_for_status()
    return solo_cedula(parse_listado(r.text), cedula)


def consultar_detalle(session, base_url: str, args: tuple, timeout=(10, 60)) -> dict:
    url = base_url + RUTA + "Ajx_tipoConsulta.php"
    id_, accion, codigo = args
    r = session.post(url, data={"id": id_, "accion": accion, "codigo": codigo},
                     headers={"Referer": base_url + RUTA + "consulta.php",
                              "X-Requested-With": "XMLHttpRequest",
                              "Content-Type": "application/x-www-form-urlencoded"},
                     timeout=timeout)
    r.raise_for_status()
    return parse_detalle(r.text)
