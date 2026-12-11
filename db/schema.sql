-- ============================================================================
-- consulta_gestion_agendakiento: estructura de la base de datos
-- MySQL 8 / MariaDB 10.5 o superior.
--
-- Solo crea las tablas que usa este proyecto. No trae datos (ni usuarios, ni
-- claves, ni llaves): eso se carga desde la interfaz web.
--
-- Uso:
--   mysql -u <usuario> -p <base> < db/schema.sql
--
-- Después:
--   1. Poner la conexión en instance/config.json (conexión "base_agendam").
--   2. Arrancar serve.py y entrar a la web: si app_usuarios está vacía, pide
--      crear el primer administrador.
--   3. En la web: Correos (de dónde se lee el PIN), Usuarios (cuentas de
--      moduloagenda), API keys (llave del CRM) y Configuración.
--
-- Es idempotente (IF NOT EXISTS): se puede correr sobre una base que ya las tenga.
-- La aplicación también crea / actualiza estas tablas sola al arrancar (app/schema.py).
-- ============================================================================

SET NAMES utf8mb4;

-- Login de la interfaz web.
-- Roles: admin (administra todo), operador y consulta (solo ven).
CREATE TABLE IF NOT EXISTS app_usuarios (
  id             INT          NOT NULL AUTO_INCREMENT,
  usuario        VARCHAR(60)  NOT NULL,
  nombre         VARCHAR(120) NULL,
  clave_hash     VARCHAR(255) NOT NULL,
  rol            VARCHAR(10)  NOT NULL DEFAULT 'consulta' COMMENT 'admin, operador o consulta',
  activo         TINYINT      NOT NULL DEFAULT 1,
  ultimo_acceso  DATETIME     NULL,
  created_at     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY usuario (usuario)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

-- Correos de donde se lee el PIN de moduloagenda (IMAP u Outlook/Graph)
-- y la cuenta Outlook que envía las alertas.
CREATE TABLE IF NOT EXISTS cga_sesiones_correo (
  id            INT          NOT NULL AUTO_INCREMENT,
  nombre        VARCHAR(60)  NOT NULL,
  tipo          VARCHAR(10)  NOT NULL DEFAULT 'outlook' COMMENT 'outlook (Graph) o mail (IMAP)',
  correo        VARCHAR(150) NULL COMMENT 'outlook: cuenta logueada; mail: usuario IMAP',
  carpeta       VARCHAR(120) NOT NULL DEFAULT 'TOKENS_AGENDAMIENTO',
  remitente     VARCHAR(150) NOT NULL DEFAULT 'no-reply@gpin.com.co',
  cache         LONGTEXT     NULL COMMENT 'outlook: caché MSAL cifrado',
  imap_host     VARCHAR(150) NULL,
  imap_puerto   INT          NULL DEFAULT 993,
  imap_clave    VARCHAR(500) NULL COMMENT 'cifrada',
  ultimo_login  DATETIME     NULL,
  created_at    DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY nombre (nombre)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

-- Cuentas de moduloagenda con las que se consulta (clave cifrada con instance/secret.key).
CREATE TABLE IF NOT EXISTS cga_usuarios (
  id                INT          NOT NULL AUTO_INCREMENT,
  usuario           VARCHAR(60)  NOT NULL,
  clave             VARCHAR(500) NOT NULL COMMENT 'cifrada',
  sesion_correo_id  INT          NULL,
  isactive          TINYINT      NOT NULL DEFAULT 1,
  ultimo_login_ok   DATETIME     NULL,
  ultimo_error      VARCHAR(500) NULL,
  ultimo_error_at   DATETIME     NULL,
  created_at        DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY usuario (usuario),
  KEY fk_cga_usuarios_sesion (sesion_correo_id),
  CONSTRAINT fk_cga_usuarios_sesion FOREIGN KEY (sesion_correo_id)
    REFERENCES cga_sesiones_correo (id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

-- Configuración editable desde la web (una sola fila, id = 1).
CREATE TABLE IF NOT EXISTS cga_config (
  id                         INT           NOT NULL,
  keepalive_min              INT           NOT NULL DEFAULT 4,
  consultas_por_usuario      INT           NOT NULL DEFAULT 2,
  max_consultas_simultaneas  INT           NOT NULL DEFAULT 10 COMMENT 'máximo total de consultas a la vez (hilos)',
  espera_cola_s              INT           NOT NULL DEFAULT 60 COMMENT 'cuánto espera una consulta si todo está ocupado',
  dias_minimos               INT           NOT NULL DEFAULT 5 COMMENT 'se revisan los escalamientos de N días o menos',
  palabras_clave             VARCHAR(250)  NULL DEFAULT 'CXD' COMMENT 'si la OBSERVACION de un escalamiento reciente dice alguna, no bloquea',
  cache_segundos             INT           NOT NULL DEFAULT 60,
  retencion_dias             INT           NOT NULL DEFAULT 90,
  url_publica                VARCHAR(250)  NULL COMMENT 'URL con la que el CRM llega a la API',
  alertas_activas            TINYINT       NOT NULL DEFAULT 0,
  alerta_sesion_correo_id    INT           NULL COMMENT 'cuenta Outlook que envía',
  alerta_destinatarios       VARCHAR(1000) NULL,
  alerta_cc                  VARCHAR(1000) NULL,
  alerta_cco                 VARCHAR(1000) NULL COMMENT 'copia oculta de las alertas',
  alerta_repetir_min         INT           NOT NULL DEFAULT 60 COMMENT 'no repetir la misma alerta antes de N min',
  alerta_recuperacion        TINYINT       NOT NULL DEFAULT 1 COMMENT 'avisar cuando vuelve a funcionar',
  -- aviso de venta no permitida
  notif_activa               TINYINT       NOT NULL DEFAULT 0,
  notif_sesion_correo_id     INT           NULL COMMENT 'cuenta Outlook que envía el aviso',
  notif_para                 VARCHAR(1000) NULL,
  notif_cc                   VARCHAR(1000) NULL,
  notif_cco                  VARCHAR(1000) NULL,
  notif_repetir_min          INT           NOT NULL DEFAULT 60 COMMENT 'no repetir el aviso de la misma cédula antes de N min',
  -- reporte programado
  rep_activo                 TINYINT       NOT NULL DEFAULT 0,
  rep_sesion_correo_id       INT           NULL COMMENT 'cuenta Outlook que envía el reporte',
  rep_para                   VARCHAR(1000) NULL,
  rep_cc                     VARCHAR(1000) NULL,
  rep_cco                    VARCHAR(1000) NULL,
  rep_hora                   VARCHAR(5)    NOT NULL DEFAULT '18:00' COMMENT 'HH:MM',
  rep_dias                   VARCHAR(20)   NOT NULL DEFAULT '0,1,2,3,4,5' COMMENT '0=lunes ... 6=domingo',
  rep_periodo                VARCHAR(10)   NOT NULL DEFAULT 'hoy' COMMENT 'hoy | ayer',
  rep_ultimo_envio           DATETIME      NULL,
  updated_at                 DATETIME      NULL ON UPDATE CURRENT_TIMESTAMP,
  updated_by                 VARCHAR(60)   NULL,
  PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

INSERT IGNORE INTO cga_config (id) VALUES (1);

-- Llaves de la API (solo se guarda el sha256; la llave completa se ve una vez al crearla).
CREATE TABLE IF NOT EXISTS cga_api_keys (
  id          INT          NOT NULL AUTO_INCREMENT,
  nombre      VARCHAR(80)  NOT NULL,
  prefijo     VARCHAR(12)  NOT NULL COMMENT 'inicio visible de la llave',
  hash        CHAR(64)     NOT NULL COMMENT 'sha256 de la llave completa',
  activo      TINYINT      NOT NULL DEFAULT 1,
  ips         VARCHAR(500) NULL COMMENT 'IPs permitidas separadas por coma; vacío = todas',
  expira      DATE         NULL,
  creado_por  VARCHAR(60)  NULL,
  created_at  DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  ultimo_uso  DATETIME     NULL,
  ultima_ip   VARCHAR(45)  NULL,
  usos        INT          NOT NULL DEFAULT 0,
  PRIMARY KEY (id),
  UNIQUE KEY hash (hash)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

-- Registro de cada consulta de cédula (se borra pasado retencion_dias).
CREATE TABLE IF NOT EXISTS cga_consultas (
  id                 BIGINT       NOT NULL AUTO_INCREMENT,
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
  PRIMARY KEY (id),
  KEY ix_fecha (fecha),
  KEY ix_cedula (cedula)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

-- Alertas enviadas por correo (se borra pasado retencion_dias).
CREATE TABLE IF NOT EXISTS cga_alertas (
  id           BIGINT       NOT NULL AUTO_INCREMENT,
  fecha        DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  tipo         VARCHAR(30)  NOT NULL COMMENT 'login_fallido, clave_invalida, agendamiento_caido, sin_sesiones, recuperado, prueba',
  clave        VARCHAR(80)  NULL COMMENT 'para no repetir (ej. usuario)',
  asunto       VARCHAR(250) NOT NULL,
  mensaje      TEXT         NULL,
  enviada      TINYINT      NOT NULL DEFAULT 0,
  error_envio  VARCHAR(500) NULL,
  PRIMARY KEY (id),
  KEY ix_fecha (fecha)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

-- Cédulas autorizadas a mano: se puede crear la venta aunque la regla diga que no
-- (p. ej. el escalamiento no dice CXD por error de quien lo subió).
CREATE TABLE IF NOT EXISTS cga_cedulas_autorizadas (
  id              INT          NOT NULL AUTO_INCREMENT,
  cedula          VARCHAR(20)  NOT NULL COMMENT 'normalizada: sin puntos ni ceros a la izquierda',
  motivo          VARCHAR(500) NOT NULL COMMENT 'por qué se autoriza',
  activo          TINYINT      NOT NULL DEFAULT 1,
  expira          DATE         NULL COMMENT 'vacío = no vence',
  autorizado_por  VARCHAR(60)  NULL,
  created_at      DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  usos            INT          NOT NULL DEFAULT 0,
  ultimo_uso      DATETIME     NULL,
  PRIMARY KEY (id),
  UNIQUE KEY cedula (cedula)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

-- Avisos de venta no permitida y reportes enviados (se borra pasado retencion_dias).
CREATE TABLE IF NOT EXISTS cga_envios (
  id           BIGINT        NOT NULL AUTO_INCREMENT,
  fecha        DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
  tipo         VARCHAR(30)   NOT NULL COMMENT 'venta_bloqueada | reporte | prueba',
  clave        VARCHAR(80)   NULL COMMENT 'cédula (venta_bloqueada) o periodo (reporte)',
  asunto       VARCHAR(250)  NOT NULL,
  para         VARCHAR(1000) NULL,
  enviada      TINYINT       NOT NULL DEFAULT 0,
  error_envio  VARCHAR(500)  NULL,
  PRIMARY KEY (id),
  KEY ix_fecha (fecha),
  KEY ix_tipo_clave (tipo, clave)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

-- Auditoría de acciones en la interfaz web.
CREATE TABLE IF NOT EXISTS cga_auditoria (
  id         BIGINT       NOT NULL AUTO_INCREMENT,
  fecha      DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  usuario    VARCHAR(60)  NULL,
  ip         VARCHAR(45)  NULL,
  accion     VARCHAR(80)  NOT NULL,
  detalle    VARCHAR(500) NULL,
  resultado  INT          NULL,
  PRIMARY KEY (id),
  KEY ix_fecha (fecha)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;
