from app.apikeys import _ip_permitida


def test_ip_permitida():
    assert _ip_permitida("10.0.0.5", None)
    assert _ip_permitida("10.0.0.5", "10.0.0.0/24")
    assert _ip_permitida("172.16.64.30", "10.0.0.0/24, 172.16.64.30")
    assert not _ip_permitida("10.0.1.5", "10.0.0.0/24")
    assert not _ip_permitida("no-ip", "10.0.0.0/24")
