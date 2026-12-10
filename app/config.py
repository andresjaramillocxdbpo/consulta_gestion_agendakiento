"""Configuración de arranque (.env + instance/). Lo editable vive en la tabla cga_config."""

import json
import os
import secrets
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
INSTANCE_DIR = BASE_DIR / "instance"
load_dotenv(BASE_DIR / ".env")


def _leer_conexiones() -> dict:
    path = Path(os.getenv("CONFIG_FILE") or INSTANCE_DIR / "config.json")
    if not path.exists():
        raise RuntimeError(f"No existe el archivo de configuración: {path}")
    con = json.loads(path.read_text(encoding="utf-8")).get("conexiones", {})
    if "base_agendam" not in con:
        raise RuntimeError(f"Falta la conexión 'base_agendam' en {path}")
    return con


def _archivo_secreto(nombre: str, generar) -> str:
    path = INSTANCE_DIR / nombre
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(generar(), encoding="utf-8")
    return path.read_text(encoding="utf-8").strip()


def _llave_cifrado() -> str:
    """Llave Fernet de claves y cachés de correo (instance/secret.key). Si se pierde, hay que
    volver a cargar las claves de usuarios y correos."""
    if os.getenv("ENCRYPTION_KEY"):
        return os.environ["ENCRYPTION_KEY"]
    from cryptography.fernet import Fernet
    return _archivo_secreto("secret.key", lambda: Fernet.generate_key().decode())


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY") or _archivo_secreto("flask_secret.key", lambda: secrets.token_hex(32))
    PERMANENT_SESSION_LIFETIME = timedelta(hours=int(os.getenv("SESION_HORAS", "12")))
    SESSION_COOKIE_NAME = "cga_session"
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.getenv("COOKIE_SEGURA") == "1"
    INSTANCE_DIR = INSTANCE_DIR
    LOG_DIR = INSTANCE_DIR / "logs"
    SESIONES_DIR = INSTANCE_DIR / "sesiones"

    # Outlook / Graph sin registrar app en Azure (client id público de Microsoft Office)
    MSAL_CLIENT_ID = os.getenv("MSAL_CLIENT_ID", "d3590ed6-52b3-4102-aeff-aad2292ab01c")
    MSAL_AUTHORITY = os.getenv("MSAL_AUTHORITY", "https://login.microsoftonline.com/organizations")
    MSAL_SCOPES = ["https://graph.microsoft.com/.default"]

    AGENDA_URL = os.getenv("AGENDA_URL", "https://moduloagenda.cable.net.co").rstrip("/")
    HOST = os.getenv("HOST", "0.0.0.0")
    PORT = int(os.getenv("PORT", "8052"))
    HILOS_WEB = int(os.getenv("HILOS_WEB", "24"))
    POOL_ENABLED = os.getenv("POOL_ENABLED", "1") == "1"  # 0 en pruebas

    @staticmethod
    def conexiones() -> dict:
        return _leer_conexiones()

    @staticmethod
    def llave_cifrado() -> str:
        return _llave_cifrado()
