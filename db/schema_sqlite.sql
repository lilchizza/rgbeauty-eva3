-- =====================================================================
-- RG Beauty Spa - Sitio web, API Gateway y administracion de usuarios
-- Modelo relacional v2 (Unidad III). Motor objetivo: PostgreSQL.
-- Este archivo es una plantilla: INTEGER PRIMARY KEY y TEXT se reemplazan segun el motor
-- (PostgreSQL: identidad autoincremental y JSONB; SQLite: INTEGER PRIMARY KEY y TEXT).
-- Cambio respecto de la Unidad II: ya no se usa MongoDB; el contenido de las paginas
-- pasa a la tabla bloque_pagina y la bitacora de integracion a evento_integracion.
-- =====================================================================

CREATE TABLE IF NOT EXISTS usuario (
  id_usuario        INTEGER PRIMARY KEY,
  correo            VARCHAR(120) NOT NULL UNIQUE,
  nombres           VARCHAR(80)  NOT NULL,
  apellidos         VARCHAR(80)  NOT NULL,
  password_hash     VARCHAR(255) NOT NULL,
  activo            SMALLINT NOT NULL DEFAULT 1 CHECK (activo IN (0,1)),
  intentos_fallidos INTEGER  NOT NULL DEFAULT 0 CHECK (intentos_fallidos >= 0),
  bloqueado_hasta   TIMESTAMP NULL,
  ultimo_login      TIMESTAMP NULL,
  creado_en         TIMESTAMP NOT NULL
);

CREATE TABLE IF NOT EXISTS rol (
  id_rol      INTEGER PRIMARY KEY,
  nombre      VARCHAR(30) NOT NULL UNIQUE,
  descripcion VARCHAR(200)
);

CREATE TABLE IF NOT EXISTS permiso (
  id_permiso  INTEGER PRIMARY KEY,
  codigo      VARCHAR(40) NOT NULL UNIQUE,
  descripcion VARCHAR(200) NOT NULL
);

CREATE TABLE IF NOT EXISTS usuario_rol (
  id_usuario INTEGER NOT NULL REFERENCES usuario(id_usuario),
  id_rol     INTEGER NOT NULL REFERENCES rol(id_rol),
  PRIMARY KEY (id_usuario, id_rol)
);

CREATE TABLE IF NOT EXISTS rol_permiso (
  id_rol     INTEGER NOT NULL REFERENCES rol(id_rol),
  id_permiso INTEGER NOT NULL REFERENCES permiso(id_permiso),
  PRIMARY KEY (id_rol, id_permiso)
);

CREATE TABLE IF NOT EXISTS modulo_externo (
  id_modulo           INTEGER PRIMARY KEY,
  nombre              VARCHAR(30)  NOT NULL UNIQUE,
  base_url            VARCHAR(200) NOT NULL,
  version_contrato    VARCHAR(10)  NOT NULL,
  timeout_ms          INTEGER NOT NULL CHECK (timeout_ms BETWEEN 100 AND 10000),
  estado              VARCHAR(12) NOT NULL CHECK (estado IN ('ACTIVO','DEGRADADO','INACTIVO')),
  ultima_verificacion TIMESTAMP NULL
);

CREATE TABLE IF NOT EXISTS pagina (
  id_pagina     INTEGER PRIMARY KEY,
  slug          VARCHAR(80)  NOT NULL UNIQUE,
  titulo        VARCHAR(120) NOT NULL,
  estado        VARCHAR(12)  NOT NULL CHECK (estado IN ('BORRADOR','EN_REVISION','PUBLICADA')),
  id_autor      INTEGER NOT NULL REFERENCES usuario(id_usuario),
  id_publicador INTEGER NULL REFERENCES usuario(id_usuario),
  version       INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
  creada_en     TIMESTAMP NOT NULL,
  publicada_en  TIMESTAMP NULL,
  CHECK (estado <> 'PUBLICADA' OR (id_publicador IS NOT NULL AND publicada_en IS NOT NULL))
);

CREATE TABLE IF NOT EXISTS bloque_pagina (
  id_bloque  INTEGER PRIMARY KEY,
  id_pagina  INTEGER NOT NULL REFERENCES pagina(id_pagina) ON DELETE CASCADE,
  orden      INTEGER NOT NULL CHECK (orden >= 1),
  tipo       VARCHAR(10) NOT NULL CHECK (tipo IN ('TITULO','TEXTO','LISTA')),
  contenido  VARCHAR(4000) NOT NULL,
  UNIQUE (id_pagina, orden)
);

CREATE TABLE IF NOT EXISTS token_recuperacion (
  id_token   INTEGER PRIMARY KEY,
  id_usuario INTEGER NOT NULL REFERENCES usuario(id_usuario),
  hash_token VARCHAR(64) NOT NULL UNIQUE,
  expira_en  TIMESTAMP NOT NULL,
  usado      SMALLINT NOT NULL DEFAULT 0 CHECK (usado IN (0,1)),
  creado_en  TIMESTAMP NOT NULL
);

CREATE TABLE IF NOT EXISTS auditoria (
  id_auditoria INTEGER PRIMARY KEY,
  id_usuario   INTEGER NULL REFERENCES usuario(id_usuario),
  accion       VARCHAR(40) NOT NULL,
  entidad      VARCHAR(30) NOT NULL,
  id_entidad   INTEGER NULL,
  detalle      VARCHAR(300),
  ip_origen    VARCHAR(45),
  fecha        TIMESTAMP NOT NULL
);

CREATE TABLE IF NOT EXISTS evento_integracion (
  id_evento   INTEGER PRIMARY KEY,
  id_modulo   INTEGER NOT NULL REFERENCES modulo_externo(id_modulo),
  metodo      VARCHAR(7)  NOT NULL,
  ruta        VARCHAR(80) NOT NULL,
  resultado   VARCHAR(30) NOT NULL,
  http_status INTEGER NULL,
  duracion_ms INTEGER NOT NULL CHECK (duracion_ms >= 0),
  detalle     TEXT NULL,
  fecha       TIMESTAMP NOT NULL
);

CREATE TABLE IF NOT EXISTS solicitud_idempotente (
  clave     VARCHAR(64) PRIMARY KEY,
  id_pedido INTEGER NOT NULL,
  respuesta TEXT NOT NULL,
  creada_en TIMESTAMP NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_pagina_estado     ON pagina (estado);
CREATE INDEX IF NOT EXISTS ix_auditoria_fecha   ON auditoria (fecha);
CREATE INDEX IF NOT EXISTS ix_auditoria_usuario ON auditoria (id_usuario);
CREATE INDEX IF NOT EXISTS ix_token_usuario     ON token_recuperacion (id_usuario);
CREATE INDEX IF NOT EXISTS ix_evento_modulo_fecha ON evento_integracion (id_modulo, fecha);
