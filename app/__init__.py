import logging
import os
from logging.handlers import RotatingFileHandler

from flask import Flask, redirect, url_for

from .config import Config

log = logging.getLogger("app")


def _configurar_logs(log_dir):
    raiz = logging.getLogger()
    if getattr(raiz, "_cga_configurado", False):
        return
    fmt = logging.Formatter("%(asctime)s %(name)s %(levelname)s %(message)s")
    raiz.setLevel(logging.INFO)
    consola = logging.StreamHandler()
    consola.setFormatter(fmt)
    raiz.addHandler(consola)
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        archivo = RotatingFileHandler(log_dir / "app.log", maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8")
        archivo.setFormatter(fmt)
        raiz.addHandler(archivo)
    except OSError as e:
        raiz.warning("No se pudo abrir el archivo de log: %s", e)
    logging.getLogger("werkzeug").setLevel(logging.WARNING)
    logging.getLogger("waitress.queue").setLevel(logging.ERROR)
    raiz._cga_configurado = True


def _migrar_env():
    """Primera vez: pasa a la base lo que estaba en .env (usuario, correo IMAP y token del CRM)."""
    from . import apikeys, crypto, db
    if os.getenv("AGENDA_USUARIO") and not db.one("SELECT id FROM cga_usuarios LIMIT 1"):
        sid = None
        if os.getenv("IMAP_HOST") and os.getenv("IMAP_USUARIO"):
            existente = db.one("SELECT id FROM cga_sesiones_correo WHERE correo=%s", (os.environ["IMAP_USUARIO"],))
            sid = existente["id"] if existente else db.execute(
                """INSERT INTO cga_sesiones_correo (nombre, tipo, correo, carpeta, remitente, imap_host,
                   imap_puerto, imap_clave) VALUES (%s,'mail',%s,%s,%s,%s,%s,%s)""",
                (os.environ["IMAP_USUARIO"].split("@")[0][:60], os.environ["IMAP_USUARIO"],
                 os.getenv("IMAP_CARPETA", "INBOX"), os.getenv("PIN_REMITENTE", "no-reply@gpin.com.co"),
                 os.environ["IMAP_HOST"], int(os.getenv("IMAP_PUERTO", "993")),
                 crypto.cifrar(os.getenv("IMAP_CLAVE", ""))))
        db.execute("INSERT INTO cga_usuarios (usuario, clave, sesion_correo_id, isactive) VALUES (%s,%s,%s,1)",
                   (os.environ["AGENDA_USUARIO"].strip(), crypto.cifrar(os.getenv("AGENDA_CLAVE", "")), sid))
        log.info("Usuario %s y su correo migrados de .env a la base", os.environ["AGENDA_USUARIO"])
    for i, token in enumerate(t.strip() for t in os.getenv("API_TOKENS", "").split(",") if t.strip()):
        apikeys.importar(f"CRM (migrada de .env){' ' + str(i + 1) if i else ''}", token, "migración")


def create_app(config_class=Config, iniciar_pool: bool | None = None):
    app = Flask(__name__)
    app.config.from_object(config_class)
    app.json.ensure_ascii = False
    app.json.sort_keys = False
    app.config["INSTANCE_DIR"].mkdir(parents=True, exist_ok=True)
    _configurar_logs(app.config["LOG_DIR"])

    from . import ajustes, api, auth, crypto, db, schema, servicios
    db.init(config_class.conexiones())
    crypto.init(config_class.llave_cifrado())
    schema.crear_tablas()
    _migrar_env()
    servicios.init(config_class, iniciar_pool=config_class.POOL_ENABLED if iniciar_pool is None else iniciar_pool)

    auth.init_app(app)
    app.register_blueprint(api.bp)
    from .views import (apikeys as v_apikeys, autorizadas, conexion, configuracion, consultas, correos,
                        notificaciones as v_notificaciones, panel, usuarios)
    for bp in (panel.bp, consultas.bp, conexion.bp, configuracion.bp, autorizadas.bp, v_notificaciones.bp,
               v_apikeys.bp, usuarios.bp, correos.bp):
        app.register_blueprint(bp)

    @app.context_processor
    def _globales():
        sesiones = servicios.pool.info()
        return {"sesiones_activas": sum(s["estado"] == "activa" for s in sesiones),
                "sesiones_total": len(sesiones), "agenda_caida": servicios.pool.agenda_caida}

    @app.route("/")
    def index():
        return redirect(url_for("panel.index"))

    @app.get("/salud")
    def salud():
        try:
            db.one("SELECT 1 x")
            base = "ok"
        except Exception as e:  # noqa: BLE001
            base = f"error: {e}"
        sesiones = servicios.pool.info()
        activas = sum(s["estado"] == "activa" for s in sesiones)
        ok = base == "ok"
        return {"ok": ok, "base": base, "sesiones_activas": activas, "usuarios": len(sesiones),
                "agendamiento": "caido" if servicios.pool.agenda_caida else "ok", "carga": servicios.pool.carga(),
                "agendamiento_caido_desde": servicios.pool.estado_agenda()["desde"],
                "mantenimiento": servicios.pool.vivo()}, (200 if ok else 503)

    return app
