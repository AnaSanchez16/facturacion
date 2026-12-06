-- =====================================================
--  Sistema de Facturación - Esquema de base de datos
--  Motor: SQLite (portable a MySQL/PostgreSQL)
-- =====================================================
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS empresa (
    id              INTEGER PRIMARY KEY CHECK (id = 1),
    rnc             TEXT NOT NULL DEFAULT '000000000',
    razon_social    TEXT NOT NULL DEFAULT 'MI TIENDA SRL',
    nombre_comercial TEXT DEFAULT 'Mi Tienda',
    direccion       TEXT DEFAULT 'Calle Principal #1, Santo Domingo',
    municipio       TEXT DEFAULT '',
    provincia       TEXT DEFAULT '',
    telefono        TEXT DEFAULT '',
    correo          TEXT DEFAULT '',
    ambiente_dgii   TEXT NOT NULL DEFAULT 'TesteCF',   -- TesteCF | CerteCF | eCF
    certificado_p12 TEXT DEFAULT '',                    -- ruta al certificado digital .p12
    certificado_clave TEXT DEFAULT '',
    mensaje_factura TEXT DEFAULT '¡Gracias por su compra!'
);

CREATE TABLE IF NOT EXISTS usuarios (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    usuario     TEXT NOT NULL UNIQUE,
    nombre      TEXT NOT NULL,
    clave_hash  TEXT NOT NULL,
    rol         TEXT NOT NULL DEFAULT 'cajero',   -- admin | cajero
    activo      INTEGER NOT NULL DEFAULT 1,
    creado      TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS categorias (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre  TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS productos (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    codigo        TEXT NOT NULL UNIQUE,          -- código interno o de barras
    nombre        TEXT NOT NULL,
    categoria_id  INTEGER REFERENCES categorias(id),
    tipo          INTEGER NOT NULL DEFAULT 1,    -- 1 = Bien, 2 = Servicio (DGII)
    unidad        TEXT NOT NULL DEFAULT 'UND',
    costo         REAL NOT NULL DEFAULT 0,
    precio        REAL NOT NULL,                 -- precio SIN ITBIS
    tasa_itbis    REAL NOT NULL DEFAULT 18,      -- 18, 16, 0 o -1 (exento)
    stock         REAL NOT NULL DEFAULT 0,
    stock_minimo  REAL NOT NULL DEFAULT 0,
    activo        INTEGER NOT NULL DEFAULT 1,
    creado        TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS clientes (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    tipo_doc      TEXT NOT NULL DEFAULT 'RNC',   -- RNC | CEDULA | PASAPORTE | NINGUNO
    documento     TEXT DEFAULT '',
    nombre        TEXT NOT NULL,
    direccion     TEXT DEFAULT '',
    telefono      TEXT DEFAULT '',
    correo        TEXT DEFAULT '',
    activo        INTEGER NOT NULL DEFAULT 1,
    creado        TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

-- Rangos de e-NCF autorizados por la DGII
CREATE TABLE IF NOT EXISTS secuencias (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    tipo_ecf      INTEGER NOT NULL,     -- 31,32,33,34,41,43,44,45,46,47
    desde         INTEGER NOT NULL,
    hasta         INTEGER NOT NULL,
    actual        INTEGER NOT NULL,     -- último número usado (desde-1 al crear)
    vencimiento   TEXT NOT NULL,        -- YYYY-MM-DD
    activo        INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS facturas (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    encf            TEXT NOT NULL UNIQUE,       -- ej. E310000000001
    tipo_ecf        INTEGER NOT NULL,
    fecha           TEXT NOT NULL,              -- YYYY-MM-DD HH:MM:SS
    cliente_id      INTEGER REFERENCES clientes(id),
    usuario_id      INTEGER REFERENCES usuarios(id),
    forma_pago      INTEGER NOT NULL DEFAULT 1, -- 1 Efectivo, 2 Cheque/Transf., 3 Tarjeta, 4 Crédito
    tipo_pago       INTEGER NOT NULL DEFAULT 1, -- 1 Contado, 2 Crédito
    subtotal        REAL NOT NULL,              -- antes de descuento
    descuento       REAL NOT NULL DEFAULT 0,
    monto_gravado   REAL NOT NULL DEFAULT 0,
    monto_exento    REAL NOT NULL DEFAULT 0,
    itbis           REAL NOT NULL DEFAULT 0,
    total           REAL NOT NULL,
    monto_recibido  REAL NOT NULL DEFAULT 0,
    cambio          REAL NOT NULL DEFAULT 0,
    estado          TEXT NOT NULL DEFAULT 'EMITIDA', -- EMITIDA | ANULADA
    estado_dgii     TEXT NOT NULL DEFAULT 'PENDIENTE', -- PENDIENTE | ENVIADA | ACEPTADA | RECHAZADA | ACEPTADA CONDICIONAL
    track_id        TEXT DEFAULT '',
    mensaje_dgii    TEXT DEFAULT '',
    codigo_seguridad TEXT DEFAULT '',
    fecha_firma     TEXT DEFAULT '',
    xml             TEXT DEFAULT '',
    firmado         INTEGER NOT NULL DEFAULT 0,
    factura_ref_id  INTEGER REFERENCES facturas(id), -- para notas de crédito/débito
    notas           TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS factura_detalle (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    factura_id    INTEGER NOT NULL REFERENCES facturas(id) ON DELETE CASCADE,
    linea         INTEGER NOT NULL,
    producto_id   INTEGER REFERENCES productos(id),
    codigo        TEXT NOT NULL,
    descripcion   TEXT NOT NULL,
    tipo          INTEGER NOT NULL DEFAULT 1,
    unidad        TEXT NOT NULL DEFAULT 'UND',
    cantidad      REAL NOT NULL,
    precio        REAL NOT NULL,
    descuento     REAL NOT NULL DEFAULT 0,
    tasa_itbis    REAL NOT NULL,
    itbis         REAL NOT NULL,
    monto         REAL NOT NULL     -- cantidad*precio - descuento (sin ITBIS)
);

CREATE TABLE IF NOT EXISTS movimientos_inventario (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    producto_id   INTEGER NOT NULL REFERENCES productos(id),
    fecha         TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    tipo          TEXT NOT NULL,        -- ENTRADA | SALIDA | AJUSTE | DEVOLUCION
    cantidad      REAL NOT NULL,
    referencia    TEXT DEFAULT '',
    usuario_id    INTEGER REFERENCES usuarios(id)
);

CREATE INDEX IF NOT EXISTS idx_facturas_fecha ON facturas(fecha);
CREATE INDEX IF NOT EXISTS idx_detalle_factura ON factura_detalle(factura_id);
CREATE INDEX IF NOT EXISTS idx_mov_producto ON movimientos_inventario(producto_id);
