"""Servidor: interfaz web + API en un solo proceso (el pool de sesiones vive en memoria).

venv\\Scripts\\python serve.py
"""

import logging

import urllib3
from waitress import serve

from app import create_app
from app.config import Config

if __name__ == "__main__":
    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
    app = create_app()
    logging.getLogger("app").info("Escuchando en %s:%s", Config.HOST, Config.PORT)
    serve(app, host=Config.HOST, port=Config.PORT, threads=Config.HILOS_WEB)
