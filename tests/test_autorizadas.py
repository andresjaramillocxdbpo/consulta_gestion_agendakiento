from app import autorizadas


def _bloqueado():
    return {"puede_crear_venta": False, "motivo": "Tiene un escalamiento de ayer y su OBSERVACION no dice CXD."}


def test_autorizada_habilita(monkeypatch):
    usos = []
    from datetime import datetime
    monkeypatch.setattr(autorizadas, "buscar", lambda c: {"id": 7, "motivo": "error de CXD", "autorizado_por": "admin",
                                                          "created_at": datetime(2026, 12, 10, 9, 0), "expira": None})
    monkeypatch.setattr(autorizadas, "registrar_uso", usos.append)
    r = autorizadas.aplicar("1234567890", _bloqueado())
    assert r["puede_crear_venta"] is True and r["autorizada_manualmente"] is True
    assert "error de CXD" in r["motivo"] and "no dice CXD" in r["motivo_regla"]
    assert usos == [7]


def test_no_autorizada_sigue_bloqueada(monkeypatch):
    monkeypatch.setattr(autorizadas, "buscar", lambda c: None)
    r = autorizadas.aplicar("1234567890", _bloqueado())
    assert r["puede_crear_venta"] is False and r["autorizada_manualmente"] is False


def test_si_ya_puede_no_consulta_la_lista(monkeypatch):
    def no_llamar(c):
        raise AssertionError("no debía buscar")
    monkeypatch.setattr(autorizadas, "buscar", no_llamar)
    r = autorizadas.aplicar("1234567890", {"puede_crear_venta": True, "motivo": "ok"})
    assert r["puede_crear_venta"] is True and r["autorizada_manualmente"] is False
