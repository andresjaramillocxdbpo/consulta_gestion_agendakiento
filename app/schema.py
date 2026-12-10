"""Tablas propias en aut_agendam (prefijo cga_, idempotente).

app_usuarios es el login web. En aut_agendam es compartida con aut_agendamiento y
ACTUALIZACION-ESTADOS-AGENDAMIENTO; en una base propia se crea aquí (vacía: la web pide
crear el primer administrador). Lo mismo, en SQL, está en db/schema.sql.
"""

from . import db

TABLAS = [
    """
    CREATE TABLE IF NOT EXISTS app_usuarios (
      id             INT AUTO_INCREMENT PRIMARY KEY,
      usuario        VARCHAR(60)  NOT NULL UNIQUE,
      nombre         VARCHAR(120) NULL,
      clave_hash     VARCHAR(255) NOT NULL,
      rol            VARCHAR(10)  NOT NULL DEFAULT 'consulta' COMMENT 'admin, operador o consulta',
      activo         TINYINT      NOT NULL DEFAULT 1,
      ultimo_acceso  DATETIME     NULL,
      created_at     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS cga_sesiones_correo (
      id            INT AUTO_INCREMENT PRIMARY KEY,
      nombre        VARCHAR(60)  NOT NULL UNIQUE,
      tipo          VARCHAR(10)  NOT NULL DEFAULT 'outlook' COMMENT 'outlook (Graph) o mail (IMAP)',
      correo        VARCHAR(150) NULL COMMENT 'outlook: cuenta logueada; mail: usuario IMAP',
      carpeta       VARCHAR(120) NOT NULL DEFAULT 'TOKENS_AGENDAMIENTO',
      remitente     VARCHAR(150) NOT NULL DEFAULT 'no-reply@gpin.com.co',
      cache         LONGTEXT     NULL COMMENT 'outlook: caché MSAL cifrado',
      imap_host     VARCHAR(150) NULL,
      imap_puerto   INT          NULL DEFAULT 993,
      imap_clave    VARCHAR(500) NULL COMMENT 'cifrada',
      ultimo_login  DATETIME     NULL,
      created_at    DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS cga_usuarios (
      id                INT AUTO_INCREMENT PRIMARY KEY,
      usuario           VARCHAR(60)  NOT NULL UNIQUE,
      clave             VARCHAR(500) NOT NULL COMMENT 'cifrada',
      sesion_correo_id  INT          NULL,
      isactive          TINYINT      NOT NULL DEFAULT 1,
      ultimo_login_ok   DATETIME     NULL,
      ultimo_error      VARCHAR(500) NULL,
      ultimo_error_at   DATETIME     NULL,
      created_at        DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
      CONSTRAINT fk_cga_usuarios_sesion FOREIGN KEY (sesion_correo_id)
        REFERENCES cga_sesiones_correo(id) ON DELETE SET NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS cga_config (
      id                       INT          PRIMARY KEY,
      keepalive_min            INT          NOT NULL DEFAULT 4,
      consultas_por_usuario    INT          NOT NULL DEFAULT 2,
      max_consultas_simultaneas INT         NOT NULL DEFAULT 10 COMMENT 'máximo total de consultas a la vez (hilos)',
      espera_cola_s            INT          NOT NULL DEFAULT 60 COMMENT 'cuánto espera una consulta si todo está ocupado',
      dias_minimos             INT          NOT NULL DEFAULT 5,
      palabras_clave           VARCHAR(250) NULL DEFAULT 'CXD' COMMENT 'si la OBSERVACION de un escalamiento reciente dice alguna, no bloquea',
      cache_segundos           INT          NOT NULL DEFAULT 60,
      retencion_dias           INT          NOT NULL DEFAULT 90,
      url_publica              VARCHAR(250) NULL COMMENT 'URL con la que el CRM llega a la API',
      alertas_activas          TINYINT      NOT NULL DEFAULT 0,
      alerta_sesion_correo_id  INT          NULL COMMENT 'cuenta Outlook que envía',
      alerta_destinatarios     VARCHAR(1000) NULL,
      alerta_cc                VARCHAR(1000) NULL,
      alerta_repetir_min       INT          NOT NULL DEFAULT 60 COMMENT 'no repetir la misma alerta antes de N min',
      alerta_recuperacion      TINYINT      NOT NULL DEFAULT 1 COMMENT 'avisar cuando vuelve a funcionar',
      updated_at               DATETIME     NULL ON UPDATE CURRENT_TIMESTAMP,
      updated_by               VARCHAR(60)  NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS cga_api_keys (
      id          INT AUTO_INCREMENT PRIMARY KEY,
      nombre      VARCHAR(80)  NOT NULL,
      prefijo     VARCHAR(12)  NOT NULL COMMENT 'inicio visible de la llave',
      hash        CHAR(64)     NOT NULL UNIQUE COMMENT 'sha256 de la llave completa',
      activo      TINYINT      NOT NULL DEFAULT 1,
      ips         VARCHAR(500) NULL COMMENT 'IPs permitidas separadas por coma; vacío = todas',
      expira      DATE         NULL,
      creado_por  VARCHAR(60)  NULL,
      created_at  DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
      ultimo_uso  DATETIME     NULL,
      ultima_ip   VARCHAR(45)  NULL,
      usos        INT          NOT NULL DEFAULT 0
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS cga_consultas (
      id                 BIGINT AUTO_INCREMENT PRIMARY KEY,
      fecha              DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
      cedula             VARCHAR(20)  NOT NULL,
      puede_crear_venta  TINYINT      NULL,
      total              INT          NULL,
      dias_desde_ultimo  INT          NULL,
      motivo             VARCHAR(500) NULL,
      http_status        SMALLINT     NOT NULL,
      duracion_ms        INT          NULL,
      desde_cache        TINYINT      NOT NULL DEFAULT 0,
      detalle            TINYINT      NOT NULL DEFAULT 0,
      origen             VARCHAR(20)  NOT NULL DEFAULT 'api' COMMENT 'api o panel',
      api_key_id         INT          NULL,
      usuario_agenda     VARCHAR(60)  NULL,
      ip                 VARCHAR(45)  NULL,
      error              VARCHAR(500) NULL,
      KEY ix_fecha (fecha),
      KEY ix_cedula (cedula)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS cga_alertas (
      id          BIGINT AUTO_INCREMENT PRIMARY KEY,
      fecha       DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
      tipo        VARCHAR(30)  NOT NULL COMMENT 'login_fallido, agendamiento_caido, sin_sesiones, recuperado, prueba',
      clave       VARCHAR(80)  NULL COMMENT 'para no repetir (ej. usuario)',
      asunto      VARCHAR(250) NOT NULL,
      mensaje     TEXT         NULL,
      enviada     TINYINT      NOT NULL DEFAULT 0,
      error_envio VARCHAR(500) NULL,
      KEY ix_fecha (fecha)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS cga_auditoria (
      id         BIGINT AUTO_INCREMENT PRIMARY KEY,
      fecha      DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
      usuario    VARCHAR(60)  NULL,
      ip         VARCHAR(45)  NULL,
      accion     VARCHAR(80)  NOT NULL,
      detalle    VARCHAR(500) NULL,
      resultado  INT          NULL,
      KEY ix_fecha (fecha)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
]


def crear_tablas():
    for sql in TABLAS:
        db.execute(sql)
    db.execute("INSERT IGNORE INTO cga_config (id) VALUES (1)")
    # ya no hay horario: el servicio trabaja siempre
    if not db.one("SHOW COLUMNS FROM cga_config LIKE 'palabras_clave'"):
        db.execute("ALTER TABLE cga_config ADD COLUMN palabras_clave VARCHAR(250) NULL DEFAULT 'CXD' "
                   "COMMENT 'si la OBSERVACION de un escalamiento reciente dice alguna, no bloquea' AFTER dias_minimos")
    for col, defn in (("max_consultas_simultaneas", "INT NOT NULL DEFAULT 10 AFTER consultas_por_usuario"),
                      ("espera_cola_s", "INT NOT NULL DEFAULT 60 AFTER max_consultas_simultaneas")):
        if not db.one("SHOW COLUMNS FROM cga_config LIKE %s", (col,)):
            db.execute(f"ALTER TABLE cga_config ADD COLUMN {col} {defn}")
    # reemplazadas por palabras_clave
    for col in ("hora_inicio", "hora_fin", "dias", "casos_no_bloquean", "estados_no_bloquean"):
        if db.one("SHOW COLUMNS FROM cga_config LIKE %s", (col,)):
            db.execute(f"ALTER TABLE cga_config DROP COLUMN {col}")
